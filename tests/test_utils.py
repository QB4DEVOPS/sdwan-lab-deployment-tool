import pytest

from catalyst_sdwan_lab.tasks.utils import (
    PatPortError,
    _normalize_version,
    node_config_text,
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
