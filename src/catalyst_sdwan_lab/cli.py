import ipaddress
import logging
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.logging import RichHandler

from catalyst_sdwan_lab import __version__
from catalyst_sdwan_lab.lab_env import LabEnvError, load_lab_env, load_startup_env
from catalyst_sdwan_lab.tasks import add as _add
from catalyst_sdwan_lab.tasks import backup as _backup
from catalyst_sdwan_lab.tasks import delete as _delete
from catalyst_sdwan_lab.tasks import deploy as _deploy
from catalyst_sdwan_lab.tasks import images as _images
from catalyst_sdwan_lab.tasks import repair as _repair
from catalyst_sdwan_lab.tasks import restore as _restore
from catalyst_sdwan_lab.tasks import setup as _setup
from catalyst_sdwan_lab.tasks import sign as _sign
from catalyst_sdwan_lab.tasks.utils import (
    DEFAULT_SERIAL_FILE,
    PatPortError,
    console,
    resolve_pat_port,
)

load_startup_env()

app = typer.Typer(no_args_is_help=True)
images_app = typer.Typer(no_args_is_help=True)
app.add_typer(images_app, name="images", help="Manage SD-WAN software images in CML.")


@dataclass
class _State:
    cml_host: str | None = None
    cml_user: str | None = None
    cml_password: str | None = None
    verbose: bool = False
    debug: bool = False


_state = _State()
log = logging.getLogger(__name__)


def _validate_manager_mode(
    manager_ip: Optional[str],
    manager_port: Optional[int],
    manager_mask: Optional[str],
    manager_gateway: Optional[str],
    bridge: Optional[str] = None,
) -> bool:
    patty = manager_port is not None
    if patty:
        forbidden = [
            name
            for name, val in [
                ("--manager-ip", manager_ip),
                ("--manager-mask", manager_mask),
                ("--manager-gateway", manager_gateway),
                ("--bridge", bridge),
            ]
            if val
        ]
        if forbidden:
            log.error(
                "--pat-port (PATty mode) cannot be combined with %s.",
                ", ".join(forbidden),
            )
            raise typer.Exit(1)
    elif not any([manager_ip, manager_mask, manager_gateway]):
        log.error(
            "Specify --pat-port for PATty mode, or "
            "--manager-ip / --manager-mask / --manager-gateway for direct mode."
        )
        raise typer.Exit(1)
    else:
        missing = [
            name
            for name, val in [
                ("--manager-ip", manager_ip),
                ("--manager-mask", manager_mask),
                ("--manager-gateway", manager_gateway),
            ]
            if not val
        ]
        if missing:
            log.error("Direct mode requires: %s", ", ".join(missing))
            raise typer.Exit(1)
    return patty


def _configure_logging(verbose: bool, debug: bool) -> None:
    level = logging.DEBUG if debug else logging.INFO if verbose else logging.WARNING
    handler = RichHandler(console=console, show_time=False, show_path=False)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logging.basicConfig(level=level, handlers=[handler])
    logging.getLogger("virl2_client.virl2_client").addFilter(
        lambda r: "SSL Verification disabled" not in r.getMessage()
        and "Unable to authenticate" not in r.getMessage()
    )
    logging.getLogger("urllib3.connectionpool").addFilter(
        lambda r: "Max retries exceeded" not in r.getMessage()
        and "Failed to establish a new connection" not in r.getMessage()
    )
    if not debug:
        logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _cml_credentials() -> tuple[str, str, str]:
    host = _state.cml_host or typer.prompt("CML IP address")
    user = _state.cml_user or typer.prompt("CML username")
    password = _state.cml_password or typer.prompt("CML password", hide_input=True)
    return host, user, password


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"catalyst-sdwan-lab {__version__}")
        raise typer.Exit()


def _env_file_callback(path: Optional[Path]) -> None:
    if path is None:
        return
    try:
        load_lab_env(path, required=True)
    except LabEnvError as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.callback()
