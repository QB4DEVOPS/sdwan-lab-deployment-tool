import datetime
import json
import logging
import platform
import re
import subprocess
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import typer
from jinja2 import Environment, FileSystemLoader
from rich.markup import escape
from virl2_client import ClientLibrary

from catalyst_sdwan_lab.manager_client import ManagerAPIError, ManagerClient

from .staging import (
    format_elapsed,
    prepare_staged_lab,
    require_staging_cml,
)
from .utils import (
    CML_DEPLOY_TEMPLATES_DIR,
    CONTROLLER_PAT_OFFSET,
    CONTROLLER_TEMPLATES_DIR,
    JUMP_SSH_OFFSET,
    JUMP_VNC_OFFSET,
    MANAGER_SSH_OFFSET,
    SDWAN_CTRL_NODE_DEFS,
    VALIDATOR_FQDN,
    VALIDATOR_PAT_OFFSET,
    Certs,
    basic_configuration_path,
    configure_controller_network_settings,
    configure_manager,
    connect_cml,
    console,
    extract_org_name,
    licensed_nodes_in_topology,
    load_certs,
    manager_connection_lost,
    onboard_control_components,
    parse_version,
    require_node_licenses,
    resolve_image,
    sha512_crypt,
    task_progress,
    trigger_rediscovery,
    wait_for_manager,
)

log = logging.getLogger(__name__)

_TOPOLOGY_ENV = Environment(
    loader=FileSystemLoader(str(CML_DEPLOY_TEMPLATES_DIR)), trim_blocks=True
)


@dataclass
class _Images:
    manager: str
    controller: str
    validator: str


