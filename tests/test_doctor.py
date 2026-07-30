from pathlib import Path

from devboss.config import DevbossConfig
from devboss.tools.doctor import format_doctor_report, run_doctor


def _healthy_config(tmp_path: Path) -> DevbossConfig:
    config = DevbossConfig()
    config.workspace.root_dir = str(tmp_path)
    config.artifacts.root_dir = str(tmp_path / "artifacts")
    config.memory.root_dir = str(tmp_path / "memory")
    config.telegram.bot_token = "local-token"
    config.telegram.allowed_chat_ids = [12345]
    return config


def test_doctor_passes_with_local_ready_config(tmp_path, monkeypatch):
    config = _healthy_config(tmp_path)
    monkeypatch.setattr("devboss.tools.doctor.shutil.which", lambda name: f"/bin/{name}")

    report = run_doctor(config)

    assert report.verdict == "PASS"
    assert all(item.status == "PASS" for item in report.items)
    text = format_doctor_report(report)
    assert "Doctor: PASS" in text
    assert "workspace" in text


def test_doctor_warns_for_missing_telegram_authorization(tmp_path, monkeypatch):
    config = _healthy_config(tmp_path)
    config.telegram.bot_token = None
    config.telegram.bot_token_env = "MISSING_TEST_TOKEN"
    config.telegram.allowed_chat_ids = []
    monkeypatch.delenv("MISSING_TEST_TOKEN", raising=False)
    monkeypatch.setattr("devboss.tools.doctor.shutil.which", lambda name: f"/bin/{name}")

    report = run_doctor(config)

    assert report.verdict == "WARN"
    assert any(item.name == "telegram_token" and item.status == "WARN" for item in report.items)
    assert any(item.name == "telegram_allowed_chats" and item.status == "WARN" for item in report.items)


def test_doctor_blocks_enabled_telegram_without_authorized_chat(tmp_path, monkeypatch):
    config = _healthy_config(tmp_path)
    config.telegram.enabled = True
    config.telegram.allowed_chat_ids = []
    config.telegram.allow_first_chat_auth = False
    monkeypatch.setattr("devboss.tools.doctor.shutil.which", lambda name: f"/bin/{name}")

    report = run_doctor(config)

    assert report.verdict == "BLOCKED"
    assert any(item.name == "telegram_allowed_chats" and item.status == "BLOCKED" for item in report.items)


def test_doctor_blocks_for_missing_workspace(tmp_path, monkeypatch):
    config = _healthy_config(tmp_path)
    config.workspace.root_dir = str(tmp_path / "missing-workspace")
    monkeypatch.setattr("devboss.tools.doctor.shutil.which", lambda name: f"/bin/{name}")

    report = run_doctor(config)

    assert report.verdict == "BLOCKED"
    assert any(item.name == "workspace" and item.status == "BLOCKED" for item in report.items)
