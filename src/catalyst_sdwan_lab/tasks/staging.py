"""Boot order for a staged lab.

With staging on, the tool saves a priority on every node and sends one lab
start. CML starts a higher priority first and starts the next servers when
that node has booted. A per-node start does not continue that queue.
"""

import logging

import typer
from virl2_client.models.lab import Lab
from virl2_client.models.node import Node

log = logging.getLogger(__name__)

STAGING_MIN_CML = (2, 10)

PRIORITY_NETWORK = 400
PRIORITY_MANAGER = 300
PRIORITY_OTHER_MANAGER = 250
PRIORITY_VALIDATOR = 200
PRIORITY_CONTROLLER = 100
PRIORITY_EDGE = 50

def priority_for(label: str, node_definition: str) -> int:
    """Return the saved boot priority for one node."""
    if node_definition == "cat-sdwan-edge" or label.startswith(("Edge", "SD-Edge")):
        return PRIORITY_EDGE
    if node_definition == "cat-sdwan-manager" or label.startswith("Manager"):
        return PRIORITY_MANAGER if label == "Manager01" else PRIORITY_OTHER_MANAGER
    if node_definition == "cat-sdwan-validator" or label.startswith("Validator"):
        return PRIORITY_VALIDATOR
    if node_definition == "cat-sdwan-controller" or label.startswith("Controller"):
        return PRIORITY_CONTROLLER
    return PRIORITY_NETWORK


def format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def require_staging_cml(cml: object) -> None:
    """Staging uses CML node priorities, which need CML 2.10 or later."""
    version = cml.check_controller_version()  # type: ignore[attr-defined]
    if (version.major, version.minor) < STAGING_MIN_CML:
        log.error("Staging requires CML 2.10 or later (found %s).", version)
        raise typer.Exit(1)


def prepare_staged_lab(lab: Lab) -> None:
    """Save priorities so one lab start includes every server."""
    lab.set_node_staging(enabled=True, start_remaining=True, abort_on_failure=True)
    for node in lab.nodes():
        node.priority = priority_for(node.label, node.node_definition)


def apply_node_priority(node: Node) -> None:
    node.priority = priority_for(node.label, node.node_definition)