def run(
    cml_host: str,
    cml_user: str,
    cml_password: str,
    manager_ip: str,
    manager_port: int,
    manager_user: str,
    manager_password: str,
    manager_mask: str,
    manager_gateway: str,
    version: str,
    lab_name: str,
    bridge: str,
    dns_server: str,
    ip_type: str,
    retry: bool,
    patty: bool,
    serial_file: Path,
    pki: Literal["enterprise", "cisco"] = "enterprise",
    proxy_ip: str = "",
    proxy_port: str = "80",
    no_proxy: str = "",
    manager_cpus: int | None = None,
    manager_ram: int | None = None,
    controller_cpus: int | None = None,
    controller_ram: int | None = None,
    validator_cpus: int | None = None,
    validator_ram: int | None = None,
    print_lab_url: bool = False,
    open_lab: bool = False,
    share_nat: bool = False,
    staging: bool = False,
) -> None:
    if manager_password == "admin":
        log.error("Cannot use default credentials. Update Manager password and try again.")
        raise typer.Exit(1)
    major, minor, patch = parse_version(version)
    if (major, minor) < (20, 15):
        log.error("Minimum supported Manager version is 20.15. Got: %s", version)
        raise typer.Exit(1)
    if pki == "cisco" and (major, minor, patch) < (20, 18, 2):
        log.error("Cisco PKI requires Manager version 20.18.2 or later. Got: %s", version)
        raise typer.Exit(1)
    if retry and any(
        v is not None
        for v in (
            manager_cpus, manager_ram, controller_cpus,
            controller_ram, validator_cpus, validator_ram,
        )
    ):
        log.warning("CPU/RAM overrides are ignored with --retry; the lab already exists.")

    try:
        org_name = extract_org_name(serial_file)
    except ValueError as e:
        log.error("Invalid serial file: %s", e)
        raise typer.Exit(1)
    log.info("Organization name: %s", org_name)

    certs = load_certs()

    with task_progress(console) as update:
        cml = connect_cml(cml_host, cml_user, cml_password)
        if staging and retry:
            log.info("Staging is not repeated with --retry.")
        elif staging:
            require_staging_cml(cml)

        update("Checking SD-WAN images...")
        images = _check_images(cml, version)

        try:
            if retry:
                update("Locating existing lab...")
                lab = _find_lab(cml, manager_ip, manager_port)
                lab_url = _cml_lab_url(cml_host, lab.id)
                _present_lab(lab_url, print_lab_url=print_lab_url, open_lab=open_lab)
            else:
                update(f"Creating lab {lab_name}...")
                lab = _create_lab(
                    cml,
                    cml_host,
                    lab_name=lab_name,
                    images=images,
                    certs=certs,
                    org_name=org_name,
                    manager_ip=manager_ip,
                    manager_port=manager_port,
                    manager_user=manager_user,
                    manager_password=manager_password,
                    manager_mask=manager_mask,
                    manager_gateway=manager_gateway,
                    bridge="NAT" if patty else bridge,
                    dns_server=dns_server,
                    ip_type=ip_type,
                    patty=patty,
                    share_nat=share_nat,
                    manager_cpus=manager_cpus,
                    manager_ram=manager_ram,
                    controller_cpus=controller_cpus,
                    controller_ram=controller_ram,
                    validator_cpus=validator_cpus,
                    validator_ram=validator_ram,
                    print_lab_url=print_lab_url,
                    open_lab=open_lab,
                    staging=staging and not retry,
                    on_status=update,
                )
                lab_url = _cml_lab_url(cml_host, lab.id)

            if staging and not retry:
                log.warning(
                    "Staged startup. One start command starts every server. "
                    "Manager login often takes 10 to 15 minutes."
                )
            manager_started = time.monotonic()
            update("Waiting for SD-WAN Manager...")
            client = wait_for_manager(
                manager_ip,
                manager_port,
                manager_user,
                manager_password,
                version,
                on_status=update,
            )
            if staging and not retry:
                log.info(
                    "Manager01 login ready in %s.",
                    format_elapsed(time.monotonic() - manager_started),
                )
            _present_manager(
                f"https://{manager_ip}:{manager_port}",
                open_lab=open_lab,
            )
            try:
                for attempt in (1, 2):
                    try:
                        update("Configuring SD-WAN Manager...")
                        configure_manager(
                            client, version, org_name, certs.chain, pki=pki,
                            on_status=update,
                            proxy_ip=proxy_ip, proxy_port=proxy_port, no_proxy=no_proxy,
                        )

                        update("Adding control components...")
                        onboard_control_components(
                            client,
                            certs,
                            [("fc00:172:16::201", "vbond"), ("fc00:172:16::101", "vsmart")]
                            if ip_type == "v6"
                            else [("172.16.0.201", "vbond"), ("172.16.0.101", "vsmart")],
                            on_status=update,
                            pki=pki,
                        )

                        update("Uploading serial file...")
                        client.upload_serial_file(serial_file)

                        update("Importing basic configuration...")
                        _restore_basic_configuration(client, ip_type)

                        if (major, minor) >= (20, 18):
                            update("Configuring controller network settings...")
                            configure_controller_network_settings(client)
                        else:
                            update("Importing controller templates...")
                            template_id = _import_controller_templates(client, ip_type)

                            update("Attaching controller template...")
                            _attach_controller_template(client, ip_type, template_id)

                        update("Triggering network rediscovery...")
                        trigger_rediscovery(client)
                        break
                    except ManagerAPIError as e:
                        if attempt == 2 or not manager_connection_lost(e):
                            log.error("%s", e)
                            raise typer.Exit(1)
                        log.info(
                            "Manager closed the connection. Waiting for it to return, "
                            "then retrying setup..."
                        )
                        update("Waiting for SD-WAN Manager...")
                        try:
                            client.logout()
                        except Exception:
                            pass
                        client = wait_for_manager(
                            manager_ip,
                            manager_port,
                            manager_user,
                            manager_password,
                            version,
                            on_status=update,
                        )
            finally:
                client.logout()
        finally:
            cml.logout()

    log.info(
        "Deploy complete. Manager: https://%s:%s  org: %s  version: %s",
        manager_ip, manager_port, org_name, version,
    )
    if patty and share_nat:
        validator_port = manager_port + VALIDATOR_PAT_OFFSET
        controller_port = manager_port + CONTROLLER_PAT_OFFSET
        jump_ssh_port = manager_port + JUMP_SSH_OFFSET
        jump_vnc_port = manager_port + JUMP_VNC_OFFSET
        manager_ssh_port = manager_port + MANAGER_SSH_OFFSET
        log.info(
            "PAT Manager HTTPS %s, Validator SSH %s, Controller SSH %s, "
            "Jump SSH %s, Jump VNC %s, Manager SSH %s",
            manager_port,
            validator_port,
            controller_port,
            jump_ssh_port,
            jump_vnc_port,
            manager_ssh_port,
        )
        show_lab_url = print_lab_url or open_lab
        lab_line = f"  Lab:          {_lab_link(lab_url)}\n" if show_lab_url else ""
        console.print(
            "[green]Deploy complete.[/green]\n"
            f"{lab_line}"
            f"  Manager:      https://{escape(manager_ip)}:{manager_port}\n"
            f"  Manager SSH:  ssh admin@{escape(manager_ip)} -p {manager_ssh_port}\n"
            f"  Validator:    ssh admin@{escape(manager_ip)} -p {validator_port}\n"
            f"  Controller:   ssh admin@{escape(manager_ip)} -p {controller_port}\n"
            f"  Jump SSH:     ssh cisco@{escape(manager_ip)} -p {jump_ssh_port}\n"
            f"  Jump VNC:     {escape(manager_ip)}:{jump_vnc_port}"
        )
    elif print_lab_url or open_lab:
        console.print(
            "[green]Deploy complete.[/green]\n"
            f"  Lab:     {_lab_link(lab_url)}\n"
            f"  Manager: https://{escape(manager_ip)}:{manager_port}"
        )
    else:
        console.print(
            f"[green]Deploy complete.[/green] Manager: https://{escape(manager_ip)}:{manager_port}"
        )


