import os
import json
import pytest
import threading
from unittest.mock import patch, MagicMock
from pathlib import Path
import urllib.request
import urllib.error
from typer.testing import CliRunner
from devboss.config import DevbossConfig, TelegramConfig
from devboss.cli import app
from devboss.models import CheckResult, FinalReport, ReviewResult
from devboss.tools.telegram_bot import DevbossTelegramBot, GREETING_RESPONSE, STARTUP_MESSAGE, STOP_MESSAGE

runner = CliRunner()

@pytest.fixture
def base_config(tmp_path):
    config = DevbossConfig()
    config.telegram = TelegramConfig(
        enabled=True,
        bot_token_env="TEST_BOT_TOKEN_ENV",
        allowed_chat_ids=[12345],
        polling_timeout_seconds=1,
        max_task_chars=100
    )
    config.telegram.state_path = str(tmp_path / "telegram_state.json")
    return config

def test_missing_token(base_config, capsys):
    with patch.dict(os.environ, clear=True):
        bot = DevbossTelegramBot(base_config)
        bot.start_polling()
        out, _ = capsys.readouterr()
        assert "Telegram bot token not found" in out
        assert "telegram.bot_token" in out

def test_local_bot_token_is_used_without_env(base_config):
    base_config.telegram.bot_token = "local-test-token"

    with patch.dict(os.environ, clear=True):
        bot = DevbossTelegramBot(base_config)

    assert bot.token == "local-test-token"

def test_env_token_is_fallback(base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "env-test-token"}, clear=True):
        bot = DevbossTelegramBot(base_config)

    assert bot.token == "env-test-token"

def test_local_bot_token_wins_over_env(base_config):
    base_config.telegram.bot_token = "local-test-token"

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "env-test-token"}, clear=True):
        bot = DevbossTelegramBot(base_config)

    assert bot.token == "local-test-token"

def test_telegram_state_loads_existing_project_and_report(base_config, tmp_path):
    project = tmp_path / "alpha"
    project.mkdir()
    report = tmp_path / "report.md"
    report.write_text("# report\n", encoding="utf-8")
    state_path = tmp_path / "telegram_state.json"
    state_path.write_text(json.dumps({
        "active_project": str(project),
        "latest_report_path": str(report),
        "latest_report_summary": "PASS",
    }), encoding="utf-8")
    base_config.telegram.state_path = str(state_path)

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)

    assert bot.active_project == project
    assert bot.latest_report_path == report
    assert bot.latest_report_summary == "PASS"


def test_telegram_state_ignores_missing_project(base_config, tmp_path):
    state_path = tmp_path / "telegram_state.json"
    state_path.write_text(json.dumps({
        "active_project": str(tmp_path / "missing"),
        "latest_report_path": str(tmp_path / "report.md"),
        "latest_report_summary": "BLOCKED",
    }), encoding="utf-8")
    base_config.telegram.state_path = str(state_path)

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)

    assert bot.active_project is None
    assert bot.latest_report_summary == "BLOCKED"

