"""Run IOS XE exec commands on a node through the CML console server."""

import re
import time

import paramiko

_CONSOLE_PROMPT = "consoles>"
_ROUTER_PROMPT_RE = re.compile(r"[\w.-]+(\(config[^)]*\))?([#>])\s*$")
_LOGIN_FAILED_RE = re.compile(r"(?i)login invalid|authentication failed|access denied")
_TIMEOUT = 60


class ConsoleError(RuntimeError):
    pass


def _read_until(
    channel: paramiko.Channel, done: "re.Pattern[str] | str", timeout: float,
) -> str:
    buf = ""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if channel.recv_ready():
            buf += channel.recv(65535).decode("utf-8", errors="replace").replace("\r", "")
            if (done in buf) if isinstance(done, str) else done.search(buf):
                return buf
        else:
            time.sleep(0.2)
    raise ConsoleError(f"Timed out on the console. Last output: {buf[-200:]!r}")


_AT_PROMPT_RE = re.compile(
    r"(?m)^(Username:|Password:|[\w.-]+(\(config[^)]*\))?[#>])\s*$"
)
_EXEC_PROMPT_RE = re.compile(r"(?m)^[\w.-]+#\s*$")


def _login(channel: paramiko.Channel, username: str, password: str) -> None:
    """Get from whatever the console shows to privileged exec.

    Syslog lines can follow a prompt, so the last prompt on its own line counts.
    """
    channel.send(b"\r")
    for _ in range(8):
        buf = _read_until(channel, _AT_PROMPT_RE, _TIMEOUT)
        if _LOGIN_FAILED_RE.search(buf):
            raise ConsoleError("The console login was refused.")
        tail = list(_AT_PROMPT_RE.finditer(buf))[-1].group(1)
        if tail.endswith("Username:"):
            channel.send(f"{username}\r".encode())
        elif tail.endswith("Password:"):
            channel.send(f"{password}\r".encode())
        else:
            prompt = _ROUTER_PROMPT_RE.search(tail)
            if prompt is None:
                channel.send(b"\r")
            elif prompt.group(1):
                channel.send(b"end\r")
            elif prompt.group(2) == ">":
                channel.send(b"enable\r")
            else:
                return
    raise ConsoleError("Could not reach privileged exec on the console.")


def run_exec_command(
    cml_host: str,
    cml_user: str,
    cml_password: str,
    lab_title: str,
    node_label: str,
    command: str,
    *,
    username: str,
    password: str,
) -> str:
    """Log in on console line 0 of a node, run one exec command, and log out."""
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        cml_host, port=22, username=cml_user, password=cml_password,
        timeout=20, allow_agent=False, look_for_keys=False,
    )
    try:
        channel = client.invoke_shell(width=250)
        _read_until(channel, _CONSOLE_PROMPT, _TIMEOUT)
        channel.send(f"open /{lab_title}/{node_label}/0\r".encode())
        _read_until(channel, "Escape character", _TIMEOUT)
        _login(channel, username, password)
        channel.send(f"{command}\r".encode())
        time.sleep(1)
        output = _read_until(channel, _EXEC_PROMPT_RE, _TIMEOUT)
        channel.send(b"exit\r")
        time.sleep(1)
        return output
    finally:
        client.close()