_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_TEMPLATE_STRIP = {"templateId", "@rid", "createdBy", "createdOn", "lastUpdatedBy", "lastUpdatedOn"}


def _template_post_body(raw: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in raw.items() if k not in _TEMPLATE_STRIP}
    body["factoryDefault"] = False
    body["readonly"] = False
    return body


def _import_controller_templates(client: ManagerClient, ip_type: str) -> str:
    templates = {t["templateName"]: t["templateId"] for t in client.get_device_templates()}
    if "controller_basic" in templates:
        log.debug("controller_basic template already present — skipping")
        return templates["controller_basic"]

    feature_dir = CONTROLLER_TEMPLATES_DIR / "feature"
    template_files = list((feature_dir / "common").glob("*.json")) + list(
        (feature_dir / ip_type).glob("*.json")
    )

    id_map: dict[str, str] = {}
    for path in template_files:
        raw = json.loads(path.read_text())
        old_id: str = raw["templateId"]
        new_id = client.create_feature_template(_template_post_body(raw))
        id_map[old_id] = new_id
        log.debug("Feature template created: %s -> %s", path.stem, new_id)

    device_raw = json.loads((CONTROLLER_TEMPLATES_DIR / "device_template.json").read_text())
    remapped_text = _UUID_RE.sub(lambda m: id_map.get(m.group(), m.group()), json.dumps(device_raw))
    template_id = client.create_device_template(_template_post_body(json.loads(remapped_text)))
    log.info("Controller templates imported")
    return template_id


