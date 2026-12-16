from unittest.mock import MagicMock, patch

import pytest
from typer import Exit

from catalyst_sdwan_lab.manager_client import ManagerAPIError, ManagerClient
from catalyst_sdwan_lab.tasks.repair import (
    EdgeRepairError,
    _ensure_bootstrap_ready,
    _install_edge_bootstrap,
    _repair_edges,
    check_control_plane,
)

_UUID_A = "C8K-AAAA"
_UUID_B = "C8K-BBBB"


class _Node:
    def __init__(self, state: str, label: str = "Edge03", configuration: str = "") -> None:
        self.state = state
        self.label = label
        self.node_definition = "cat-sdwan-edge"
        self.events: list[tuple[object, ...]] = []
        self._configuration = configuration

    @property
    def configuration(self) -> str:
        return self._configuration

    @configuration.setter
    def configuration(self, value: str) -> None:
        self.events.append(("configuration", value))
        self._configuration = value

    def stop(self, wait: bool = False) -> None:
        self.events.append(("stop", wait))

    def wipe(self, wait: bool = False) -> None:
        self.events.append(("wipe", wait))

    def start(self) -> None:
        self.events.append(("start",))

    def wait_until_converged(self) -> None:
        self.events.append(("converged",))


def _cert_client(*states: str | None) -> MagicMock:
    """Manager whose WAN Edge list reports these states, one per lookup."""
    client = MagicMock()
    client.find_vedge_certificate.side_effect = [
        None if state is None else {"uuid": _UUID_A, "vedgeCertificateState": state}
        for state in states
    ]
    return client


class TestInstallEdgeBootstrap:
    def test_running_edge_is_stopped_wiped_written_and_started(self) -> None:
        node = _Node("BOOTED")
        _install_edge_bootstrap(node, "bootstrap")
        assert node.events == [
            ("stop", True),
            ("wipe", True),
            ("configuration", "bootstrap"),
            ("start",),
            ("converged",),
        ]

    def test_stopped_edge_is_wiped_before_the_write(self) -> None:
        node = _Node("STOPPED")
        _install_edge_bootstrap(node, "bootstrap")
        assert node.events == [
            ("wipe", True),
            ("configuration", "bootstrap"),
            ("start",),
            ("converged",),
        ]

    def test_wiped_edge_is_written_and_started(self) -> None:
        node = _Node("DEFINED_ON_CORE")
        _install_edge_bootstrap(node, "bootstrap")
        assert node.events == [
            ("configuration", "bootstrap"),
            ("start",),
            ("converged",),
        ]


class TestEnsureBootstrapReady:
    @pytest.mark.parametrize("state", ["tokengenerated", "bootstrapconfiggenerated"])
    def test_ready_chassis_is_not_decommissioned(self, state: str) -> None:
        client = _cert_client(state)
        _ensure_bootstrap_ready(client, _UUID_A, "Edge03", sleep=lambda _: None)
        client.decommission_vedge.assert_not_called()

    def test_certified_chassis_is_decommissioned(self) -> None:
        client = _cert_client("certinstalled", "certinstalled", "tokengenerated")
        _ensure_bootstrap_ready(client, _UUID_A, "Edge03", sleep=lambda _: None)
        client.decommission_vedge.assert_called_once_with(_UUID_A)

    def test_rebootstrap_decommissions_a_ready_chassis(self) -> None:
        client = _cert_client("tokengenerated", "tokengenerated")
        _ensure_bootstrap_ready(client, _UUID_A, "Edge03", force=True, sleep=lambda _: None)
        client.decommission_vedge.assert_called_once_with(_UUID_A)

    def test_chassis_still_certified_after_decommission_fails(self) -> None:
        client = MagicMock()
        client.find_vedge_certificate.return_value = {
            "uuid": _UUID_A, "vedgeCertificateState": "certinstalled",
        }
        with pytest.raises(EdgeRepairError, match="did not issue"):
            _ensure_bootstrap_ready(client, _UUID_A, "Edge03", sleep=lambda _: None)

    def test_chassis_missing_from_the_wan_edge_list_fails(self) -> None:
        client = _cert_client(None)
        with pytest.raises(EdgeRepairError, match="not on the WAN Edge list"):
            _ensure_bootstrap_ready(client, _UUID_A, "Edge03", sleep=lambda _: None)
        client.decommission_vedge.assert_not_called()


