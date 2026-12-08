import os
from pathlib import Path

import pytest

from catalyst_sdwan_lab.lab_env import LabEnvError, load_lab_env, startup_env_file


def test_loads_quoted_export_lines(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("CML_PASSWORD", raising=False)
    env_file = tmp_path / "lab.env"
    env_file.write_text("export CML_PASSWORD='secret'\n# comment\n\n", encoding="utf-8")
    load_lab_env(env_file)
    assert os.environ["CML_PASSWORD"] == "secret"


def test_real_environment_wins(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CML_PASSWORD", "from-shell")
    env_file = tmp_path / "lab.env"
    env_file.write_text("CML_PASSWORD=from-file\n", encoding="utf-8")
    load_lab_env(env_file)
    assert os.environ["CML_PASSWORD"] == "from-shell"


def test_missing_file_is_ignored(tmp_path: Path) -> None:
    load_lab_env(tmp_path / "lab.env")


def test_pointed_file_must_exist(tmp_path: Path) -> None:
    with pytest.raises(LabEnvError, match="Env file not found"):
        load_lab_env(tmp_path / ".env", required=True)


def test_env_file_flag_selects_the_path() -> None:
    path = startup_env_file(["--env-file", r"C:\secure\sdwan.env", "add"])
    assert path == Path(r"C:\secure\sdwan.env")


def test_env_file_variable_selects_the_path(monkeypatch) -> None:
    monkeypatch.setenv("CSDWAN_ENV_FILE", r"C:\secure\lab.env")
    path = startup_env_file(["add"])
    assert path == Path(r"C:\secure\lab.env")


def test_no_pointer_loads_nothing(monkeypatch) -> None:
    monkeypatch.delenv("CSDWAN_ENV_FILE", raising=False)
    assert startup_env_file(["add"]) is None