def test_unauthorized_chat(base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        assert bot._is_authorized(9999) is False
        assert bot._is_authorized(12345) is True

def test_dev_mode_chat(base_config, capsys):
    base_config.telegram.allowed_chat_ids = []
    base_config.telegram.allow_first_chat_auth = True
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        # First chat is authorized
        assert bot._is_authorized(111) is True
        out, _ = capsys.readouterr()
        assert "Dev mode: add this chat_id to config.allowed_chat_ids" in out
        
        # Second chat is denied
        assert bot._is_authorized(222) is False

def test_empty_allowed_chats_rejects_first_chat_without_dev_opt_in(base_config, capsys):
    base_config.telegram.allowed_chat_ids = []

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)

    assert bot._is_authorized(111) is False
    out, _ = capsys.readouterr()
    assert "Telegram allowed_chat_ids is empty" in out

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_cmd_run_and_cancel(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._cmd_run(12345, "do something")
        assert 12345 in bot.pending_runs
        assert bot.pending_runs[12345].task == "do something"
        
        bot._cmd_cancel(12345)
        assert 12345 not in bot.pending_runs

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_max_task_chars(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        long_task = "a" * 150
        bot._cmd_run(12345, long_task)
        assert 12345 not in bot.pending_runs
        mock_call_api.assert_called_with("sendMessage", {
            "chat_id": 12345,
            "text": "Task troppo lungo. Limite: 100 caratteri.",
        })

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
@patch("devboss.tools.telegram_bot.run_task")
def test_approve_run(mock_run_task, mock_call_api, base_config):
    mock_run_task.return_value = MagicMock(verdict="PASS", run_id="run-1")
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._cmd_run(12345, "test")
        bot.pending_runs[12345].repo = Path("/fake/repo")
        
        bot._cmd_approve(12345)
        bot.worker_thread.join(timeout=1)
        mock_run_task.assert_called_once()
        args, kwargs = mock_run_task.call_args
        assert args == ("test", Path("/fake/repo"))
        assert kwargs["config"] is base_config
        assert callable(kwargs["progress_callback"])
        assert "review_unavailable_callback" not in kwargs
        assert bot.is_running is False
        assert 12345 not in bot.pending_runs

def test_token_leak(base_config, capsys):
    token = "SUPER_SECRET_TOKEN_123"
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": token}):
        bot = DevbossTelegramBot(base_config)
        
        # Simulate network error
        with patch('urllib.request.urlopen', side_effect=urllib.error.URLError("Failed")):
            res = bot._call_api("getUpdates")
            assert res["ok"] is False
            
        out, err = capsys.readouterr()
        assert token not in out
        assert token not in err
        assert token not in str(res)

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_unknown_command(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": "/unknown"})
        mock_call_api.assert_called_with("sendMessage", {
            "chat_id": 12345,
            "text": "Comando non riconosciuto. Usa /help per vedere cosa posso fare.",
        })

@patch("devboss.tools.telegram_bot.time.sleep")
def test_get_updates_offset(mock_sleep, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        
        # We will mock _call_api to return updates on first call, and then raise KeyboardInterrupt on second call to exit the loop
        call_count = 0
        def fake_call_api(method, payload=None):
            nonlocal call_count
            if method == "getUpdates":
                if call_count == 0:
                    call_count += 1
                    return {"ok": True, "result": [{"update_id": 100, "message": {"chat": {"id": 12345}, "text": "/status"}}]}
                else:
                    raise KeyboardInterrupt()
            return {"ok": True, "result": {"message_id": 1}}
            
        with patch.object(bot, "_call_api", side_effect=fake_call_api):
            bot.start_polling()
            
        assert bot.offset == 101

@patch("devboss.tools.telegram_bot.time.sleep")
def test_startup_message_is_sent_to_allowed_chats(mock_sleep, base_config):
    calls = []

    def fake_call_api(method, payload=None):
        calls.append((method, payload))
        if method == "getUpdates":
            raise KeyboardInterrupt()
        return {"ok": True, "result": {"message_id": 1}}

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        with patch.object(bot, "_call_api", side_effect=fake_call_api):
            bot.start_polling()

    startup_payload = next(payload for method, payload in calls if method == "sendMessage")
    assert startup_payload["chat_id"] == 12345
    assert STARTUP_MESSAGE in startup_payload["text"]
    assert "Prima scegli un progetto attivo" in startup_payload["text"]
    assert "reply_markup" in startup_payload
    assert startup_payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "cmd:projects"
    assert "/projects" in STARTUP_MESSAGE
    assert "/run <task>" in STARTUP_MESSAGE
    assert "/stop" in STARTUP_MESSAGE

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_send_message_supports_reply_markup(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        markup = {"inline_keyboard": [[{"text": "Stato", "callback_data": "cmd:status"}]]}
        bot.send_message(12345, "Menu", reply_markup=markup)

    mock_call_api.assert_called_with("sendMessage", {
        "chat_id": 12345,
        "text": "Menu",
        "reply_markup": markup,
    })

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_callback_query_routes_to_status_and_answers_callback(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_callback_query({
            "id": "callback-1",
            "message": {"chat": {"id": 12345}},
            "data": "cmd:status",
        })

    assert mock_call_api.call_args_list[0].args == (
        "answerCallbackQuery",
        {"callback_query_id": "callback-1"},
    )
    method, payload = mock_call_api.call_args_list[-1].args
    assert method == "sendMessage"
    assert payload["chat_id"] == 12345
    assert "Nessun progetto attivo" in payload["text"]
    assert "reply_markup" in payload

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_project_callback_selects_pending_repo(mock_call_api, base_config):
    projects = [
        {"name": "alpha", "path": Path("/workspace/alpha"), "is_git": True},
        {"name": "beta", "path": Path("/workspace/beta"), "is_git": True},
    ]

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        base_config.workspace.root_dir = "/workspace"
        bot = DevbossTelegramBot(base_config)
        bot.pending_runs[12345] = MagicMock(task="fix login", repo=None)
        with patch("devboss.tools.telegram_bot.list_projects", return_value=projects):
            bot._handle_callback_query({
                "id": "callback-1",
                "message": {"chat": {"id": 12345}},
                "data": "project:2",
            })

    assert bot.pending_runs[12345].repo == Path("/workspace/beta")
    sent_text = mock_call_api.call_args_list[-1].args[1]["text"]
    assert "fix login" in sent_text
    assert "/approve" in sent_text
    assert "reply_markup" in mock_call_api.call_args_list[-1].args[1]

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_project_callback_sets_active_project_without_pending_task(mock_call_api, base_config):
    projects = [
        {"name": "alpha", "path": Path("/workspace/alpha"), "is_git": True},
        {"name": "beta", "path": Path("/workspace/beta"), "is_git": True},
    ]

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        base_config.workspace.root_dir = "/workspace"
        bot = DevbossTelegramBot(base_config)
        with patch("devboss.tools.telegram_bot.list_projects", return_value=projects):
            with patch("devboss.tools.telegram_bot.git.is_git_repo", return_value=True):
                with patch("devboss.tools.telegram_bot.git.current_branch", return_value="main"):
                    with patch("devboss.tools.telegram_bot.git.status_porcelain", return_value=""):
                        bot._handle_callback_query({
                            "id": "callback-1",
                            "message": {"chat": {"id": 12345}},
                            "data": "project:set:2",
                        })

    assert bot.active_project == Path("/workspace/beta")
    sent_text = mock_call_api.call_args_list[-1].args[1]["text"]
    assert "Progetto attivo: beta" in sent_text
    assert "Branch: main" in sent_text
    assert "Repo: pulita" in sent_text
    state = json.loads(Path(base_config.telegram.state_path).read_text(encoding="utf-8"))
    assert state["active_project"] == str(Path("/workspace/beta"))

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_run_with_active_project_goes_directly_to_approval(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        bot._cmd_run(12345, "sistema login")

    assert bot.pending_runs[12345].repo == Path("/workspace/alpha")
    sent_payload = mock_call_api.call_args.args[1]
    assert "sistema login" in sent_payload["text"]
    assert "alpha" in sent_payload["text"]
    assert "reply_markup" in sent_payload

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_run_without_active_project_asks_project_selection(mock_call_api, base_config):
    projects = [{"name": "alpha", "path": Path("/workspace/alpha"), "is_git": True}]

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        base_config.workspace.root_dir = "/workspace"
        bot = DevbossTelegramBot(base_config)
        with patch("devboss.tools.telegram_bot.list_projects", return_value=projects):
            bot._cmd_run(12345, "sistema login")

    assert bot.pending_runs[12345].repo is None
    sent_texts = [call.args[1]["text"] for call in mock_call_api.call_args_list]
    assert any("Progetti:" in text for text in sent_texts)
    assert any("Scegli il progetto" in text for text in sent_texts)

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_status_with_active_project_shows_git_state(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        with patch("devboss.tools.telegram_bot.git.is_git_repo", return_value=True):
            with patch("devboss.tools.telegram_bot.git.current_branch", return_value="feature/devboss"):
                with patch("devboss.tools.telegram_bot.git.status_porcelain", return_value=" M app.py\n?? notes.txt\n"):
                    with patch("devboss.tools.telegram_bot.git.changed_files", return_value=["app.py", "notes.txt"]):
                        bot._cmd_status(12345)

    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Progetto attivo: alpha" in sent_text
    assert "Branch: feature/devboss" in sent_text
    assert "Repo: modifiche presenti" in sent_text
    assert "app.py" in sent_text
    assert "notes.txt" in sent_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_status_with_active_project_is_operational_home(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        bot.latest_report_summary = "PASS"
        with patch("devboss.tools.telegram_bot.git.is_git_repo", return_value=True):
            with patch("devboss.tools.telegram_bot.git.current_branch", return_value="main"):
                with patch("devboss.tools.telegram_bot.git.status_porcelain", return_value=""):
                    bot._cmd_status(12345)

    payload = mock_call_api.call_args.args[1]
    sent_text = payload["text"]
    assert "Devboss e online." in sent_text
    assert "Progetto attivo: alpha" in sent_text
    assert "Stato repo: pulita" in sent_text
    assert "Ultimo run: PASS" in sent_text
    assert "Prossimo passo: puoi avviare un nuovo sviluppo o fare un check." in sent_text
    callbacks = [
        button["callback_data"]
        for row in payload["reply_markup"]["inline_keyboard"]
        for button in row
    ]
    assert "cmd:check" in callbacks

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_check_without_active_project_asks_to_choose_project(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": "/check"})

    payload = mock_call_api.call_args.args[1]
    assert "Scegli prima un progetto" in payload["text"]
    assert "reply_markup" in payload

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_check_with_active_project_runs_configured_checks(mock_call_api, base_config):
    base_config.checks.commands = ["python -m pytest"]
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        with patch("devboss.tools.telegram_bot.git.is_git_repo", return_value=True):
            with patch("devboss.tools.telegram_bot.git.current_branch", return_value="main"):
                with patch("devboss.tools.telegram_bot.git.status_porcelain", return_value=""):
                    with patch("devboss.tools.telegram_bot.git.changed_files", return_value=[]):
                        with patch("devboss.tools.project_ops.checks.run_configured_checks", return_value=[
                            CheckResult(command="python -m pytest", stdout="ok", stderr="", exit_code=0)
                        ]) as run_checks:
                            bot._handle_message({"chat": {"id": 12345}, "text": "/check"})

    run_checks.assert_called_once_with(
        base_config.checks,
        Path("/workspace/alpha"),
        forbidden=base_config.safety.forbidden_commands,
    )
    payload = mock_call_api.call_args.args[1]
    sent_text = payload["text"]
    assert "Check progetto: alpha" in sent_text
    assert "Branch: main" in sent_text
    assert "Repo: pulita" in sent_text
    assert "Risultato: PASS" in sent_text
    assert "python -m pytest" in sent_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_check_callback_routes_to_project_check(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        with patch.object(bot, "_cmd_check") as cmd_check:
            bot._handle_callback_query({
                "id": "callback-1",
                "message": {"chat": {"id": 12345}},
                "data": "cmd:check",
            })

    cmd_check.assert_called_once_with(12345)

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_diff_without_active_project_asks_to_choose_project(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": "/diff"})

    payload = mock_call_api.call_args.args[1]
    assert "Scegli prima un progetto" in payload["text"]
    assert "reply_markup" in payload

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_diff_with_clean_active_project_says_no_changes(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        with patch("devboss.tools.telegram_bot.git.is_git_repo", return_value=True):
            with patch("devboss.tools.telegram_bot.git.changed_files", return_value=[]):
                with patch("devboss.tools.telegram_bot.git.diff", return_value=""):
                    bot._handle_message({"chat": {"id": 12345}, "text": "/diff"})

    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Diff progetto: alpha" in sent_text
    assert "Nessuna modifica" in sent_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_diff_with_active_project_sends_redacted_mini_diff(mock_call_api, base_config):
    diff_text = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1 +1,2 @@\n"
        "+print('hello')\n"
        "+api_key=secret123\n"
    )

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        with patch("devboss.tools.telegram_bot.git.is_git_repo", return_value=True):
            with patch("devboss.tools.telegram_bot.git.changed_files", return_value=["app.py"]):
                with patch("devboss.tools.telegram_bot.git.diff", return_value=diff_text):
                    bot._handle_message({"chat": {"id": 12345}, "text": "/diff"})

    payload = mock_call_api.call_args.args[1]
    sent_text = payload["text"]
    assert "Diff progetto: alpha" in sent_text
    assert "File modificati:" in sent_text
    assert "- app.py" in sent_text
    assert "Mini diff:" in sent_text
    assert "print('hello')" in sent_text
    assert "secret123" not in sent_text
    assert "[REDACTED SENSITIVE LINE]" in sent_text
    assert "reply_markup" in payload

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_doctor_command_sends_compact_report(mock_call_api, base_config, tmp_path):
    base_config.workspace.root_dir = str(tmp_path)
    base_config.telegram.bot_token = "local-token"

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        with patch("devboss.tools.doctor.shutil.which", return_value="tool"):
            bot._handle_message({"chat": {"id": 12345}, "text": "/doctor"})

    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Doctor:" in sent_text
    assert "workspace" in sent_text
    assert "reply_markup" in mock_call_api.call_args.args[1]

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_change_project_is_rejected_while_run_is_active(mock_call_api, base_config):
    projects = [{"name": "beta", "path": Path("/workspace/beta"), "is_git": True}]

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        base_config.workspace.root_dir = "/workspace"
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        bot.is_running = True
        with patch("devboss.tools.telegram_bot.list_projects", return_value=projects):
            bot._handle_callback_query({
                "id": "callback-1",
                "message": {"chat": {"id": 12345}},
                "data": "project:set:1",
            })

    assert bot.active_project == Path("/workspace/alpha")
    sent_text = mock_call_api.call_args_list[-1].args[1]["text"]
    assert "Non posso cambiare progetto" in sent_text

@patch("devboss.tools.telegram_bot.time.sleep")
def test_start_polling_keeps_pc_awake_and_releases(mock_sleep, base_config):
    def fake_call_api(method, payload=None):
        if method == "getUpdates":
            raise KeyboardInterrupt()
        return {"ok": True, "result": {"message_id": 1}}

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        with patch.object(bot, "_call_api", side_effect=fake_call_api):
            with patch("devboss.tools.telegram_bot.keep_system_awake") as keep_awake:
                with patch("devboss.tools.telegram_bot.allow_system_sleep") as allow_sleep:
                    bot.start_polling()

    keep_awake.assert_called_once_with()
    allow_sleep.assert_called_once_with()

@pytest.mark.parametrize("command", ["/stop", "/shutdown", "/exit"])
@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_stop_commands_stop_polling(mock_call_api, base_config, command):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": command})

    assert bot.should_stop is True
    sent_text = mock_call_api.call_args.args[1]["text"]
    assert sent_text == STOP_MESSAGE

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_stop_is_rejected_while_run_is_active(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.is_running = True
        bot._cmd_stop(12345)

    assert bot.should_stop is False
    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Non spengo" in sent_text
    assert "/status" in sent_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
@patch("devboss.tools.telegram_bot.run_task")
def test_approve_run_starts_background_worker_and_status_remains_available(mock_run_task, mock_call_api, base_config):
    started = threading.Event()
    release = threading.Event()

    def fake_run_task(task, repo, config=None, progress_callback=None, terminal_callback=None, cancel_event=None):
        if progress_callback:
            progress_callback("Esecuzione fake")
        started.set()
        release.wait(timeout=2)
        return MagicMock(verdict="PASS", run_id="run-1")

    mock_run_task.side_effect = fake_run_task

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.pending_runs[12345] = MagicMock(task="test", repo=Path("/fake/repo"))
        bot._cmd_approve(12345)

        assert started.wait(timeout=1)
        assert bot.is_running is True
        bot._cmd_status(12345)
        status_text = mock_call_api.call_args.args[1]["text"]
        assert "Stato: sto lavorando." in status_text
        assert "Esecuzione fake" in status_text

        release.set()
        bot.worker_thread.join(timeout=2)

    assert bot.is_running is False
    assert 12345 not in bot.pending_runs
    mock_run_task.assert_called_once()
    _, kwargs = mock_run_task.call_args
    assert kwargs["config"] is base_config
    assert callable(kwargs["progress_callback"])
    assert "review_unavailable_callback" not in kwargs

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_progress_notifications_are_redacted_and_throttled(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_run = MagicMock(chat_id=12345, phase="Avvio run")
        with patch("devboss.tools.telegram_bot.time.time", side_effect=[100, 101, 116]):
            bot._notify_progress(12345, "Branch creato: devboss/test")
            bot._notify_progress(12345, "Branch creato: devboss/test")
            bot._notify_progress(12345, "Antigravity ciclo 1 api_key=secret123")

    sent_texts = [call.args[1]["text"] for call in mock_call_api.call_args_list]
    assert sent_texts == [
        "\U0001f504 *Devboss is working...*\n[■■□□□□]\n\nCurrent phase:\n`Branch creato: devboss/test`",
        "\U0001f504 *Devboss is working...*\n[■■■□□□]\n\nCurrent phase:\n`[REDACTED SENSITIVE LINE]`",
    ]
    assert "secret123" not in "\n".join(sent_texts)

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
@patch("devboss.tools.telegram_bot.run_task")
def test_worker_exception_is_redacted(mock_run_task, mock_call_api, base_config):
    mock_run_task.side_effect = RuntimeError("api_key=secret123 exploded")

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.pending_runs[12345] = MagicMock(task="test", repo=Path("/fake/repo"))
        bot._cmd_approve(12345)
        bot.worker_thread.join(timeout=1)

    sent_texts = [call.args[1]["text"] for call in mock_call_api.call_args_list]
    error_text = next(text for text in sent_texts if "Run fallito" in text)
    assert "Run fallito" in error_text
    assert "secret123" not in error_text
    assert "/status" in error_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_pending_task_is_not_overwritten(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        bot._cmd_run(12345, "primo task")
        bot._cmd_run(12345, "secondo task")

    assert bot.pending_runs[12345].task == "primo task"
    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Hai gia un task in attesa" in sent_text
    assert "reply_markup" in mock_call_api.call_args.args[1]

def test_run_completion_message_is_readable_and_redacted(base_config):
    test_token = "sk-" + "1234567890"
    review = ReviewResult(
        verdict="FIX_REQUIRED",
        summary=f"Token {test_token} should not leak",
        reviewer="antigravity_fallback",
        must_fix=["Fix login flow", "Do not expose password=supersecret"],
        risk_level="MEDIUM",
        changed_files_assessment="main.py changed",
        test_assessment="Tests failed",
        should_continue=True,
    )
    report = FinalReport(
        run_id="run-1",
        task="sistema login",
        verdict="FIX_REQUIRED",
        summary="Needs work because api_key=secret123 is invalid",
        changed_files=["app/login.py", "tests/test_login.py", "docs/notes.md", "extra.py"],
        checks_summary="pytest failed",
        codex_review=review,
    )

    bot = DevbossTelegramBot(base_config)
    message = bot._run_completion_message(report, Path("/tmp/report.md"))

    assert "Run completato." in message
    assert "Verdict: FIX_REQUIRED" in message
    assert "Summary:" in message
    assert "Reviewer: antigravity_fallback" in message
    assert "File modificati:" in message
    assert "- app/login.py" in message
    assert "- tests/test_login.py" in message
    assert "- ... altri 1" in message
    assert "Must fix:" in message
    assert "Fix login flow" in message
    assert "Report: \\tmp\\report.md" in message or "Report: /tmp/report.md" in message
    assert test_token not in message
    assert "secret123" not in message
    assert "supersecret" not in message

@patch("devboss.tools.telegram_bot.DevbossTelegramBot.send_document")
@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_report_command_sends_readable_report_excerpt(mock_call_api, mock_send_doc, base_config, tmp_path):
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
        "- app/login.py\n"
        "- tests/test_login.py\n\n"
        "## Review\n"
        "**Reviewer**: codex\n"
        "**Summary**: ok\n",
        encoding="utf-8",
    )

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.latest_report_path = report_path
        bot.latest_report_summary = "PASS"
        bot._cmd_report(12345)

    mock_send_doc.assert_called_once()
    args, kwargs = mock_send_doc.call_args
    assert args[1] == report_path
    
    sent_text = kwargs["caption"]
    assert "Ultimo report:" in sent_text
    assert str(report_path) in sent_text
    assert "Task:" in sent_text
    assert "sistema login" in sent_text
    assert "Verdict:" in sent_text
    assert "PASS" in sent_text
    assert "Summary:" in sent_text
    assert "Login sistemato" in sent_text
    assert "Changed Files:" in sent_text
    assert "app/login.py" in sent_text
    assert "Reviewer" in sent_text
    assert "secret123" not in sent_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_report_command_handles_missing_report_file(mock_call_api, base_config, tmp_path):
    report_path = tmp_path / "missing-report.md"

    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.latest_report_path = report_path
        bot.latest_report_summary = "BLOCKED"
        bot._cmd_report(12345)

    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Nessun report disponibile" in sent_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_plain_greeting_gets_friendly_response(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": "ciao"})

    mock_call_api.assert_called_with("sendMessage", {"chat_id": 12345, "text": GREETING_RESPONSE})

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_plain_status_question_maps_to_status(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": "come va?"})

    method, payload = mock_call_api.call_args.args
    assert method == "sendMessage"
    assert payload["chat_id"] == 12345
    assert "Nessun progetto attivo" in payload["text"]
    assert "reply_markup" in payload

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_plain_task_like_text_gets_safe_hint(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": "sistema il login"})

    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Posso trasformarlo in un task." in sent_text
    assert "/run sistema il login" in sent_text
    assert "/projects" in sent_text

@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_plain_task_with_active_project_prepares_pending_run(mock_call_api, base_config):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot.active_project = Path("/workspace/alpha")
        bot._handle_message({"chat": {"id": 12345}, "text": "sistema il login"})

    assert 12345 in bot.pending_runs
    assert bot.pending_runs[12345].task == "sistema il login"
    assert bot.pending_runs[12345].repo == Path("/workspace/alpha")
    payload = mock_call_api.call_args.args[1]
    sent_text = payload["text"]
    assert "Task:" in sent_text
    assert "sistema il login" in sent_text
    assert "Progetto:" in sent_text
    assert "alpha" in sent_text
    assert "/approve oppure /cancel" in sent_text
    assert "reply_markup" in payload

@pytest.mark.parametrize("text", ["Cosa puoi fare?", "non capisco, come ti uso?", "aiuto"])
@patch("devboss.tools.telegram_bot.DevbossTelegramBot._call_api")
def test_plain_help_questions_show_help(mock_call_api, base_config, text):
    with patch.dict(os.environ, {"TEST_BOT_TOKEN_ENV": "fake-token"}):
        bot = DevbossTelegramBot(base_config)
        bot._handle_message({"chat": {"id": 12345}, "text": text})

    sent_text = mock_call_api.call_args.args[1]["text"]
    assert "Flusso consigliato" in sent_text
    assert "/run <task>" in sent_text
    assert "/projects" in sent_text
    assert "/stop" in sent_text

def test_legacy_telegram_module_delegates_to_main_bot(base_config, monkeypatch):
    from devboss.tools import telegram

    calls = []

    class FakeBot:
        def __init__(self, config):
            calls.append(("init", config))

        def start_polling(self):
            calls.append(("start_polling", None))

        def send_message(self, chat_id, text):
            calls.append(("send_message", chat_id, text))

    monkeypatch.setattr(telegram, "DevbossTelegramBot", FakeBot)

    telegram.start_bot(base_config)
    telegram.send_message(FakeBot(base_config), 12345, "ciao")

    assert calls == [
        ("init", base_config),
        ("start_polling", None),
        ("init", base_config),
        ("send_message", 12345, "ciao"),
    ]

@patch("devboss.cli.DevbossTelegramBot")
def test_cli_telegram_starts_polling(mock_bot_cls):
    result = runner.invoke(app, ["telegram"])

    assert result.exit_code == 0
    mock_bot_cls.assert_called_once()
    mock_bot_cls.return_value.start_polling.assert_called_once()
