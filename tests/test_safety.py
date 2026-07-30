import os
import json
import subprocess
import sys
from pathlib import Path
import pytest

from devboss.orchestrator import run_task
from devboss.tools.shell import run_command, ForbiddenCommandError

# Fixture setup similar to test_e2e
@pytest.fixture
def fake_repo(tmp_path):
    repo_dir = tmp_path / "my repo with spaces"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True)
    (repo_dir / "main.py").write_text("print('hello')\n")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True)
    
    orig_cwd = os.getcwd()
    os.chdir(repo_dir)
    yield repo_dir
    os.chdir(orig_cwd)

@pytest.fixture
def fake_scripts(tmp_path):
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    
    ag_script = scripts_dir / "fake_ag.py"
    ag_script.write_text("""import sys, json
from pathlib import Path

behavior_file = Path("behavior.json")
behavior = json.loads(behavior_file.read_text()) if behavior_file.exists() else {}
ag_beh = behavior.get("antigravity", [])
current = ag_beh.pop(0) if ag_beh else {"action": "none", "exit_code": 0}
if behavior_file.exists():
    behavior["antigravity"] = ag_beh
    behavior_file.write_text(json.dumps(behavior))

if current["action"] == "modify":
    p = Path(current["file"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(current["content"])

sys.exit(current.get("exit_code", 0))
""")

    codex_script = scripts_dir / "fake_codex.py"
    codex_script.write_text("""import sys, json
from pathlib import Path

behavior_file = Path("behavior.json")
behavior = json.loads(behavior_file.read_text()) if behavior_file.exists() else {}
codex_beh = behavior.get("codex", [])
current = codex_beh.pop(0) if codex_beh else {"verdict": "PASS"}
if behavior_file.exists():
    behavior["codex"] = codex_beh
    behavior_file.write_text(json.dumps(behavior))

output = {
    "verdict": current.get("verdict", "PASS"),
    "summary": "Mock review",
    "good": [],
    "bad": [],
    "must_fix": [],
    "nice_to_have": [],
    "risk_level": "LOW",
    "changed_files_assessment": "Ok",
    "test_assessment": "Ok",
    "should_continue": False
}
print(json.dumps(output))
sys.exit(0)
""")
    return ag_script, codex_script

@pytest.fixture
def devboss_config(fake_repo, fake_scripts):
    ag_script, codex_script = fake_scripts
    py_exec = sys.executable.replace("\\", "/")
    
    config_yaml = f"""
antigravity:
  command_template: '"{py_exec}" "{ag_script.as_posix()}" "{{prompt_file}}"'
codex:
  command_template: '"{py_exec}" "{codex_script.as_posix()}"'
  pass_prompt_via_stdin: true
safety:
  max_cycles: 2
  max_changed_files: 5
  protected_paths:
    - ".env"
    - "secrets"
  forbidden_commands:
    - "rm -rf"
checks:
  commands:
    - '"{py_exec}" -c "print(1)"'
  continue_on_failure: false
memory:
  root_dir: ".devboss/memory"
artifacts:
  root_dir: ".devboss/artifacts"
"""
    config_path = fake_repo / "config.yaml"
    config_path.write_text(config_yaml)
    return config_path

def write_behavior(repo, ag_actions, codex_actions):
    (repo / "behavior.json").write_text(json.dumps({
        "antigravity": ag_actions,
        "codex": codex_actions
    }))
    subprocess.run(["git", "add", "behavior.json"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "update behavior"], cwd=repo, check=False)

@pytest.fixture
def clean_config(devboss_config, fake_repo):
    subprocess.run(["git", "add", "config.yaml"], cwd=fake_repo, check=True)
    subprocess.run(["git", "commit", "-m", "add config"], cwd=fake_repo, check=False)
    return devboss_config

def replace_config_command(config_path, old, new, repo):
    content = config_path.read_text(encoding="utf-8")
    config_path.write_text(content.replace(old, new), encoding="utf-8")
    subprocess.run(["git", "add", "config.yaml"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "update config"], cwd=repo, check=False)

# 1. Command injection/forbidden command su Antigravity e checks
def test_forbidden_commands():
    with pytest.raises(ForbiddenCommandError):
        run_command("rm   -rf /", cwd=Path("."), forbidden=["rm -rf"])
    with pytest.raises(ForbiddenCommandError):
        run_command("RM -rf /", cwd=Path("."), forbidden=["rm -rf"])

def test_missing_command_returns_failed_result():
    res = run_command("definitely_missing_devboss_command", cwd=Path("."))

    assert res.exit_code == -1
    assert "definitely_missing_devboss_command" in res.stderr

def test_forbidden_antigravity_command_blocks(fake_repo, clean_config):
    py_exec = sys.executable.replace("\\", "/")
    forbidden_command = f'"{py_exec}" -c "print(1)" rm -rf'
    content = clean_config.read_text(encoding="utf-8")
    start = content.index("antigravity:")
    end = content.index("codex:")
    old_block = content[start:end]
    new_block = f"antigravity:\n  command_template: '{forbidden_command}'\n"
    clean_config.write_text(content.replace(old_block, new_block), encoding="utf-8")
    subprocess.run(["git", "add", "config.yaml"], cwd=fake_repo, check=True)
    subprocess.run(["git", "commit", "-m", "forbidden antigravity"], cwd=fake_repo, check=False)

    report = run_task("forbidden ag", fake_repo, max_cycles=1)

    assert report.verdict == "BLOCKED"
    assert "Forbidden command" in report.summary