def _main(
    cml_host: Annotated[
        Optional[str], typer.Option("--cml", "-c", envvar="CML_IP", help="CML hostname or IP")
    ] = None,
    cml_user: Annotated[
        Optional[str], typer.Option("--user", "-u", envvar="CML_USER", help="CML username")
    ] = None,
    cml_password: Annotated[
        Optional[str],
        typer.Option(
            "--password", "-p", envvar="CML_PASSWORD", help="CML password", hide_input=True
        ),
    ] = None,
    env_file: Annotated[
        Optional[Path],
        typer.Option(
            "--env-file",
            envvar="CSDWAN_ENV_FILE",
            callback=_env_file_callback,
            is_eager=True,
            help=(
                "Opt-in path to a lab.env or .env file. No file is read unless "
                "this flag or CSDWAN_ENV_FILE is set. Existing environment variables win. "
                "Place the flag before the command. Leave LAB_NAME and PAT_PORT off a "
                "shared file. Pass --lab and --pat-port on each command. Two deploys "
                "need different names and ports. Those flags win over the file"
            ),
        ),
    ] = None,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Show INFO level output")
    ] = False,
    debug: Annotated[
        bool, typer.Option("--debug", help="Show DEBUG level output including HTTP requests")
    ] = False,
    _version: Annotated[
        Optional[bool],
        typer.Option(
            "--version", callback=_version_callback, is_eager=True,
            expose_value=False, help="Show version and exit",
        ),
    ] = None,
) -> None:
    _state.cml_host = cml_host
    _state.cml_user = cml_user
    _state.cml_password = cml_password
    _state.verbose = verbose
    _state.debug = debug
    _configure_logging(verbose, debug)


@app.command()
def setup() -> None:
    """Prepare CML for SD-WAN lab deployment. Run after install and after tool upgrades."""
    _setup.run(*_cml_credentials())