def _attach_controller_template(
    client: ManagerClient,
    ip_type: str,
    template_id: str,
    controller_ips: set[str] | None = None,
) -> None:
    all_controllers = client.get_controllers()
    controllers = [
        d for d in all_controllers
        if d.get("personality") == "vsmart"
        and not d.get("template")
        and (controller_ips is None or d.get("deviceIP") in controller_ips)
    ]
    if not controllers:
        log.debug("All controllers already have a template — skipping attach")
        return

    devices = []
    for d in controllers:
        dev_ip = d["deviceIP"]
        last_octet = dev_ip.split(".")[-1] if "." in dev_ip else dev_ip.split(":")[-1]
        variables: dict[str, Any] = {
            "csv-status": "complete",
            "csv-deviceId": d["uuid"],
            "csv-deviceIP": f"100.0.0.{last_octet}",
            "csv-host-name": f"Controller{last_octet[-2:]}",
            "//system/host-name": f"Controller{last_octet[-2:]}",
            "//system/system-ip": f"100.0.0.{last_octet}",
            "//system/site-id": "100",
            "csv-templateId": template_id,
        }
        if ip_type in ("v4", "dual"):
            variables["/0/eth1/interface/ip/address"] = f"172.16.0.{last_octet}/24"
        if ip_type in ("v6", "dual"):
            variables["/0/eth1/interface/ipv6/address"] = f"fc00:172:16::{last_octet}/64"
        devices.append(variables)

    task_id = client.attach_device_template(template_id, devices)
    client.wait_for_task(task_id)
    log.info("Controller template attached to %d controller(s)", len(devices))


def _restore_basic_configuration(client: ManagerClient, ip_type: str) -> None:
    existing = {g.get("name") for g in client.get_config_groups()}
    if "edge_basic" in existing and "sdrouting_basic" in existing:
        log.debug("Basic configuration already imported — skipping")
        return
    task_id = client.import_configuration(basic_configuration_path(ip_type))
    client.wait_for_task(task_id)
    log.info("Basic configuration imported")


def _check_images(cml: ClientLibrary, version: str) -> _Images:
    results: dict[str, str] = {}
    for node_type in SDWAN_CTRL_NODE_DEFS:
        image_id = resolve_image(cml, node_type, version)
        results[node_type] = image_id
        log.info("Image OK: %s", image_id)
    return _Images(
        manager=results["cat-sdwan-manager"],
        controller=results["cat-sdwan-controller"],
        validator=results["cat-sdwan-validator"],
    )


def _cml_lab_url(cml_host: str, lab_id: str) -> str:
    host = cml_host.strip().rstrip("/")
    if "://" not in host:
        host = f"https://{host}"
    return f"{host}/lab/{lab_id}"


def _lab_link(lab_url: str) -> str:
    return f"[link={lab_url}]{escape(lab_url)}[/link]"


def _print_lab_link(lab_url: str) -> None:
    log.info("Lab: %s", lab_url)
    console.print(f"Lab: {_lab_link(lab_url)}")


def _present_lab(lab_url: str, *, print_lab_url: bool, open_lab: bool) -> None:
    """Show the lab page. Opening it still prints the URL."""
    if open_lab:
        log.info("Opening lab page.")
        try:
            if not webbrowser.open(lab_url):
                log.warning("Could not open the lab page.")
        except Exception as exc:
            log.warning("Could not open the lab page: %s", exc)
    if print_lab_url or open_lab:
        _print_lab_link(lab_url)


def _present_manager(manager_url: str, *, open_lab: bool) -> None:
    """Open the Manager website once login succeeds. Opening it still prints the URL."""
    if not open_lab:
        return
    log.info("Opening Manager page.")
    try:
        if not webbrowser.open(manager_url):
            log.warning("Could not open the Manager page.")
    except Exception as exc:
        log.warning("Could not open the Manager page: %s", exc)
    log.info("Manager: %s", manager_url)
    console.print(f"Manager: {_lab_link(manager_url)}")


def _find_lab(cml: ClientLibrary, manager_ip: str, manager_port: int) -> Any:
    needle = f"manager_external_ip = {manager_ip}:{manager_port}"
    for lab in cml.all_labs(show_all=True):
        if lab.notes and needle in lab.notes:
            log.info("Found existing lab: %s", lab.title)
            return lab
    log.error(
        "Retry flag set but no lab found with Manager IP %s:%s.", manager_ip, manager_port
    )
    raise typer.Exit(1)


