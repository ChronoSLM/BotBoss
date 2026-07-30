import pytest
from pathlib import Path
from devboss.config import load_config, DevbossConfig
from devboss.tools.git import has_protected_changes
from devboss.tools.codex import parse_review_json, run_codex_review
from devboss.models import AgentResult, ReviewResult

def test_config_parsing(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("""
antigravity:
  command_template: "echo {prompt_file}"
codex:
  command_template: "echo {prompt}"
safety:
  max_cycles: 3
""")
    config = load_config(config_file)
    assert isinstance(config, DevbossConfig)
    assert config.safety.max_cycles == 3
    assert config.antigravity.command_template == "echo {prompt_file}"

def test_codex_defaults_use_stdin():
    config = DevbossConfig()

    assert config.codex.pass_prompt_via_stdin is True
    assert config.codex.command_template == "codex exec --ask-for-approval never --sandbox read-only -"
    assert "--prompt-file" not in config.codex.command_template

def test_codex_review_passes_prompt_via_stdin(tmp_path, monkeypatch):
    prompt_text = "Review this without putting the prompt on argv."
    prompt_file = tmp_path / "prompt with spaces.txt"
    prompt_file.write_text(prompt_text, encoding="utf-8")
    captured = {}

    def fake_run_command(command, cwd, timeout=300, forbidden=None, stdin_data=None):
        captured["command"] = command
        captured["stdin_data"] = stdin_data
        return AgentResult(
            stdout='{"verdict":"PASS","summary":"ok","risk_level":"LOW","changed_files_assessment":"ok","test_assessment":"ok","should_continue":false}',
            stderr="",
            exit_code=0,
            duration_sec=0.01,
        )

    monkeypatch.setattr("devboss.tools.codex.run_command", fake_run_command)

    result = run_codex_review(DevbossConfig().codex, prompt_file, tmp_path)

    assert result.verdict == "PASS"
    assert captured["command"] == "codex exec --ask-for-approval never --sandbox read-only -"
    assert captured["stdin_data"] == prompt_text
    assert prompt_text not in captured["command"]

def test_config_example_uses_codex_stdin():
    config = load_config(Path("config.example.yaml"))

    assert config.codex.pass_prompt_via_stdin is True
    assert config.codex.command_template == "codex exec --ask-for-approval never --sandbox read-only -"
    assert "--prompt-file" not in config.codex.command_template
    assert "{prompt}" not in config.codex.command_template

def test_config_example_keeps_telegram_token_empty():
    config = load_config(Path("config.example.yaml"))

    assert config.telegram.bot_token is None
    assert config.telegram.bot_token_env == "DEVBOSS_TELEGRAM_BOT_TOKEN"
    assert config.telegram.state_path == "~/.devboss/telegram_state.json"
    assert config.telegram.allow_first_chat_auth is False

def test_protected_paths_detection(monkeypatch):
    # Mock changed_files
    import devboss.tools.git as git_tools
    def mock_changed_files(cwd):
        return ["src/main.py", ".env", "node_modules/pkg/index.js", "tests/test.py"]
    monkeypatch.setattr(git_tools, "changed_files", mock_changed_files)
    
    protected = [".env", "node_modules", "secrets"]
    has_prot, files = has_protected_changes(Path("."), protected)
    
    assert has_prot is True
    assert ".env" in files
    assert "node_modules/pkg/index.js" in files
    assert "src/main.py" not in files

def test_protected_paths_normalize_case_and_separators(monkeypatch):
    import devboss.tools.git as git_tools

    def mock_changed_files(cwd):
        return ["Secrets\\Key.txt", ".ENV"]

    monkeypatch.setattr(git_tools, "changed_files", mock_changed_files)

    has_prot, files = has_protected_changes(Path("."), [".env", "secrets"])

    assert has_prot is True
    assert "Secrets\\Key.txt" in files
    assert ".ENV" in files

def test_review_json_parsing():
    json_text = """
    Some thoughts here...
    ```json
    {
      "verdict": "FIX_REQUIRED",
      "summary": "Need to fix variable names",
      "good": ["Logic is fine"],
      "bad": ["Naming convention"],
      "must_fix": ["Rename foo to bar"],
      "nice_to_have": [],
      "risk_level": "LOW",
      "changed_files_assessment": "Ok",
      "test_assessment": "None",
      "should_continue": true
    }
    ```
    """
    res = parse_review_json(json_text)
    assert isinstance(res, ReviewResult)
    assert res.verdict == "FIX_REQUIRED"
    assert res.should_continue is True
    assert len(res.must_fix) == 1


def test_review_json_parsing_ignores_non_schema_braces_before_valid_json():
    json_text = """
    Reviewer note: this dict-like example is not the response: {"note": "ignore me"}.

    {
      "verdict": "PASS",
      "summary": "Looks safe",
      "good": ["Small diff"],
      "bad": [],
      "must_fix": [],
      "nice_to_have": [],
      "risk_level": "LOW",
      "changed_files_assessment": "Only expected files changed",
      "test_assessment": "Checks passed",
      "should_continue": false
    }
    """

    res = parse_review_json(json_text)

    assert isinstance(res, ReviewResult)
    assert res.verdict == "PASS"
    assert res.summary == "Looks safe"
