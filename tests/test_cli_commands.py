import subprocess
import sys
from pathlib import Path

from typer.testing import CliRunner

from devboss.cli import app


runner = CliRunner()


def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)
    (repo / "main.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)
    return repo


def _write_config(path: Path, workspace: Path, check_command: str = None) -> None:
    checks = ""
    if check_command:
        checks = f"""
checks:
  commands:
    - '{check_command}'
"""
    path.write_text(
        f"""
workspace:
  root_dir: "{workspace.as_posix()}"
telegram:
  bot_token: "local-token"
  allowed_chat_ids: [12345]
artifacts:
  root_dir: "{(workspace / 'artifacts').as_posix()}"
memory:
  root_dir: "{(workspace / 'memory').as_posix()}"
{checks}
""",
        encoding="utf-8",
    )


def test_cli_doctor_reports_pass(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "Doctor:" in result.stdout
    assert "workspace" in result.stdout


def test_cli_status_reports_dirty_repo(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)
    monkeypatch.chdir(tmp_path)
    (repo / "notes.txt").write_text("dirty\n", encoding="utf-8")

    result = runner.invoke(app, ["status", "--repo", str(repo)])

    assert result.exit_code == 0
    assert "Repo:" in result.stdout
    assert "Branch:" in result.stdout
    assert "modifiche presenti" in result.stdout
    assert "notes.txt" in result.stdout


def test_cli_check_reports_failure(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    command = f"{sys.executable} -c \"import sys; sys.exit(1)\""
    _write_config(tmp_path / "config.yaml", tmp_path, check_command=command)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["check", "--repo", str(repo)])

    assert result.exit_code == 0
    assert "Risultato: FIX_REQUIRED" in result.stdout
    assert command in result.stdout

from unittest.mock import patch

@patch("devboss.server.run_server")
def test_cli_server_command(mock_run_server):
    result = runner.invoke(app, ["server", "--host", "0.0.0.0", "--port", "8080"])
    assert result.exit_code == 0
    mock_run_server.assert_called_once_with("0.0.0.0", 8080)

def test_cli_start_no_task(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["start"])
    # Typer should fail because task is required
    assert result.exit_code != 0

def test_cli_telegram_help():
    result = runner.invoke(app, ["telegram", "--help"])
    assert result.exit_code == 0
    assert "Telegram" in result.stdout

def test_cli_status_no_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0
    # Will say not a git repo or something
    assert "Repo:" in result.stdout

def test_cli_memory_init(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)
    result = runner.invoke(app, ["memory", "init"])
    assert result.exit_code == 0
    assert "Memory initialized at" in result.stdout

def test_cli_memory_add_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)
    runner.invoke(app, ["memory", "init"])
    
    result = runner.invoke(app, ["memory", "add", "Test project note", "--project"])
    assert result.exit_code == 0
    assert "Memory note added to" in result.stdout

def test_cli_memory_add_decisions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)
    runner.invoke(app, ["memory", "init"])
    
    result = runner.invoke(app, ["memory", "add", "Test decision", "--decisions"])
    assert result.exit_code == 0
    assert "Memory note added to" in result.stdout

def test_cli_memory_add_conflict(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)
    result = runner.invoke(app, ["memory", "add", "Test", "--project", "--decisions"])
    assert result.exit_code != 0
    assert "Use either --project or --decisions" in result.stdout or "Use either --project or --decisions" in str(result.exception) or result.exit_code == 2

def test_cli_memory_show(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_config(tmp_path / "config.yaml", tmp_path)
    runner.invoke(app, ["memory", "init"])
    runner.invoke(app, ["memory", "add", "Test note text"])
    
    result = runner.invoke(app, ["memory", "show"])
    assert result.exit_code == 0
    assert "Test note text" in result.stdout