@app.command()
def deploy(
    version: Annotated[str, typer.Argument(help="SD-WAN software version (e.g. 20.15.1)")],
    manager_ip: Annotated[
        Optional[str],
        typer.Option("--manager-ip", envvar="MANAGER_IP", help="Manager IP (direct mode)"),
    ] = None,
    manager_port: Annotated[
        Optional[int],
        typer.Option(
            "--manager-port",
            envvar="MANAGER_PORT",
            help="Starting PATty port (same as --pat-port)",
        ),
    ] = None,
    pat_port: Annotated[
        Optional[int],
        typer.Option(
            "--pat-port",
            envvar="PAT_PORT",
            help=(
                "Starting PATty port, 2000-7988. Manager HTTPS on this port. "
                "With --share-nat: Validator SSH +1, Controller SSH +2, "
                "Jump SSH +3, Jump VNC +4, Manager SSH +5. "
                "Pass it on each command. Two deploys on one CML host need different ports"
            ),
        ),
    ] = None,
    manager_user: Annotated[
        str, typer.Option("--manager-user", envvar="MANAGER_USER", help="Manager username",
                          prompt="Manager username")
    ] = "admin",
    manager_pass: Annotated[
        str,
        typer.Option(
            "--manager-pass", envvar="MANAGER_PASSWORD", help="Manager password",
            hide_input=True, prompt="Manager password"
        ),
    ] = ...,  # type: ignore[assignment]
    manager_mask: Annotated[
        Optional[str],
        typer.Option("--manager-mask", envvar="MANAGER_MASK", help="Manager mask (direct mode)"),
    ] = None,
    manager_gateway: Annotated[
        Optional[str],
        typer.Option(
            "--manager-gateway", envvar="MANAGER_GATEWAY", help="Manager gateway (direct mode)"
        ),
    ] = None,
    lab_name: Annotated[
        str,
        typer.Option(
            "--lab",
            envvar="LAB_NAME",
            help=(
                "CML lab name. Pass it on each command. Leave LAB_NAME out of a "
                "shared env file so two deploys can use different names"
            ),
            prompt="Lab name",
        ),
    ] = ...,  # type: ignore[assignment]
    bridge: Annotated[
        Optional[str], typer.Option("--bridge", help="CML bridge name (direct mode)")
    ] = None,
    dns_server: Annotated[
        str, typer.Option("--dns", help="DNS server for lab nodes")
    ] = "192.168.255.1",
    ip_type: Annotated[
        str, typer.Option("--ip-type", help="IP addressing: v4, v6, or dual")
    ] = "v4",
    retry: Annotated[
        bool, typer.Option("--retry", help="Skip lab creation and resume Manager onboarding")
    ] = False,
    print_lab_url: Annotated[
        bool,
        typer.Option(
            "--print-lab-url",
            help="Print the CML lab page when the lab is created and again when deploy finishes",
        ),
    ] = False,
    open_lab: Annotated[
        bool,
        typer.Option(
            "--open-lab",
            help=(
                "Open the CML lab page when the lab is created, and open the "
                "Manager website when Manager login succeeds"
            ),
        ),
    ] = False,
    share_nat: Annotated[
        bool,
        typer.Option(
            "--share-nat",
            help=(
                "Connect Manager, Validator, Controller, and Jump eth0 to NAT through a Mgmt "
                "switch and publish their ports. Jump eth1 is 172.16.1.250 on INET. "
                "Off unless set. Requires --pat-port"
            ),
        ),
    ] = False,
    staging: Annotated[
        bool,
        typer.Option(
            "--staging",
            help=(
                "Start the lab with CML node staging. Requires CML 2.10 or later. "
                "One start command starts every server. Higher priority boots "
                "first: underlay and Gateway 400, Manager01 300, Validator 200, "
                "Controller 100. A node that fails to boot aborts the start. "
                "Not repeated with --retry. Off unless set"
            ),
        ),
    ] = False,
    serial_file: Annotated[
        Optional[Path],
        typer.Option("--serial-file", help="Custom .viptela file (org name extracted for file)"),
    ] = None,
    pki: Annotated[
        str, typer.Option("--pki", help="Certificate signing mode: enterprise or cisco")
    ] = "enterprise",
    proxy_ip: Annotated[
        Optional[str],
        typer.Option("--proxy-ip", envvar="PROXY_IP", help="HTTP proxy IP or hostname"),
    ] = None,
    proxy_port: Annotated[
        str, typer.Option("--proxy-port", envvar="PROXY_PORT", help="HTTP proxy port")
    ] = "80",
    no_proxy: Annotated[
        str,
        typer.Option(
            "--no-proxy", envvar="NO_PROXY",
            help="Additional no-proxy entries (10.*, 172.*, 192.168.* are always excluded)",
        ),
    ] = "",
    manager_cpus: Annotated[
        Optional[int],
        typer.Option("--manager-cpus", envvar="MANAGER_CPUS",
                     help="Override number of CPUs for the Manager node"),
    ] = None,
    manager_ram: Annotated[
        Optional[int],
        typer.Option("--manager-ram", envvar="MANAGER_RAM",
                     help="Override RAM in MB for the Manager node"),
    ] = None,
    controller_cpus: Annotated[
        Optional[int],
        typer.Option("--controller-cpus", envvar="CONTROLLER_CPUS",
                     help="Override number of CPUs for the Controller node"),
    ] = None,
    controller_ram: Annotated[
        Optional[int],
        typer.Option("--controller-ram", envvar="CONTROLLER_RAM",
                     help="Override RAM in MB for the Controller node"),
    ] = None,
    validator_cpus: Annotated[
        Optional[int],
        typer.Option("--validator-cpus", envvar="VALIDATOR_CPUS",
                     help="Override number of CPUs for the Validator node"),
    ] = None,
    validator_ram: Annotated[
        Optional[int],
        typer.Option("--validator-ram", envvar="VALIDATOR_RAM",
                     help="Override RAM in MB for the Validator node"),
    ] = None,
) -> None:
    """Deploy a Catalyst SD-WAN lab in CML."""
    if pki not in ("enterprise", "cisco"):
        log.error("--pki must be 'enterprise' or 'cisco', got: %s", pki)
        raise typer.Exit(1)
    if manager_ip and manager_ip.lower().startswith("pat:"):
        log.error(
            "The 'pat:<port>' syntax is no longer supported. "
            "Use --pat-port <port> instead."
        )
        raise typer.Exit(1)
    if manager_ip:
        try:
            ipaddress.ip_address(manager_ip)
        except ValueError:
            log.error("--manager-ip must be a valid IP address, got: %s", manager_ip)
            raise typer.Exit(1)
    try:
        manager_port = resolve_pat_port(pat_port, manager_port)
    except PatPortError as exc:
        log.error("%s", exc)
        raise typer.Exit(1)
    patty = _validate_manager_mode(manager_ip, manager_port, manager_mask, manager_gateway, bridge)
    if share_nat and not patty:
        log.error("--share-nat requires --pat-port.")
        raise typer.Exit(1)
    cml_host, cml_user, cml_password = _cml_credentials()
    _deploy.run(
        cml_host=cml_host,
        cml_user=cml_user,
        cml_password=cml_password,
        manager_ip=cml_host if patty else manager_ip or "",
        manager_port=manager_port or 443,
        manager_user=manager_user,
        manager_password=manager_pass,
        manager_mask=manager_mask or "",
        manager_gateway=manager_gateway or "",
        version=version,
        lab_name=lab_name,
        bridge=bridge or "System Bridge",
        dns_server=dns_server,
        ip_type=ip_type,
        retry=retry,
        patty=patty,
        serial_file=serial_file or DEFAULT_SERIAL_FILE,
        pki=pki,  # type: ignore[arg-type]
        proxy_ip=proxy_ip or "",
        proxy_port=proxy_port,
        no_proxy=no_proxy,
        manager_cpus=manager_cpus,
        manager_ram=manager_ram,
        controller_cpus=controller_cpus,
        controller_ram=controller_ram,
        validator_cpus=validator_cpus,
        validator_ram=validator_ram,
        print_lab_url=print_lab_url,
        open_lab=open_lab,
        share_nat=share_nat,
        staging=staging,
    )


