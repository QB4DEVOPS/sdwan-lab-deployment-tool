"""Put Manager state back on a lab whose nodes are already there.

A wipe restores day-0 config and drops the cluster membership, certificates,
serial file, config groups, Gateway DNS additions, and edge bootstraps.
Repair replays those steps. It does not create or delete nodes. run_edges
rebuilds only the edges on a Manager whose control plane is already up.
"""

import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import paramiko
import typer
from virl2_client.exceptions import APIError as CmlAPIError

from catalyst_sdwan_lab.cml_console import ConsoleError, run_exec_command
from catalyst_sdwan_lab.manager_client import ManagerAPIError, ManagerClient

from .add import (
    _BOOT_TIMEOUT,
    _drop_unsupported_variables,
    _get_config_group_id,
    _update_gateway_dns,
)
from .deploy import (
    _attach_controller_template,
    _import_controller_templates,
    _restore_basic_configuration,
)
from .utils import (
    collect_control_components,
    configure_controller_network_settings,
    configure_manager,
    connect_cml,
    console,
    detect_ip_type,
    enroll_cluster_manager,
    ensure_cluster_ip_configured,
    extract_org_name,
    find_lab,
    load_certs,
    onboard_control_components,
    parse_version,
    task_progress,
    trigger_rediscovery,
    wait_for_edges_onboarded,
    wait_for_manager,
)

log = logging.getLogger(__name__)

_UUID_RE = re.compile(r"(?im)^\s*-?\s*uuid\s*[:=]\s*(\S+)")
_CHASSIS_RE = re.compile(r"(?im)^\s*chassis-number\s+(\S+)")
_PERSONA_RE = re.compile(r'"persona"\s*:\s*"([^"]+)"')


def run(
    cml_host: str,
    cml_user: str,
    cml_password: str,
    manager_ip: str,
    manager_port: int,
    manager_user: str,
    manager_password: str,
    version: str,
    lab_name: str,
    serial_file: Path,
    pki: Literal["enterprise", "cisco"] = "enterprise",
    proxy_ip: str = "",
    proxy_port: str = "80",
    no_proxy: str = "",
    rebootstrap: bool = False,
) -> None:
    if manager_password == "admin":
        log.error("Cannot use default credentials. Update Manager password and try again.")
        raise typer.Exit(1)
    major, minor, patch = parse_version(version)
    if pki == "cisco" and (major, minor, patch) < (20, 18, 2):
        log.error("Cisco PKI requires Manager version 20.18.2 or later. Got: %s", version)
        raise typer.Exit(1)
    try:
        org_name = extract_org_name(serial_file)
    except ValueError as exc:
        log.error("Invalid serial file: %s", exc)
        raise typer.Exit(1)

    certs = load_certs()
    with task_progress(console) as update:
        cml = connect_cml(cml_host, cml_user, cml_password)
        try:
            update("Locating lab...")
            lab, manager_host, port = find_lab(cml, lab_name)
            if manager_ip:
                manager_host = manager_ip
            if manager_port:
                port = manager_port
            update("Waiting for SD-WAN Manager...")
            client = wait_for_manager(
                manager_host, port, manager_user, manager_password, version, on_status=update,
            )
            try:
                update("Restoring Manager settings...")
                configure_manager(
                    client, version, org_name, certs.chain, pki=pki, on_status=update,
                    proxy_ip=proxy_ip, proxy_port=proxy_port, no_proxy=no_proxy,
                )
                client = _repair_cluster(
                    client, lab, manager_host, port, manager_user, manager_password,
                    version, certs, pki, update,
                )
                update("Signing control-component certificates...")
                onboard_control_components(
                    client, certs, collect_control_components(lab), on_status=update, pki=pki,
                )
                update("Uploading serial file...")
                client.upload_serial_file(serial_file)
                update("Importing basic configuration...")
                _restore_basic_configuration(client, detect_ip_type(lab))
                if (major, minor) >= (20, 18):
                    update("Configuring controller network settings...")
                    configure_controller_network_settings(client)
                else:
                    update("Importing controller templates...")
                    template_id = _import_controller_templates(client, detect_ip_type(lab))
                    update("Attaching controller template...")
                    _attach_controller_template(client, detect_ip_type(lab), template_id)
                update("Restoring Gateway DNS...")
                _restore_gateway_dns(
                    cml_host, cml_user, cml_password, lab, lab_name,
                )
                failed = _repair_edges(
                    client, lab, detect_ip_type(lab), update, rebootstrap=rebootstrap,
                    clear_omp=_console_clear_omp(cml_host, cml_user, cml_password, lab.title),
                )
                update("Triggering network rediscovery...")
                trigger_rediscovery(client)
            except ManagerAPIError as exc:
                log.error("%s", exc)
                raise typer.Exit(1)
            finally:
                client.logout()
        finally:
            cml.logout()
    _report_failed_edges(failed)
    console.print(f"[green]Repair complete.[/green] Lab '{lab_name}'.")


