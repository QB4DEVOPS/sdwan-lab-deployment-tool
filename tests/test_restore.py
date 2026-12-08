import json
from pathlib import Path

import pytest
from typer import Exit

from catalyst_sdwan_lab.tasks.restore import (
    _apply_control_plane_pat,
    _controllers_have_device_template,
    _find_backup_root,
    _find_primary_manager_id,
    _load_backup,
)


class TestFindPrimaryManagerId:
    def _topology(self, nodes: list[dict], links: list[dict]) -> dict:
        return {"nodes": nodes, "links": links}

    def test_finds_manager_connected_to_external_via_eth0(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-manager"},
                {"id": "n5", "node_definition": "external_connector"},
            ],
            links=[{"n1": "n5", "n2": "n0", "i1": "i0", "i2": "i0"}],
        )
        assert _find_primary_manager_id(topology) == "n0"

    def test_link_reversed_still_found(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-manager"},
                {"id": "n5", "node_definition": "external_connector"},
            ],
            links=[{"n1": "n0", "n2": "n5", "i1": "i0", "i2": "i0"}],
        )
        assert _find_primary_manager_id(topology) == "n0"

    def test_secondary_manager_not_matched(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-manager"},
                {"id": "n1", "node_definition": "cat-sdwan-manager"},
                {"id": "n5", "node_definition": "external_connector"},
            ],
            links=[
                {"n1": "n5", "n2": "n0", "i1": "i0", "i2": "i0"},
                {"n1": "n1", "n2": "n3", "i1": "i2", "i2": "i0"},
            ],
        )
        assert _find_primary_manager_id(topology) == "n0"

    def test_non_eth0_link_not_matched(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-manager"},
                {"id": "n5", "node_definition": "external_connector"},
            ],
            links=[{"n1": "n5", "n2": "n0", "i1": "i0", "i2": "i1"}],
        )
        assert _find_primary_manager_id(topology) is None

    def test_no_external_connector_returns_none(self) -> None:
        topology = self._topology(
            nodes=[{"id": "n0", "node_definition": "cat-sdwan-manager"}],
            links=[],
        )
        assert _find_primary_manager_id(topology) is None

    def test_non_manager_connected_to_external_not_matched(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-controller"},
                {"id": "n5", "node_definition": "external_connector"},
            ],
            links=[{"n1": "n5", "n2": "n0", "i1": "i0", "i2": "i0"}],
        )
        assert _find_primary_manager_id(topology) is None

    def test_manager_behind_nat_switch_is_primary(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-manager", "label": "Manager01"},
                {"id": "n9", "node_definition": "unmanaged_switch", "label": "Mgmt"},
                {"id": "n5", "node_definition": "external_connector", "label": "External"},
            ],
            links=[
                {"n1": "n5", "n2": "n9", "i1": "i0", "i2": "i0"},
                {"n1": "n0", "n2": "n9", "i1": "i0", "i2": "i1"},
            ],
        )
        assert _find_primary_manager_id(topology) == "n0"

    def test_jump_on_nat_switch_gets_ssh_and_vnc_pats(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-manager", "label": "Manager01", "tags": []},
                {"id": "n1", "node_definition": "cat-sdwan-controller", "label": "Controller01", "tags": []},
                {"id": "n2", "node_definition": "cat-sdwan-validator", "label": "Validator01", "tags": []},
                {"id": "n10", "node_definition": "desktop", "label": "Jump", "tags": []},
                {"id": "n9", "node_definition": "unmanaged_switch", "label": "Mgmt"},
                {"id": "n5", "node_definition": "external_connector", "label": "External"},
            ],
            links=[
                {"n1": "n5", "n2": "n9", "i1": "i0", "i2": "i0"},
                {"n1": "n0", "n2": "n9", "i1": "i0", "i2": "i1"},
                {"n1": "n2", "n2": "n9", "i1": "i0", "i2": "i2"},
                {"n1": "n1", "n2": "n9", "i1": "i0", "i2": "i3"},
                {"n1": "n10", "n2": "n9", "i1": "i0", "i2": "i4"},
            ],
        )
        _apply_control_plane_pat(topology, 3900, "n0")
        by_label = {node["label"]: node for node in topology["nodes"]}
        assert by_label["Jump"]["tags"] == ["pat:3903:22", "pat:3904:5900"]
        assert by_label["Manager01"]["tags"] == ["pat:3900:443", "pat:3905:22"]
        assert by_label["Validator01"]["tags"] == ["pat:3901:22"]
        assert by_label["Controller01"]["tags"] == ["pat:3902:22"]

    def test_added_manager_on_nat_switch_gets_https_pat(self) -> None:
        topology = self._topology(
            nodes=[
                {"id": "n0", "node_definition": "cat-sdwan-manager", "label": "Manager01", "tags": []},
                {"id": "n11", "node_definition": "cat-sdwan-manager", "label": "Manager02", "tags": []},
                {"id": "n9", "node_definition": "unmanaged_switch", "label": "Mgmt"},
                {"id": "n5", "node_definition": "external_connector", "label": "External"},
            ],
            links=[
                {"n1": "n5", "n2": "n9", "i1": "i0", "i2": "i0"},
                {"n1": "n0", "n2": "n9", "i1": "i0", "i2": "i1"},
                {"n1": "n11", "n2": "n9", "i1": "i0", "i2": "i5"},
            ],
        )
        _apply_control_plane_pat(topology, 3900, "n0")
        by_label = {node["label"]: node for node in topology["nodes"]}
        assert by_label["Manager01"]["tags"] == ["pat:3900:443", "pat:3905:22"]
        assert by_label["Manager02"]["tags"] == ["pat:3906:443"]

    def _two_managers_on_nat_switch(self) -> dict:
        def manager(node_id: str, label: str) -> dict:
            return {
                "id": node_id,
                "node_definition": "cat-sdwan-manager",
                "label": label,
                "tags": [],
            }

        return self._topology(
            nodes=[
                manager("n0", "Manager01"),
                manager("n11", "Manager02"),
                {"id": "n9", "node_definition": "unmanaged_switch", "label": "Mgmt"},
                {"id": "n5", "node_definition": "external_connector", "label": "External"},
            ],
            links=[
                {"n1": "n5", "n2": "n9", "i1": "i0", "i2": "i0"},
                {"n1": "n0", "n2": "n9", "i1": "i0", "i2": "i1"},
                {"n1": "n11", "n2": "n9", "i1": "i0", "i2": "i5"},
            ],
        )

    def test_added_manager_past_the_patty_range_is_refused(self) -> None:
        topology = self._two_managers_on_nat_switch()
        with pytest.raises(Exit):
            _apply_control_plane_pat(topology, 7994, "n0")

    def test_added_manager_on_the_last_patty_port_is_accepted(self) -> None:
        topology = self._two_managers_on_nat_switch()
        _apply_control_plane_pat(topology, 7993, "n0")
        by_label = {node["label"]: node for node in topology["nodes"]}
        assert by_label["Manager02"]["tags"] == ["pat:7999:443"]


