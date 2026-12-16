from unittest.mock import MagicMock

import pytest
from jinja2 import Environment, FileSystemLoader
from typer import Exit

from catalyst_sdwan_lab.tasks.utils import (
    CML_DEPLOY_TEMPLATES_DIR,
    PatPortError,
    _normalize_version,
    collect_control_components,
    licensed_nodes_in_topology,
    node_config_text,
    require_node_licenses,
    resolve_pat_port,
)


@pytest.mark.parametrize(
    "version, expected",
    [
        ("26.1.1", "26.01.01"),
        ("17.15.3a", "17.15.03a"),
        ("26.01.01", "26.01.01"),
        ("17.06.06a", "17.06.06a"),
        ("17.9.4a", "17.09.04a"),
        ("20.15.1", "20.15.01"),
    ],
)
def test_normalize_version(version: str, expected: str) -> None:
    assert _normalize_version(version) == expected


def test_node_config_text_string() -> None:
    assert node_config_text({"configuration": "uuid : abc-123"}) == "uuid : abc-123"


def test_node_config_text_list() -> None:
    node = {"configuration": [{"name": "Main", "content": "uuid : abc-123"}]}
    assert node_config_text(node) == "uuid : abc-123"


def test_node_config_text_empty_list() -> None:
    assert node_config_text({"configuration": []}) == ""


def test_node_config_text_missing() -> None:
    assert node_config_text({}) == ""


def _control_node(node_definition: str, configuration: str) -> MagicMock:
    node = MagicMock()
    node.node_definition = node_definition
    node.configuration = configuration
    return node


def _render_control_config(template_name: str, **variables: object) -> str:
    env = Environment(
        loader=FileSystemLoader(str(CML_DEPLOY_TEMPLATES_DIR)),
        trim_blocks=True,
    )
    return env.get_template(template_name).render(
        root_ca="CA",
        org_name="cml-sdwan-lab-tool",
        share_nat=False,
        validator_fqdn="validator.sdwan.local",
        **variables,
    )


class TestCollectControlComponents:
    @pytest.mark.parametrize(
        "ip_type, validator, controller",
        [
            ("v4", "172.16.0.201", "172.16.0.101"),
            ("dual", "172.16.0.201", "172.16.0.101"),
            ("v6", "fc00:172:16::201", "fc00:172:16::101"),
        ],
    )
    def test_interface_address_is_used_not_the_gateway(
        self, ip_type: str, validator: str, controller: str,
    ) -> None:
        lab = MagicMock()
        lab.nodes.return_value = [
            _control_node(
                "cat-sdwan-validator",
                _render_control_config(
                    "validator-cloud-init.j2", ip_type=ip_type, validator_num="01",
                ),
            ),
            _control_node(
                "cat-sdwan-controller",
                _render_control_config(
                    "controller-cloud-init.j2", ip_type=ip_type, controller_num="01",
                ),
            ),
        ]
        assert collect_control_components(lab) == [
            (validator, "vbond"),
            (controller, "vsmart"),
        ]

    def test_gateway_next_hop_alone_is_not_a_control_address(self) -> None:
        gateway = "<address>172.16.0.254</address><address>fc00:172:16::254</address>"
        lab = MagicMock()
        lab.nodes.return_value = [
            _control_node("cat-sdwan-validator", gateway),
            _control_node("cat-sdwan-controller", gateway),
        ]
        assert collect_control_components(lab) == []


class TestResolvePatPort:
    def test_pat_port_is_the_start(self) -> None:
        assert resolve_pat_port(2930, None) == 2930

    def test_manager_port_still_sets_the_start(self) -> None:
        assert resolve_pat_port(None, 2000) == 2000

    def test_matching_values_are_accepted(self) -> None:
        assert resolve_pat_port(2930, 2930) == 2930

    def test_neither_value_leaves_direct_mode(self) -> None:
        assert resolve_pat_port(None, None) is None

    def test_conflicting_ports_are_rejected(self) -> None:
        with pytest.raises(PatPortError):
            resolve_pat_port(2930, 2000)

    def test_start_must_leave_room_for_every_published_port(self) -> None:
        with pytest.raises(PatPortError):
            resolve_pat_port(7989, None)
        assert resolve_pat_port(7988, None) == 7988

    def test_start_below_patty_range_is_rejected(self) -> None:
        with pytest.raises(PatPortError):
            resolve_pat_port(1999, None)
        assert resolve_pat_port(2000, None) == 2000

    def test_ports_outside_patty_range_are_rejected(self) -> None:
        for port in (1, 100, 8443, 65530):
            with pytest.raises(PatPortError):
                resolve_pat_port(port, None)


_TOPOLOGY = """
nodes:
  - label: Manager01
    node_definition: cat-sdwan-manager
  - label: VPN0
    node_definition: unmanaged_switch
  - label: External
    node_definition: external_connector
  - label: Gateway
    node_definition: iol-xe
"""


def test_licensed_nodes_skip_exempt_definitions() -> None:
    assert licensed_nodes_in_topology(_TOPOLOGY) == 2


def _cml_with_quota(quota: int, started: int) -> MagicMock:
    cml = MagicMock()
    cml.get_diagnostics.return_value = {
        "licensing": {"quota": quota, "started": started}
    }
    return cml


def test_require_node_licenses_rejects_a_lab_over_the_quota() -> None:
    with pytest.raises(Exit):
        require_node_licenses(_cml_with_quota(21, 16), 6)


def test_require_node_licenses_allows_a_lab_that_fits() -> None:
    require_node_licenses(_cml_with_quota(21, 0), 6)