def cluster_enroll_labels(nodes: list[tuple[str, str]]) -> list[str] | None:
    """Return extra Manager labels, or None when the lab has no Cluster switch.

    The Cluster switch is the first gate. deploy never creates it. add creates
    it, and a wipe leaves it in the lab. The Managers are the second gate.
    """
    has_switch = any(
        label == "Cluster" and node_definition == "unmanaged_switch"
        for label, node_definition in nodes
    )
    if not has_switch:
        return None
    managers = sorted(
        label
        for label, node_definition in nodes
        if node_definition == "cat-sdwan-manager"
    )
    return [label for label in managers if label != "Manager01"]


def bootstrap_uuid(configuration: str) -> str | None:
    match = _UUID_RE.search(configuration) or _CHASSIS_RE.search(configuration)
    return match.group(1) if match else None


def _repair_cluster(
    client: ManagerClient,
    lab: Any,
    manager_host: str,
    manager_port: int,
    manager_user: str,
    manager_password: str,
    version: str,
    certs: Any,
    pki: Literal["enterprise", "cisco"],
    on_status: Callable[[str], None],
) -> ManagerClient:
    nodes = [(node.label, node.node_definition) for node in lab.nodes()]
    extra = cluster_enroll_labels(nodes)
    if extra is None:
        log.info("No Cluster switch. Skipping cluster repair.")
        return client
    if not extra:
        log.info("Cluster switch is present and only Manager01 is here. Skipping member enroll.")
        return client

    on_status("Restoring Manager01 cluster address...")
    ensure_cluster_ip_configured(client, manager_user, manager_password, on_status=on_status)
    client.logout()
    client = wait_for_manager(
        manager_host, manager_port, manager_user, manager_password, version, on_status=on_status,
    )
    by_label = {
        node.label: node
        for node in lab.nodes()
        if node.node_definition == "cat-sdwan-manager"
    }
    for label in extra:
        number = _manager_number(label)
        cluster_ip = f"172.16.254.{number}"
        if _member_ready(client, cluster_ip):
            log.info("%s is already in the cluster.", label)
            continue
        node = by_label[label]
        on_status(f"Enrolling {label}...")
        client = enroll_cluster_manager(
            client,
            cluster_ip,
            _persona(node),
            manager_host,
            manager_port,
            manager_user,
            manager_password,
            version,
            certs,
            pki,
            label,
            on_status=on_status,
        )
    return client


def _member_ready(client: ManagerClient, cluster_ip: str) -> bool:
    try:
        entries = client.get_cluster_management_list()
    except ManagerAPIError:
        return False
    for entry in (entries[0].get("data", []) if entries else []):
        config = entry.get("configJson", {})
        if config.get("deviceIP") == cluster_ip and str(config.get("state", "")).lower() == "ready":
            return True
    return False


def _persona(node: Any) -> str:
    match = _PERSONA_RE.search(node.configuration or "")
    return match.group(1) if match else "COMPUTE_AND_DATA"


def _manager_number(label: str) -> int:
    match = re.search(r"(\d+)$", label)
    if match is None:
        log.error("Cannot read a Manager number from %s.", label)
        raise typer.Exit(1)
    return int(match.group(1))


def _restore_gateway_dns(
    cml_host: str, cml_user: str, cml_password: str, lab: Any, lab_name: str,
) -> None:
    ips = [
        ip
        for ip, kind in collect_control_components(lab)
        if kind == "vbond" and "." in ip
    ]
    if not ips:
        log.info("No Validator addresses found for Gateway DNS.")
        return
    _update_gateway_dns(cml_host, cml_user, cml_password, lab, lab_name, ips)


