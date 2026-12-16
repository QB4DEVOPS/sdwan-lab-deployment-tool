import re

import pytest

from catalyst_sdwan_lab import cml_console
from catalyst_sdwan_lab.cml_console import ConsoleError, _login, _read_until


class _Channel:
    """Console that answers each send with the next scripted screen."""

    def __init__(self, replies: dict[bytes, str], first: str = "") -> None:
        self._replies = replies
        self._pending = first
        self.sent: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.sent.append(data)
        self._pending += self._replies.get(data, "")

    def recv_ready(self) -> bool:
        return bool(self._pending)

    def recv(self, _size: int) -> bytes:
        data, self._pending = self._pending, ""
        return data.encode()


_SYSLOG = (
    "*Dec 13 22:30:24.088: %DMI-5-AUTH_PASSED: R0/0: dmiauthd: User 'vmanage-admin' "
    "authenticated successfully from 100.0.0.1:50812  for netconf over ssh. External groups:\r\n"
)


@pytest.fixture(autouse=True)
def _short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cml_console, "_TIMEOUT", 1)


class TestLogin:
    def test_logs_in_and_enables(self) -> None:
        channel = _Channel({
            b"\r": "\r\nUsername: ",
            b"admin\r": "admin\r\nPassword: ",
            b"secret\r": "\r\nEdge03>",
            b"enable\r": "enable\r\nEdge03#",
        })
        _login(channel, "admin", "secret")  # type: ignore[arg-type]
        assert channel.sent == [b"\r", b"admin\r", b"secret\r", b"enable\r"]

    def test_prompt_followed_by_syslog_counts(self) -> None:
        channel = _Channel({b"\r": f"\r\nEdge03#\r\n{_SYSLOG}"})
        _login(channel, "admin", "secret")  # type: ignore[arg-type]
        assert channel.sent == [b"\r"]

    def test_config_mode_is_left(self) -> None:
        channel = _Channel({b"\r": "\r\nEdge03(config)#", b"end\r": "end\r\nEdge03#"})
        _login(channel, "admin", "secret")  # type: ignore[arg-type]
        assert channel.sent == [b"\r", b"end\r"]

    def test_refused_login_raises(self) -> None:
        channel = _Channel({
            b"\r": "\r\nUsername: ",
            b"admin\r": "admin\r\nPassword: ",
            b"secret\r": "\r\n% Login invalid\r\n\r\nUsername: ",
        })
        with pytest.raises(ConsoleError, match="refused"):
            _login(channel, "admin", "secret")  # type: ignore[arg-type]


class TestCommandOutput:
    def test_exec_prompt_followed_by_syslog_ends_the_command(self) -> None:
        screen = (
            "clear sdwan omp all\r\n"
            "*Dec 13 22:30:20.001: %OMPD-6-NUMBER_OF_VSMARTS: R0/0: ompd: "
            "Number of vSmarts connected : 1\r\n"
            f"Edge03#\r\n{_SYSLOG}"
        )
        output = _read_until(_Channel({}, screen), cml_console._EXEC_PROMPT_RE, 1)  # type: ignore[arg-type]
        assert "Number of vSmarts connected" in output

    def test_command_echo_is_not_the_prompt(self) -> None:
        channel = _Channel({}, "Edge03#clear sdwan omp all\r\n")
        with pytest.raises(ConsoleError, match="Timed out"):
            _read_until(channel, cml_console._EXEC_PROMPT_RE, 0.5)  # type: ignore[arg-type]


def test_exec_prompt_pattern_is_multiline() -> None:
    assert cml_console._EXEC_PROMPT_RE.flags & re.MULTILINE