@app.command()
def delete(
    lab_name: Annotated[
        str, typer.Option(
            "--lab",
            envvar="LAB_NAME",
            help=(
                "CML lab name. Pass it on each command. Leave LAB_NAME out of a "
                "shared env file so two deploys can use different names"
            ),
        )
    ] = ...,  # type: ignore[assignment]
    force: Annotated[
        bool, typer.Option("--force", "-f", help="Skip confirmation prompt")
    ] = False,
) -> None:
    """Delete a Catalyst SD-WAN lab from CML."""
    _delete.run(*_cml_credentials(), lab_name, force=force)


@app.command()
def sign(
    csr_file: Annotated[Path, typer.Argument(help="Path to CSR file (.txt or .pem)")],
    output: Annotated[
        Optional[Path], typer.Option("--output", "-o", help="Write signed certificate to file")
    ] = None,
) -> None:
    """Sign a CSR with the lab CA and print the certificate to stdout."""
    _sign.run(csr_file, output)


_DEVICE_TYPES: dict[str, str] = {
    "manager": "manager",
    "managers": "manager",
    "controller": "controller",
    "controllers": "controller",
    "validator": "validator",
    "validators": "validator",
    "edge": "edge",
    "edges": "edge",
    "sdrouting": "sdrouting",
    "edge-manual": "edge-manual",
    "edge-manuals": "edge-manual",
}


class ManagerPersona(str, Enum):
    compute_and_data = "compute-and-data"
    compute = "compute"
    data = "data"

    def to_api_value(self) -> str:
        return self.value.upper().replace("-", "_")


@app.command()
def add(
    count: Annotated[int, typer.Argument(help="Number of devices to add")],
    device_type: Annotated[
        str,
        typer.Argument(
            help=(
                "Device type: manager(s), controller(s), validator(s), edge(s), "
                "sdrouting, edge-manual"
            )
        ),
    ],
    version: Annotated[str, typer.Argument(help="SD-WAN software version (e.g. 20.15.1)")],
    lab_name: Annotated[
        str, typer.Option(
            "--lab",
            envvar="LAB_NAME",
            help=(
                "CML lab name. Pass it on each command. Leave LAB_NAME out of a "
                "shared env file so two deploys can use different names"
            ),
        )
    ] = ...,  # type: ignore[assignment]
    manager_user: Annotated[
        str, typer.Option("--manager-user", envvar="MANAGER_USER", help="Manager username",
                          prompt="Manager username")
    ] = "admin",
    manager_pass: Annotated[
        str,
        typer.Option(
            "--manager-pass", envvar="MANAGER_PASSWORD", help="Manager password",
            hide_input=True, prompt="Manager password"
        ),
    ] = ...,  # type: ignore[assignment]
    persona: Annotated[
        ManagerPersona,
        typer.Option("--persona", help="Manager persona (only for manager(s) device type)"),
    ] = ManagerPersona.compute_and_data,
    cpus: Annotated[
        Optional[int], typer.Option("--cpus", help="Override number of CPUs for each node")
    ] = None,
    ram: Annotated[
        Optional[int], typer.Option("--ram", help="Override RAM in MB for each node")
    ] = None,
) -> None:
    """Add devices to an existing SD-WAN lab."""
    if count < 1:
        log.error("Count must be at least 1.")
        raise typer.Exit(1)
    device = _DEVICE_TYPES.get(device_type.lower())
    if device is None:
        log.error(
            "Unknown device type '%s'. Valid: manager, controller, validator, edge, "
            "sdrouting, edge-manual.",
                device_type,
        )
        raise typer.Exit(1)
    if device in ("controller", "validator"):
        _add.run_control_component(
            *_cml_credentials(),
            lab_name=lab_name,
            version=version,
            manager_user=manager_user,
            manager_password=manager_pass,
            count=count,
            device_type=device,  # type: ignore[arg-type]
            cpus=cpus,
            ram=ram,
        )
    elif device == "edge":
        _add.run_edge(
            *_cml_credentials(),
            lab_name=lab_name,
            version=version,
            manager_user=manager_user,
            manager_password=manager_pass,
            count=count,
            cpus=cpus,
            ram=ram,
        )
    elif device == "edge-manual":
        _add.run_edge_manual(
            *_cml_credentials(),
            lab_name=lab_name,
            version=version,
            count=count,
            cpus=cpus,
            ram=ram,
        )
    elif device == "sdrouting":
        _add.run_sdrouting(
            *_cml_credentials(),
            lab_name=lab_name,
            version=version,
            manager_user=manager_user,
            manager_password=manager_pass,
            count=count,
            cpus=cpus,
            ram=ram,
        )
    elif device == "manager":
        _add.run_managers(
            *_cml_credentials(),
            lab_name=lab_name,
            version=version,
            manager_user=manager_user,
            manager_password=manager_pass,
            count=count,
            persona=persona.to_api_value(),
            cpus=cpus,
            ram=ram,
        )