_RUNNING_STATES = {"BOOTED", "STARTED"}
_BOOTSTRAP_READY_STATES = {"tokengenerated", "bootstrapconfiggenerated"}
_DECOMMISSION_POLLS = 24
_DECOMMISSION_POLL_SECONDS = 5
_EDGE_USER = "admin"
_EDGE_PASSWORD = "admin"
_DATA_PLANE_POLLS = 20
_DATA_PLANE_POLL_SECONDS = 15
_OMP_SETTLE_SECONDS = 30
_CLI_ERROR_RE = re.compile(r"(?m)^% ")


def _install_edge_bootstrap(node: Any, bootstrap: str) -> None:
    """Wipe the node, write the bootstrap, then start it without waiting for the boot.

    CML accepts a configuration change only while the node is DEFINED_ON_CORE.
    STOPPED still has the old disk and rejects the write. A wiped boot is also
    the boot that reads the new cloud-init.
    """
    state = node.state
    if state in _RUNNING_STATES:
        node.stop(wait=True)
        state = "STOPPED"
    if state != "DEFINED_ON_CORE":
        node.wipe(wait=True)
    node.configuration = bootstrap
    node.start(wait=False)


class EdgeRepairError(Exception):
    pass


def _certificate_state(client: ManagerClient, uuid: str) -> str | None:
    device = client.find_vedge_certificate(uuid)
    if device is None:
        return None
    return str(device.get("vedgeCertificateState", "")).lower()


