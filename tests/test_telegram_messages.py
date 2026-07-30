from pathlib import Path

from devboss.models import FinalReport, ReviewResult
from devboss.tools.telegram_messages import (
    STARTUP_MESSAGE,
    approval_markup,
    home_text,
    main_menu_markup,
    project_selection_markup,
    report_excerpt_message,
    run_completion_message,
)


def test_home_and_menu_text_match_project_state():
    assert STARTUP_MESSAGE in home_text(None)
    assert "Prima scegli un progetto attivo" in home_text(None)

    project = Path("/workspace/alpha")
    active_home = home_text(project)
    assert "Progetto attivo: alpha" in active_home
    assert "/run <task>" in active_home

    inactive_callbacks = [
        button["callback_data"]
        for row in main_menu_markup(False)["inline_keyboard"]
        for button in row
    ]
    assert inactive_callbacks == ["cmd:projects", "cmd:status", "cmd:doctor", "cmd:stop"]

    active_callbacks = [
        button["callback_data"]
        for row in main_menu_markup(True)["inline_keyboard"]
        for button in row
    ]
    assert "cmd:check" in active_callbacks
    assert "cmd:diff" in active_callbacks
    assert "cmd:change_project" in active_callbacks


def test_approval_and_project_selection_markup_are_stable():
    assert approval_markup()["inline_keyboard"][0][0]["callback_data"] == "cmd:approve"
    assert approval_markup()["inline_keyboard"][0][1]["callback_data"] == "cmd:cancel"

    projects = [
        {"name": "alpha", "path": Path("/workspace/alpha"), "is_git": True},
        {"name": "beta", "path": Path("/workspace/beta"), "is_git": True},
    ]

    markup = project_selection_markup(projects)

    assert markup["inline_keyboard"][0][0]["text"] == "1. alpha"
    assert markup["inline_keyboard"][1][0]["callback_data"] == "project:set:2"
    assert markup["inline_keyboard"][-1][0]["callback_data"] == "cmd:cancel"
    assert project_selection_markup(projects * 11) is None


def test_run_completion_message_is_redacted_and_compact():
    review = ReviewResult(
        verdict="FIX_REQUIRED",
        summary="review ok",
        reviewer="codex",
        must_fix=[
            "Fix login flow",
            "Remove password=supersecret",
            "Add test",
            "Update docs",
        ],
        risk_level="MEDIUM",
        changed_files_assessment="ok",
        test_assessment="failed",
        should_continue=True,
    )
    report = FinalReport(
        run_id="run-1",
        task="sistema login",
        verdict="FIX_REQUIRED",
        summary="Needs work because api_key=secret123 is invalid",
        changed_files=["app.py", "tests.py", "README.md", "extra.py"],
        checks_summary="pytest failed",
        codex_review=review,
    )

    message = run_completion_message(report, Path("/tmp/report.md"))

    assert "Verdict: FIX_REQUIRED" in message
    assert "Reviewer: codex" in message
    assert "Fix login flow" in message
    assert "- ... altri 1" in message
    assert "secret123" not in message
    assert "supersecret" not in message


def test_report_excerpt_message_extracts_sections_and_redacts(tmp_path):
    report_path = tmp_path / "report.md"
    report_path.write_text(
        "# Devboss Report\n\n"
        "## Task\n"
        "sistema login\n\n"
        "## Verdict\n"
        "PASS\n\n"
        "## Summary\n"
        "Login sistemato\n"
        "api_key=secret123\n\n"
        "## Changed Files\n"
        "- app.py\n\n"
        "## Review\n"
        "**Reviewer**: codex\n",
        encoding="utf-8",
    )

    message = report_excerpt_message(report_path, "PASS")

    assert "Ultimo report:" in message
    assert "Task:" in message
    assert "sistema login" in message
    assert "Changed Files:" in message
    assert "app.py" in message
    assert "secret123" not in message