@app.command()
def backup(
    lab_name: Annotated[
        str, typer.Option(
            "--lab",
            envvar="LAB_NAME",
            help=(
                "CML lab name. Pass it on each command. Leave LAB_NAME out of a "
                "shared env file so two deploys can use different names"
            ),
        )
    ] = ...,  # type: ignore[assignment]
    manager_user: Annotated[
        str, typer.Option("--manager-user", envvar="MANAGER_USER", help="Manager username",
                          prompt="Manager username")
    ] = "admin",
    manager_pass: Annotated[
        str,
        typer.Option(
            "--manager-pass", envvar="MANAGER_PASSWORD", help="Manager password",
            hide_input=True, prompt="Manager password"
        ),
    ] = ...,  # type: ignore[assignment]
    output: Annotated[
        Optional[Path],
        typer.Option("--output", "-o", help="Output path (default: <lab>-<date>.zip)"),
    ] = None,
    directory: Annotated[
        bool, typer.Option("--directory", "-d", help="Save as unpacked directory instead of zip")
    ] = False,
) -> None:
    """Back up a running SD-WAN lab (topology + Manager config)."""
    _backup.run(
        *_cml_credentials(),
        lab_name=lab_name,
        manager_user=manager_user,
        manager_password=manager_pass,
        output=output,
        directory=directory,
    )