def _create_lab(
    cml: ClientLibrary,
    cml_host: str,
    lab_name: str,
    images: _Images,
    certs: Certs,
    org_name: str,
    manager_ip: str,
    manager_port: int,
    manager_user: str,
    manager_password: str,
    manager_mask: str,
    manager_gateway: str,
    bridge: str,
    dns_server: str,
    ip_type: str,
    patty: bool,
    share_nat: bool = False,
    manager_cpus: int | None = None,
    manager_ram: int | None = None,
    controller_cpus: int | None = None,
    controller_ram: int | None = None,
    validator_cpus: int | None = None,
    validator_ram: int | None = None,
    print_lab_url: bool = False,
    open_lab: bool = False,
    staging: bool = False,
    on_status: Any = None,
) -> Any:
    existing = [lab.title for lab in cml.all_labs(show_all=True)]
    if lab_name in existing:
        log.error(
            "Lab '%s' already exists. Use a different name or --retry to resume.", lab_name
        )
        raise typer.Exit(1)

    if not patty:
        _check_ip_free(manager_ip)

    encrypted_password = sha512_crypt(manager_password)
    now = (
        datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
        + "+00:00"
    )
    topology = _TOPOLOGY_ENV.get_template("cml-base-topology.j2").render(
        title=lab_name,
        manager_image=images.manager,
        controller_image=images.controller,
        validator_image=images.validator,
        root_ca=certs.chain,
        org_name=org_name,
        validator_fqdn=VALIDATOR_FQDN,
        manager_num="1",
        controller_num="01",
        validator_num="01",
        manager_user=manager_user,
        manager_pass=encrypted_password,
        manager_external_ip=manager_ip,
        external_subnet_mask=manager_mask,
        external_gateway=manager_gateway,
        bridge=bridge,
        dns_server=dns_server,
        ip_type=ip_type,
        manager_port=manager_port,
        validator_pat_port=manager_port + VALIDATOR_PAT_OFFSET,
        controller_pat_port=manager_port + CONTROLLER_PAT_OFFSET,
        jump_ssh_port=manager_port + JUMP_SSH_OFFSET,
        jump_vnc_port=manager_port + JUMP_VNC_OFFSET,
        manager_ssh_port=manager_port + MANAGER_SSH_OFFSET,
        alpine_image=_desktop_image_id(cml) if share_nat else "",
        patty_used=patty,
        share_nat=share_nat,
        password_change_time=now,
        persona="COMPUTE_AND_DATA",
        manager_cpus=manager_cpus,
        manager_ram=manager_ram,
        controller_cpus=controller_cpus,
        controller_ram=controller_ram,
        validator_cpus=validator_cpus,
        validator_ram=validator_ram,
    )

    require_node_licenses(cml, licensed_nodes_in_topology(topology))
    log.info("Importing lab '%s' to CML...", lab_name)
    lab = cml.import_lab(topology, lab_name)
    _present_lab(
        _cml_lab_url(cml_host, lab.id),
        print_lab_url=print_lab_url,
        open_lab=open_lab,
    )
    if staging:
        prepare_staged_lab(lab)
    log.info("Starting lab nodes...")
    lab.start()
    return lab


def _desktop_image_id(cml: ClientLibrary) -> str:
    images = cml.definitions.image_definitions_for_node_definition("desktop")
    if not images:
        log.warning("No Alpine desktop image in CML. Jump host will not be added.")
        return ""
    return images[0]["id"]


def _check_ip_free(ip: str) -> None:
    flag = "-n" if platform.system().lower() == "windows" else "-c"
    result = subprocess.call(
        ["ping", flag, "1", ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    if result == 0:
        log.error(
            "IP %s is already in use. Resolve the conflict or use a different Manager IP.", ip
        )
        raise typer.Exit(1)