class TestFindBackupRoot:
    def test_topology_at_top_level(self, tmp_path: Path) -> None:
        (tmp_path / "topology.yaml").write_text("lab: {}")
        assert _find_backup_root(tmp_path) == tmp_path

    def test_topology_nested_in_single_wrapping_folder(self, tmp_path: Path) -> None:
        wrapped = tmp_path / "sdwan_lab_backup"
        wrapped.mkdir()
        (wrapped / "topology.yaml").write_text("lab: {}")
        assert _find_backup_root(tmp_path) == wrapped

    def test_falls_back_to_given_path_when_ambiguous(self, tmp_path: Path) -> None:
        (tmp_path / "one").mkdir()
        (tmp_path / "two").mkdir()
        (tmp_path / "two" / "topology.yaml").write_text("lab: {}")
        assert _find_backup_root(tmp_path) == tmp_path

    def test_falls_back_to_given_path_when_nothing_found(self, tmp_path: Path) -> None:
        assert _find_backup_root(tmp_path) == tmp_path


class TestLoadBackup:
    def test_directory_backup_resolves_to_absolute_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backup_dir = tmp_path / "sdwan_lab_backup"
        backup_dir.mkdir()
        (backup_dir / "topology.yaml").write_text("lab: {}")
        (backup_dir / "manager_configs").mkdir()

        monkeypatch.chdir(tmp_path)
        _, manager_configs_dir, tmpdir = _load_backup(Path("sdwan_lab_backup"))

        assert manager_configs_dir.is_absolute()
        assert tmpdir is None


class TestControllersHaveDeviceTemplate:
    def test_no_attached_dir_returns_false(self, tmp_path: Path) -> None:
        assert _controllers_have_device_template(tmp_path) is False

    def test_no_vsmart_entries_returns_false(self, tmp_path: Path) -> None:
        attached = tmp_path / "device_templates" / "attached"
        attached.mkdir(parents=True)
        (attached / "edge_basic.json").write_text(json.dumps([{"personality": "vedge"}]))

        assert _controllers_have_device_template(tmp_path) is False

    def test_vsmart_entry_returns_true(self, tmp_path: Path) -> None:
        attached = tmp_path / "device_templates" / "attached"
        attached.mkdir(parents=True)
        (attached / "controller_basic.json").write_text(json.dumps([{"personality": "vsmart"}]))

        assert _controllers_have_device_template(tmp_path) is True