@app.command()
def restore(
    backup: Annotated[Path, typer.Argument(help="Backup zip file or directory")],
    lab_name: Annotated[
        str, typer.Option(
            "--lab",
            envvar="LAB_NAME",
            help=(
                "CML lab name. Pass it on each command. Leave LAB_NAME out of a "
                "shared env file so two deploys can use different names"
            ),
        )
    ] = ...,  # type: ignore[assignment]
    manager_ip: Annotated[
        Optional[str],
        typer.Option("--manager-ip", envvar="MANAGER_IP", help="Manager IP (direct mode)"),
    ] = None,
    manager_port: Annotated[
        Optional[int],
        typer.Option(
            "--manager-port",
            envvar="MANAGER_PORT",
            help="Starting PATty port (same as --pat-port)",
        ),
    ] = None,
    pat_port: Annotated[
        Optional[int],
        typer.Option(
            "--pat-port",
            envvar="PAT_PORT",
            help=(
                "Starting PATty port. Manager HTTPS on this port. "
                "A shared-NAT backup also republishes Validator SSH +1, "
                "Controller SSH +2, Jump SSH +3, Jump VNC +4, and Manager SSH +5. "
                "Pass it on each command. Two deploys on one CML host need different ports"
            ),
        ),
    ] = None,
    manager_user: Annotated[
        str, typer.Option("--manager-user", envvar="MANAGER_USER", help="Manager username",
                          prompt="Manager username")
    ] = "admin",
    manager_pass: Annotated[
        str,
        typer.Option(
            "--manager-pass", envvar="MANAGER_PASSWORD", help="Manager password",
            hide_input=True, prompt="Manager password"
        ),
    ] = ...,  # type: ignore[assignment]
    manager_mask: Annotated[
        Optional[str],
        typer.Option("--manager-mask", envvar="MANAGER_MASK", help="Manager mask (direct mode)"),
    ] = None,
    manager_gateway: Annotated[
        Optional[str],
        typer.Option(
            "--manager-gateway", envvar="MANAGER_GATEWAY", help="Manager gateway (direct mode)"
        ),
    ] = None,
    serial_file: Annotated[
        Optional[Path],
        typer.Option("--serial-file", help="Custom .viptela serial file"),
    ] = None,
    control_version: Annotated[
        Optional[str],
        typer.Option(
            "--contr-version", help="Override control plane version (not older than backup)"
        ),
    ] = None,
    edge_version: Annotated[
        Optional[str],
        typer.Option("--edge-version", help="Override edge version (not older than backup)"),
    ] = None,
    delete_existing: Annotated[
        bool, typer.Option("--delete-existing", help="Delete existing lab before restoring")
    ] = False,
    retry: Annotated[
        bool, typer.Option("--retry", help="Resume from Manager boot, skipping lab import")
    ] = False,
    pki: Annotated[
        str, typer.Option("--pki", help="Certificate signing mode: enterprise or cisco")
    ] = "enterprise",
    proxy_ip: Annotated[
        Optional[str],
        typer.Option("--proxy-ip", envvar="PROXY_IP", help="HTTP proxy IP or hostname"),
    ] = None,
    proxy_port: Annotated[
        str, typer.Option("--proxy-port", envvar="PROXY_PORT", help="HTTP proxy port")
    ] = "80",
    no_proxy: Annotated[
        str,
        typer.Option(
            "--no-proxy", envvar="NO_PROXY",
            help="Additional no-proxy entries (10.*, 172.*, 192.168.* are always excluded)",
        ),
    ] = "",
) -> None:
    """Restore a Catalyst SD-WAN lab from a backup archive."""
    if pki not in ("enterprise", "cisco"):
        log.error("--pki must be 'enterprise' or 'cisco', got: %s", pki)
        raise typer.Exit(1)
    try:
        manager_port = resolve_pat_port(pat_port, manager_port)
    except PatPortError as exc:
        log.error("%s", exc)
        raise typer.Exit(1)
    patty = _validate_manager_mode(manager_ip, manager_port, manager_mask, manager_gateway)
    cml_host, cml_user, cml_password = _cml_credentials()
    _restore.run(
        cml_host=cml_host,
        cml_user=cml_user,
        cml_password=cml_password,
        lab_name=lab_name,
        manager_user=manager_user,
        manager_password=manager_pass,
        manager_ip=cml_host if patty else manager_ip or "",
        manager_port=manager_port or 443,
        manager_mask=manager_mask or "",
        manager_gateway=manager_gateway or "",
        backup=backup,
        serial_file=serial_file or DEFAULT_SERIAL_FILE,
        control_version=control_version,
        edge_version=edge_version,
        delete_existing=delete_existing,
        retry=retry,
        patty=patty,
        pki=pki,  # type: ignore[arg-type]
        proxy_ip=proxy_ip or "",
        proxy_port=proxy_port,
        no_proxy=no_proxy,
    )


_REBOOTSTRAP_HELP = (
    "Decommission every SD-WAN edge chassis so the Manager issues a new bootstrap "
    "token, even one it already shows as ready. Without this flag, a chassis that "
    "still has a certificate installed is decommissioned automatically"
)