def _ensure_bootstrap_ready(
    client: ManagerClient,
    uuid: str,
    label: str,
    *,
    force: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Make sure the Manager will issue a bootstrap for this chassis.

    The Manager refuses a bootstrap unless the chassis is Token Generated or
    Bootstrap Config Generated. An edge wiped after it onboarded is still
    certinstalled, so its chassis is decommissioned to get a new token.
    """
    state = _certificate_state(client, uuid)
    if state is None:
        raise EdgeRepairError(f"{label} ({uuid}) is not on the WAN Edge list.")
    if state in _BOOTSTRAP_READY_STATES and not force:
        return
    log.info(
        "Decommissioning %s (%s, %s) so the Manager issues a new bootstrap token.",
        label, uuid, state or "no state",
    )
    client.decommission_vedge(uuid)
    for _ in range(_DECOMMISSION_POLLS):
        state = _certificate_state(client, uuid)
        if state in _BOOTSTRAP_READY_STATES:
            log.info("%s has a new bootstrap token.", label)
            return
        sleep(_DECOMMISSION_POLL_SECONDS)
    raise EdgeRepairError(
        f"{label} is {state or 'missing'} after decommission. "
        "The Manager did not issue a bootstrap token."
    )


def _prepare_edge(
    client: ManagerClient,
    node: Any,
    uuid: str,
    ip_type: str,
    on_status: Callable[[str], None],
    *,
    rebootstrap: bool,
) -> str:
    """Do the Manager steps for one edge and return its new bootstrap."""
    on_status(f"Checking the bootstrap token for {node.label}...")
    _ensure_bootstrap_ready(client, uuid, node.label, force=rebootstrap)
    on_status(f"Rebuilding bootstrap for {node.label}...")
    sdrouting = node.label.startswith("SD-Edge")
    group_name = "sdrouting_basic" if sdrouting else "edge_basic"
    group_id = _get_config_group_id(client, group_name)
    allowed = client.get_config_group_variable_names(group_id)
    number = _manager_number(node.label)
    variables = _edge_variables(node.label, number, ip_type, sdrouting)
    variables = _drop_unsupported_variables(variables, allowed)
    client.associate_config_group(group_id, [uuid])
    if sdrouting:
        client.set_config_group_variables(
            group_id, [{"device-id": uuid, "variables": variables}], solution="sd-routing",
        )
    else:
        client.set_config_group_variables(
            group_id, [{"device-id": uuid, "variables": variables}],
        )
    task_id = client.deploy_config_group(group_id, [uuid])
    client.wait_for_task(task_id)
    return client.get_bootstrap_config(
        uuid, wanif="GigabitEthernet1" if sdrouting else None,
    )


def _repair_edges(
    client: ManagerClient,
    lab: Any,
    ip_type: str,
    on_status: Callable[[str], None],
    *,
    rebootstrap: bool = False,
    clear_omp: Callable[[str], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Rebuild every SD-WAN edge and return the labels of the ones that failed.

    The Manager steps run for every edge first. Then every edge is wiped,
    written, and started without waiting for its boot, and the command waits
    once for all of them to onboard. One failed edge does not stop the others.
    With clear_omp, the rebuilt SD-WAN edges get a fresh OMP session once all
    of them have onboarded.
    """
    edges = [
        node
        for node in lab.nodes()
        if node.node_definition == "cat-sdwan-edge"
    ]
    if not edges:
        log.info("No edges in the lab.")
        return []
    prepared: list[tuple[Any, str, str]] = []
    repaired: list[str] = []
    repaired_labels: list[str] = []
    failed: list[str] = []
    for node in edges:
        uuid = bootstrap_uuid(node.configuration or "")
        if uuid is None:
            log.error("%s has no UUID in its bootstrap. Skipping it.", node.label)
            failed.append(node.label)
            continue
        try:
            bootstrap = _prepare_edge(
                client, node, uuid, ip_type, on_status, rebootstrap=rebootstrap,
            )
        except (EdgeRepairError, ManagerAPIError, CmlAPIError, RuntimeError) as exc:
            log.error("%s was not repaired: %s", node.label, exc)
            failed.append(node.label)
            continue
        prepared.append((node, uuid, bootstrap))
    for node, uuid, bootstrap in prepared:
        on_status(f"Wiping {node.label} and installing its bootstrap...")
        try:
            _install_edge_bootstrap(node, bootstrap)
        except (CmlAPIError, RuntimeError) as exc:
            log.error("%s was not repaired: %s", node.label, exc)
            failed.append(node.label)
            continue
        repaired.append(uuid)
        repaired_labels.append(node.label)
    if repaired:
        on_status(f"Waiting for edges to onboard (0/{len(repaired)})...")
        stuck = wait_for_edges_onboarded(
            client,
            repaired,
            timeout=_BOOT_TIMEOUT,
            on_progress=lambda done, total: on_status(
                f"Waiting for edges to onboard ({done}/{total})..."
            ),
        )
        for uuid, label in zip(repaired, list(repaired_labels)):
            if uuid in stuck:
                log.error("%s was not repaired: it did not onboard.", label)
                failed.append(label)
                repaired_labels.remove(label)
    sdwan_labels = [label for label in repaired_labels if not label.startswith("SD-Edge")]
    if clear_omp is not None and len(sdwan_labels) > 1:
        failed += _refresh_data_plane(client, sdwan_labels, clear_omp, on_status, sleep=sleep)
    return failed


def _system_ip(label: str) -> str:
    return f"10.0.0.{_manager_number(label)}"


def _bfd_down(client: ManagerClient, labels: list[str]) -> list[str]:
    """Return the edges that have no BFD session yet or any session not up."""
    down = []
    for label in labels:
        sessions = client.get_bfd_sessions(_system_ip(label))
        if not sessions or any(s.get("state") != "up" for s in sessions):
            down.append(label)
    return down


def _wait_for_controller(
    client: ManagerClient, labels: list[str], sleep: Callable[[float], None],
) -> None:
    for _ in range(_DATA_PLANE_POLLS):
        waiting = [
            label for label in labels
            if not any(
                c.get("peer-type") == "vsmart" and c.get("state") == "up"
                for c in client.get_control_connections(_system_ip(label))
            )
        ]
        if not waiting:
            return
        sleep(_DATA_PLANE_POLL_SECONDS)
    log.warning("No Controller connection yet on %s.", ", ".join(waiting))


def _wait_for_bfd(
    client: ManagerClient,
    labels: list[str],
    on_status: Callable[[str], None],
    sleep: Callable[[float], None],
) -> list[str]:
    down = labels
    for _ in range(_DATA_PLANE_POLLS):
        down = _bfd_down(client, labels)
        if not down:
            return []
        on_status(f"Waiting for BFD on {', '.join(down)}...")
        sleep(_DATA_PLANE_POLL_SECONDS)
    return down


def _refresh_data_plane(
    client: ManagerClient,
    labels: list[str],
    clear_omp: Callable[[str], None],
    on_status: Callable[[str], None],
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Clear OMP on the rebuilt edges, then return the ones whose BFD stays down.

    The Controller keeps a wiped edge's old TLOCs. An edge rebuilt while its
    peer is down learns the peer's old IPsec key and keeps sending with it
    after the peer comes back with a new one. A fresh OMP session makes the
    edge rebuild its tunnels from the current TLOCs.
    """
    on_status("Waiting for the edges to reach the Controller...")
    _wait_for_controller(client, labels, sleep)
    sleep(_OMP_SETTLE_SECONDS)
    targets = labels
    for attempt in (1, 2):
        for label in targets:
            on_status(f"Clearing OMP on {label}...")
            try:
                clear_omp(label)
                log.info("Cleared OMP on %s.", label)
            except (ConsoleError, paramiko.SSHException, OSError) as exc:
                log.warning("Could not clear OMP on %s: %s", label, exc)
        targets = _wait_for_bfd(client, labels, on_status, sleep)
        if not targets:
            log.info("BFD is up on %s.", ", ".join(labels))
            return []
        if attempt == 1:
            log.warning("BFD is still down on %s. Clearing OMP again.", ", ".join(targets))
    for label in targets:
        log.error("%s has BFD sessions down after clearing OMP twice.", label)
    return targets


def _console_clear_omp(
    cml_host: str, cml_user: str, cml_password: str, lab_title: str,
) -> Callable[[str], None]:
    def clear(label: str) -> None:
        output = run_exec_command(
            cml_host, cml_user, cml_password, lab_title, label, "clear sdwan omp all",
            username=_EDGE_USER, password=_EDGE_PASSWORD,
        )
        if _CLI_ERROR_RE.search(output):
            raise ConsoleError(f"clear sdwan omp all was rejected: {output.strip()[-200:]}")

    return clear


def _report_failed_edges(failed: list[str]) -> None:
    if failed:
        log.error("These edges were not repaired: %s", ", ".join(failed))
        raise typer.Exit(1)


def check_control_plane(client: ManagerClient, lab: Any) -> None:
    """Exit before any edge is touched unless the control plane is up.

    Validator and Controller nodes have to be BOOTED in CML, the Manager has to
    list a Validator and a Controller with certificates installed, and the
    config groups the edges use have to exist.
    """
    nodes = list(lab.nodes())
    problems: list[str] = []
    for definition, name in (
        ("cat-sdwan-validator", "Validator"),
        ("cat-sdwan-controller", "Controller"),
    ):
        found = [node for node in nodes if node.node_definition == definition]
        if not found:
            problems.append(f"no {name} node in the lab")
        for node in found:
            if node.state != "BOOTED":
                problems.append(f"{node.label} is {node.state} in CML")
    controllers = client.get_controllers()
    for device_type, name in (("vbond", "Validator"), ("vsmart", "Controller")):
        certified = [
            device for device in controllers
            if device.get("deviceType") == device_type
            and device.get("certInstallStatus") == "Installed"
        ]
        if not certified:
            problems.append(f"the Manager has no {name} with a certificate installed")
    edge_labels = [node.label for node in nodes if node.node_definition == "cat-sdwan-edge"]
    needed = {
        "sdrouting_basic" if label.startswith("SD-Edge") else "edge_basic"
        for label in edge_labels
    }
    groups = {group.get("name") for group in client.get_config_groups()}
    for name in sorted(needed - groups):
        problems.append(f"config group {name} is missing")
    if problems:
        for problem in problems:
            log.error("Control plane not ready: %s.", problem)
        log.error("Run csdwan repair to restore the control plane first. No edge was touched.")
        raise typer.Exit(1)


def run_edges(
    cml_host: str,
    cml_user: str,
    cml_password: str,
    manager_user: str,
    manager_password: str,
    version: str,
    lab_name: str,
    rebootstrap: bool = False,
) -> None:
    if manager_password == "admin":
        log.error("Cannot use default credentials. Update Manager password and try again.")
        raise typer.Exit(1)
    with task_progress(console) as update:
        cml = connect_cml(cml_host, cml_user, cml_password)
        try:
            update("Locating lab...")
            lab, manager_host, port = find_lab(cml, lab_name)
            update("Waiting for SD-WAN Manager...")
            client = wait_for_manager(
                manager_host, port, manager_user, manager_password, version, on_status=update,
            )
            try:
                update("Checking the control plane...")
                check_control_plane(client, lab)
                failed = _repair_edges(
                    client, lab, detect_ip_type(lab), update, rebootstrap=rebootstrap,
                    clear_omp=_console_clear_omp(cml_host, cml_user, cml_password, lab.title),
                )
                update("Triggering network rediscovery...")
                trigger_rediscovery(client)
            except ManagerAPIError as exc:
                log.error("%s", exc)
                raise typer.Exit(1)
            finally:
                client.logout()
        finally:
            cml.logout()
    _report_failed_edges(failed)
    console.print(f"[green]Edge repair complete.[/green] Lab '{lab_name}'.")


def _edge_variables(label: str, number: int, ip_type: str, sdrouting: bool) -> list[dict[str, Any]]:
    if sdrouting:
        variables: list[dict[str, Any]] = [
            {"name": "system_ip", "value": f"10.0.0.{number}"},
            {"name": "host_name", "value": label},
            {"name": "site_id", "value": number},
            {"name": "aaap", "value": _EDGE_PASSWORD},
        ]
        if ip_type in ("v4", "dual"):
            variables += [
                {"name": "global_vrf_gi1_inet_ip", "value": f"172.16.1.{number}"},
                {"name": "global_vrf_gi1_inet_mask", "value": "255.255.255.0"},
                {"name": "vrf1_gi3_lan_ip", "value": f"192.168.{number}.1"},
                {"name": "vrf1_gi3_lan_mask", "value": "255.255.255.0"},
                {"name": "vrf1_gi3_dhcp_mask", "value": "255.255.255.0"},
                {"name": "vrf1_gi3_dhcp_network", "value": f"192.168.{number}.0"},
                {"name": "vrf1_gi3_dhcp_address_exclude", "value": [f"192.168.{number}.1"]},
                {"name": "vrf1_gi3_dhcp_default_gateway", "value": f"192.168.{number}.1"},
            ]
        if ip_type in ("v6", "dual"):
            variables += [
                {"name": "global_vrf_gi1_inet_ipv6", "value": f"fc00:172:16:1::{number}/64"},
                {"name": "vrf1_gi3_lan_ipv6", "value": f"fc00:192:168:{number}::1/64"},
            ]
        return variables
    variables = [
        {"name": "system_ip", "value": f"10.0.0.{number}"},
        {"name": "host_name", "value": label},
        {"name": "site_id", "value": number},
        {"name": "pseudo_commit_timer", "value": 300},
        {"name": "ipv6_strict_control", "value": False},
        {"name": "aaa_password", "value": _EDGE_PASSWORD},
    ]
    if ip_type in ("v4", "dual"):
        variables += [
            {"name": "vpn0_gi1_inet_ip", "value": f"172.16.1.{number}"},
            {"name": "vpn0_gi1_inet_mask", "value": "255.255.255.0"},
            {"name": "vpn0_gi2_mpls_ip", "value": f"172.16.2.{number}"},
            {"name": "vpn0_gi2_mpls_mask", "value": "255.255.255.0"},
            {"name": "vpn1_gi3_lan_ip", "value": f"192.168.{number}.1"},
            {"name": "vpn1_gi3_lan_mask", "value": "255.255.255.0"},
            {"name": "vpn1_gi3_dhcp_network", "value": f"192.168.{number}.0"},
            {"name": "vpn1_gi3_dhcp_address_exclude", "value": [f"192.168.{number}.1"]},
            {"name": "vpn1_gi3_dhcp_default_gateway", "value": f"192.168.{number}.1"},
        ]
    if ip_type in ("v6", "dual"):
        variables += [
            {"name": "vpn0_gi1_inet_ipv6", "value": f"fc00:172:16:1::{number}/64"},
            {"name": "vpn0_gi2_mpls_ipv6", "value": f"fc00:172:16:2::{number}/64"},
            {"name": "vpn1_gi3_lan_ipv6", "value": f"fc00:192:168:{number}::1/64"},
        ]
    return variables
