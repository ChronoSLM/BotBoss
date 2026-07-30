import json
from pathlib import Path

from devboss.tools.telegram_state import TelegramState, load_telegram_state, save_telegram_state


def test_load_telegram_state_keeps_existing_project_and_report(tmp_path):
    project = tmp_path / "alpha"
    project.mkdir()
    report = tmp_path / "report.md"
    report.write_text("# report\n", encoding="utf-8")
    state_path = tmp_path / "state.json"
    state_path.write_text(
        f"""{{
  "active_project": "{project.as_posix()}",
  "latest_report_path": "{report.as_posix()}",
  "latest_report_summary": "PASS"
}}""",
        encoding="utf-8",
    )

    state = load_telegram_state(state_path)

    assert state == TelegramState(
        active_project=project,
        latest_report_path=report,
        latest_report_summary="PASS",
    )


def test_load_telegram_state_ignores_missing_project_but_keeps_summary(tmp_path):
    state_path = tmp_path / "state.json"
    state_path.write_text(
        f"""{{
  "active_project": "{(tmp_path / 'missing').as_posix()}",
  "latest_report_path": "{(tmp_path / 'report.md').as_posix()}",
  "latest_report_summary": "BLOCKED"
}}""",
        encoding="utf-8",
    )

    state = load_telegram_state(state_path)

    assert state.active_project is None
    assert state.latest_report_path == tmp_path / "report.md"
    assert state.latest_report_summary == "BLOCKED"


def test_load_telegram_state_handles_missing_or_invalid_file(tmp_path):
    assert load_telegram_state(tmp_path / "missing.json") == TelegramState()

    invalid = tmp_path / "invalid.json"
    invalid.write_text("{bad json", encoding="utf-8")

    assert load_telegram_state(invalid) == TelegramState()


def test_save_telegram_state_creates_parent_and_writes_json(tmp_path):
    project = tmp_path / "alpha"
    project.mkdir()
    report = tmp_path / "report.md"
    state_path = tmp_path / "nested" / "state.json"

    save_telegram_state(
        state_path,
        TelegramState(
            active_project=project,
            latest_report_path=report,
            latest_report_summary="PASS",
        ),
    )

    content = json.loads(state_path.read_text(encoding="utf-8"))
    assert content["active_project"] == str(project)
    assert content["latest_report_path"] == str(report)
    assert content["latest_report_summary"] == "PASS"