class TestRepairEdges:
    def _lab(self, *nodes: _Node) -> MagicMock:
        lab = MagicMock()
        lab.nodes.return_value = list(nodes)
        return lab

    def test_certified_chassis_is_decommissioned_before_the_bootstrap(self) -> None:
        node = _Node("DEFINED_ON_CORE", "Edge03", f"- uuid : {_UUID_A}\n")
        client = MagicMock()
        client.find_vedge_certificate.side_effect = [
            {"uuid": _UUID_A, "vedgeCertificateState": "certinstalled"},
            {"uuid": _UUID_A, "vedgeCertificateState": "tokengenerated"},
        ]
        client.get_config_groups.return_value = [{"name": "edge_basic", "id": "g1"}]
        client.get_config_group_variable_names.return_value = {"system_ip"}
        client.get_bootstrap_config.return_value = "new-bootstrap"
        with patch("catalyst_sdwan_lab.tasks.repair.wait_for_edges_onboarded"):
            failed = _repair_edges(client, self._lab(node), "v4", lambda _: None)
        assert failed == []
        names = [c[0] for c in client.method_calls]
        assert names.index("decommission_vedge") < names.index("associate_config_group")
        assert names.index("associate_config_group") < names.index("get_bootstrap_config")
        assert ("configuration", "new-bootstrap") in node.events

    def test_one_failed_edge_does_not_stop_the_next(self) -> None:
        bad = _Node("DEFINED_ON_CORE", "Edge03", f"- uuid : {_UUID_A}\n")
        good = _Node("DEFINED_ON_CORE", "Edge04", f"- uuid : {_UUID_B}\n")
        client = MagicMock()

        def find(uuid: str) -> dict[str, str]:
            return {"uuid": uuid, "vedgeCertificateState": "tokengenerated"}

        client.find_vedge_certificate.side_effect = find
        client.get_config_groups.return_value = [{"name": "edge_basic", "id": "g1"}]
        client.get_config_group_variable_names.return_value = {"system_ip"}

        def bootstrap(uuid: str, wanif: str | None = None) -> str:
            if uuid == _UUID_A:
                raise ManagerAPIError("HTTP 400: Bootstrap not allowed")
            return "good-bootstrap"

        client.get_bootstrap_config.side_effect = bootstrap
        with patch("catalyst_sdwan_lab.tasks.repair.wait_for_edges_onboarded") as wait:
            failed = _repair_edges(client, self._lab(bad, good), "v4", lambda _: None)
        assert failed == ["Edge03"]
        assert bad.events == []
        assert ("configuration", "good-bootstrap") in good.events
        assert wait.call_args.args[1] == [_UUID_B]


class TestCheckControlPlane:
    def _node(self, definition: str, label: str, state: str = "BOOTED") -> MagicMock:
        node = MagicMock()
        node.node_definition = definition
        node.label = label
        node.state = state
        return node

    def _lab(self, *nodes: MagicMock) -> MagicMock:
        lab = MagicMock()
        lab.nodes.return_value = list(nodes)
        return lab

    def _client(self, controllers: list[dict[str, str]]) -> MagicMock:
        client = MagicMock()
        client.get_controllers.return_value = controllers
        client.get_config_groups.return_value = [{"name": "edge_basic"}]
        return client

    _CERTIFIED = [
        {"deviceType": "vbond", "certInstallStatus": "Installed"},
        {"deviceType": "vsmart", "certInstallStatus": "Installed"},
    ]

    def test_ready_control_plane_passes(self) -> None:
        lab = self._lab(
            self._node("cat-sdwan-validator", "Validator01"),
            self._node("cat-sdwan-controller", "Controller01"),
            self._node("cat-sdwan-edge", "Edge03"),
        )
        check_control_plane(self._client(self._CERTIFIED), lab)

    def test_missing_controller_exits_before_any_edge(self) -> None:
        edge = self._node("cat-sdwan-edge", "Edge03")
        lab = self._lab(self._node("cat-sdwan-validator", "Validator01"), edge)
        client = self._client([self._CERTIFIED[0]])
        with pytest.raises(Exit):
            check_control_plane(client, lab)
        edge.stop.assert_not_called()
        edge.wipe.assert_not_called()

    def test_stopped_validator_exits(self) -> None:
        lab = self._lab(
            self._node("cat-sdwan-validator", "Validator01", "STOPPED"),
            self._node("cat-sdwan-controller", "Controller01"),
        )
        with pytest.raises(Exit):
            check_control_plane(self._client(self._CERTIFIED), lab)

    def test_missing_edge_basic_exits(self) -> None:
        lab = self._lab(
            self._node("cat-sdwan-validator", "Validator01"),
            self._node("cat-sdwan-controller", "Controller01"),
            self._node("cat-sdwan-edge", "Edge03"),
        )
        client = self._client(self._CERTIFIED)
        client.get_config_groups.return_value = []
        with pytest.raises(Exit):
            check_control_plane(client, lab)


class TestDecommissionVedge:
    def test_puts_the_decommission_endpoint(self) -> None:
        client = ManagerClient("manager.example", 443, "admin", "secret")
        client._put = MagicMock()  # type: ignore[method-assign]
        client.decommission_vedge(_UUID_A)
        client._put.assert_called_once_with(
            f"/dataservice/system/device/decommission/{_UUID_A}", {},
        )