@app.command()
def repair(
    version: Annotated[str, typer.Argument(help="SD-WAN Manager version (e.g. 20.18.2.1)")],
    lab_name: Annotated[
        str, typer.Option(
            "--lab",
            envvar="LAB_NAME",
            help=(
                "CML lab name. Pass it on each command. Leave LAB_NAME out of a "
                "shared env file so two deploys can use different names"
            ),
        )
    ] = ...,  # type: ignore[assignment]
    manager_user: Annotated[
        str, typer.Option("--manager-user", envvar="MANAGER_USER", help="Manager username",
                          prompt="Manager username")
    ] = "admin",
    manager_pass: Annotated[
        str,
        typer.Option(
            "--manager-pass", envvar="MANAGER_PASSWORD", help="Manager password",
            hide_input=True, prompt="Manager password"
        ),
    ] = ...,  # type: ignore[assignment]
    serial_file: Annotated[
        Optional[Path],
        typer.Option("--serial-file", help="Custom .viptela file (org name extracted for file)"),
    ] = None,
    pki: Annotated[
        str, typer.Option("--pki", help="Certificate signing mode: enterprise or cisco")
    ] = "enterprise",
    proxy_ip: Annotated[
        Optional[str],
        typer.Option("--proxy-ip", envvar="PROXY_IP", help="HTTP proxy IP or hostname"),
    ] = None,
    proxy_port: Annotated[
        str, typer.Option("--proxy-port", envvar="PROXY_PORT", help="HTTP proxy port")
    ] = "80",
    no_proxy: Annotated[
        str,
        typer.Option(
            "--no-proxy", envvar="NO_PROXY",
            help="Additional no-proxy entries (10.*, 172.*, 192.168.* are always excluded)",
        ),
    ] = "",
    rebootstrap: Annotated[bool, typer.Option("--rebootstrap", help=_REBOOTSTRAP_HELP)] = False,
) -> None:
    """Put Manager state back on a lab whose nodes are already there."""
    if pki not in ("enterprise", "cisco"):
        log.error("--pki must be 'enterprise' or 'cisco', got: %s", pki)
        raise typer.Exit(1)
    cml_host, cml_user, cml_password = _cml_credentials()
    _repair.run(
        cml_host=cml_host,
        cml_user=cml_user,
        cml_password=cml_password,
        manager_ip="",
        manager_port=0,
        manager_user=manager_user,
        manager_password=manager_pass,
        version=version,
        lab_name=lab_name,
        serial_file=serial_file or DEFAULT_SERIAL_FILE,
        pki=pki,  # type: ignore[arg-type]
        proxy_ip=proxy_ip or "",
        proxy_port=proxy_port,
        no_proxy=no_proxy,
        rebootstrap=rebootstrap,
    )


@app.command(name="repair-edges")
def repair_edges(
    version: Annotated[str, typer.Argument(help="SD-WAN Manager version (e.g. 20.18.2.1)")],
    lab_name: Annotated[
        str, typer.Option(
            "--lab",
            envvar="LAB_NAME",
            help=(
                "CML lab name. Pass it on each command. Leave LAB_NAME out of a "
                "shared env file so two deploys can use different names"
            ),
        )
    ] = ...,  # type: ignore[assignment]
    manager_user: Annotated[
        str, typer.Option("--manager-user", envvar="MANAGER_USER", help="Manager username",
                          prompt="Manager username")
    ] = "admin",
    manager_pass: Annotated[
        str,
        typer.Option(
            "--manager-pass", envvar="MANAGER_PASSWORD", help="Manager password",
            hide_input=True, prompt="Manager password"
        ),
    ] = ...,  # type: ignore[assignment]
    rebootstrap: Annotated[bool, typer.Option("--rebootstrap", help=_REBOOTSTRAP_HELP)] = False,
) -> None:
    """Rebuild only the SD-WAN edges. The control plane has to be up already."""
    cml_host, cml_user, cml_password = _cml_credentials()
    _repair.run_edges(
        cml_host=cml_host,
        cml_user=cml_user,
        cml_password=cml_password,
        manager_user=manager_user,
        manager_password=manager_pass,
        version=version,
        lab_name=lab_name,
        rebootstrap=rebootstrap,
    )


@images_app.command(name="list")
def images_list() -> None:
    """List SD-WAN software versions installed in CML."""
    _images.list_versions(*_cml_credentials())


@images_app.command(name="upload")
def images_upload(
    images_dir: Annotated[
        Optional[Path], typer.Option("--dir", "-d", help="Directory containing .qcow2 files")
    ] = None,
) -> None:
    """Upload SD-WAN software images to CML."""
    _images.upload(*_cml_credentials(), images_dir or Path.cwd())


@images_app.command(name="delete")
def images_delete(
    versions: Annotated[
        list[str], typer.Argument(help="Software versions to delete (e.g. 20.12.1)")
    ],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would be deleted without deleting")
    ] = False,
) -> None:
    """Delete SD-WAN image definitions and files from CML."""
    _images.delete(*_cml_credentials(), versions, dry_run=dry_run)