def test_forbidden_check_command_blocks(fake_repo, clean_config):
    py_exec = sys.executable.replace("\\", "/")
    old = f'"{py_exec}" -c "print(1)"'
    new = f'"{py_exec}" -c "print(1)" rm -rf'
    replace_config_command(clean_config, old, new, fake_repo)
    write_behavior(fake_repo, [{"action": "modify", "file": "main.py", "content": "print('changed')"}], [{"verdict": "PASS"}])

    report = run_task("forbidden check", fake_repo, max_cycles=1)

    assert report.verdict == "BLOCKED"
    assert "Forbidden command" in report.summary

# 2. Protected `.env` modificato e nested `secrets/key.txt`
def test_protected_files(fake_repo, clean_config):
    # Test .env
    write_behavior(fake_repo, [{"action": "modify", "file": ".env", "content": "SECRET=1"}], [])
    report = run_task("add env", fake_repo, max_cycles=1)
    assert report.verdict == "BLOCKED"
    assert "Protected files modified" in report.summary
    assert ".env" in report.summary
    
    # Check that diff was NOT written to artifacts/
    from devboss.tools.memory import repo_slug
    runs_dir = fake_repo / ".devboss" / "artifacts" / repo_slug(fake_repo)
    runs = list(runs_dir.glob("*"))
    assert len(runs) > 0
    diffs = list(runs[0].glob("*.diff"))
    assert len(diffs) == 0
    summaries = list((fake_repo / ".devboss" / "memory" / "runs").glob("*.md"))
    assert len(summaries) == 1
    summary_text = summaries[0].read_text(encoding="utf-8")
    assert "SECRET=1" not in summary_text
    assert ".env" in summary_text

def test_nested_protected_files(fake_repo, clean_config):
    # Test nested secrets/key.txt
    write_behavior(fake_repo, [{"action": "modify", "file": "secrets/key.txt", "content": "SECRET=1"}], [])
    report = run_task("add nested secret", fake_repo, max_cycles=1)
    assert report.verdict == "BLOCKED"
    assert "Protected files modified" in report.summary
    assert "secrets" in report.summary

# 3. Check fallito: no PASS
def test_failed_check(fake_repo, clean_config):
    # Modify config to make check fail
    conf = clean_config.read_text()
    py_exec = sys.executable.replace("\\", "/")
    conf = conf.replace(f'"{py_exec}" -c "print(1)"', f'"{py_exec}" -c "import sys; sys.exit(1)"')
    clean_config.write_text(conf)
    subprocess.run(["git", "commit", "-am", "break check"], cwd=fake_repo, check=False)
    
    write_behavior(fake_repo, [{"action": "modify", "file": "main.py", "content": "print('1')"}], [{"verdict": "PASS"}])
    report = run_task("fail check", fake_repo, max_cycles=1)
    assert report.verdict == "BLOCKED" or report.verdict == "FIX_REQUIRED"
    assert "Exit Code: 1" in report.checks_summary

# 4. Branch creation fallback fallito
def test_branch_creation_failure(fake_repo, clean_config, monkeypatch):
    import devboss.tools.git as git_tool
    original_create = git_tool.create_branch
    
    def fake_create(*args, **kwargs):
        return False
        
    monkeypatch.setattr(git_tool, "create_branch", fake_create)
    
    report = run_task("test branch", fake_repo, max_cycles=1)
    assert report.verdict == "BLOCKED"
    assert report.summary == "Branch creation failed"

# 5. Path con spazi nel prompt_file o nella repo e stdin support per Codex
def test_paths_with_spaces_and_stdin(fake_repo, clean_config):
    # The repo directory already has spaces ("my repo with spaces").
    # `run_task` uses prompt_file which will also be in the runs directory.
    # The config sets pass_prompt_via_stdin = true for Codex.
    write_behavior(fake_repo, [{"action": "modify", "file": "main.py", "content": "print('spaced')"}], [{"verdict": "PASS"}])
    report = run_task("space task", fake_repo, max_cycles=1)
    assert report.verdict == "PASS"
    assert report.codex_review is not None
    assert report.codex_review.verdict == "PASS"

def test_memory_is_loaded_into_real_prompt(fake_repo, clean_config):
    memory_root = fake_repo / ".devboss" / "memory"
    (memory_root / "projects").mkdir(parents=True)
    (memory_root / "runs").mkdir(parents=True)
    (memory_root / "MEMORY.md").write_text("Global memory rule", encoding="utf-8")
    (memory_root / "decisions.md").write_text("Decision memory", encoding="utf-8")
    subprocess.run(["git", "add", ".devboss/memory/MEMORY.md", ".devboss/memory/decisions.md"], cwd=fake_repo, check=True)
    subprocess.run(["git", "commit", "-m", "add memory"], cwd=fake_repo, check=False)
    write_behavior(fake_repo, [{"action": "modify", "file": "main.py", "content": "print('memory')"}], [{"verdict": "PASS"}])

    report = run_task("memory prompt", fake_repo, max_cycles=1)

    assert report.verdict == "PASS"
    from devboss.tools.memory import repo_slug
    runs_dir = fake_repo / ".devboss" / "artifacts" / repo_slug(fake_repo)
    prompt_text = next(runs_dir.glob("*/prompt_cycle_0.md")).read_text(encoding="utf-8")
    assert "## Relevant Devboss Memory" in prompt_text
    assert "Global memory rule" in prompt_text
    assert "Decision memory" in prompt_text
