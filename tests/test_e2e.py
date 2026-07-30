from devboss.config import load_config
import os
import json
import subprocess
import sys
from pathlib import Path
import pytest

from devboss.orchestrator import run_task
from devboss.config import load_config
from devboss.tools.git import run_git

@pytest.fixture
def fake_repo(tmp_path):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    
    # Initialize git repo
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True)
    
    # Initial commit
    (repo_dir / "main.py").write_text("print('hello')\n")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo_dir, check=True, capture_output=True)
    
    # Change working directory so Devboss writes runs inside the test dir
    # rather than polluting the real devboss folder.
    original_cwd = os.getcwd()
    os.chdir(repo_dir)
    yield repo_dir
    os.chdir(original_cwd)

@pytest.fixture
def fake_scripts(tmp_path):
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    
    ag_script = scripts_dir / "fake_ag.py"
    ag_script.write_text("""import sys, json, os
from pathlib import Path

behavior_file = Path(os.environ.get("DEVBOSS_FAKE_BEHAVIOR", "behavior.json"))
behavior = json.loads(behavior_file.read_text()) if behavior_file.exists() else {}
ag_beh = behavior.get("antigravity", [])
current = ag_beh.pop(0) if ag_beh else {"action": "none", "exit_code": 0}
if behavior_file.exists():
    behavior["antigravity"] = ag_beh
    behavior_file.write_text(json.dumps(behavior))

if current["action"] == "modify":
    Path(current["file"]).write_text(current["content"])

if current["action"] in {"review", "review_modify"}:
    if current["action"] == "review_modify":
        Path(current["file"]).write_text(current["content"])
    output = {
        "verdict": current.get("verdict", "PASS"),
        "summary": current.get("summary", "Mock Antigravity fallback review"),
        "good": current.get("good", []),
        "bad": current.get("bad", []),
        "must_fix": current.get("must_fix", ["Fix this"] if current.get("verdict") == "FIX_REQUIRED" else []),
        "nice_to_have": current.get("nice_to_have", []),
        "risk_level": current.get("risk_level", "LOW"),
        "changed_files_assessment": current.get("changed_files_assessment", "Ok"),
        "test_assessment": current.get("test_assessment", "Ok"),
        "should_continue": current.get("should_continue", current.get("verdict") == "FIX_REQUIRED")
    }
    print(json.dumps(output))

sys.exit(current.get("exit_code", 0))
""")

    codex_script = scripts_dir / "fake_codex.py"
    codex_script.write_text("""import sys, json, os
from pathlib import Path

behavior_file = Path(os.environ.get("DEVBOSS_FAKE_BEHAVIOR", "behavior.json"))
behavior = json.loads(behavior_file.read_text()) if behavior_file.exists() else {}
codex_beh = behavior.get("codex", [])
current = codex_beh.pop(0) if codex_beh else {"verdict": "PASS"}
if behavior_file.exists():
    behavior["codex"] = codex_beh
    behavior_file.write_text(json.dumps(behavior))

if current.get("invalid_json"):
    print("This is not JSON")
    sys.exit(0)

if current.get("exit_code", 0) != 0:
    print(current.get("stderr", "codex failed"), file=sys.stderr)
    sys.exit(current.get("exit_code", 1))

output = {
    "verdict": current.get("verdict", "PASS"),
    "summary": "Mock review",
    "good": [],
    "bad": [],
    "must_fix": ["Fix this"] if current.get("verdict") == "FIX_REQUIRED" else [],
    "nice_to_have": [],
    "risk_level": "LOW",
    "changed_files_assessment": "Ok",
    "test_assessment": "Ok",
    "should_continue": current.get("verdict") == "FIX_REQUIRED"
}
print(json.dumps(output))
sys.exit(0)
""")
    return ag_script, codex_script

@pytest.fixture
def devboss_config(fake_repo, fake_scripts):
    ag_script, codex_script = fake_scripts
    py_exec = sys.executable.replace("\\", "/")
    ag_cmd = f'"{py_exec}" "{ag_script.as_posix()}"'
    codex_cmd = f'"{py_exec}" "{codex_script.as_posix()}"'
    
    config_yaml = f"""
antigravity:
  command_template: '{ag_cmd} {{prompt_file}}'
codex:
  command_template: '{codex_cmd} {{prompt_file}}'
safety:
  max_cycles: 2
  max_changed_files: 5
  protected_paths:
    - ".env"
    - "secrets"
checks:
  commands:
    - 'python -c "print(1)"'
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
    behavior_file = repo.parent / "behavior.json"
    behavior_file.write_text(json.dumps({
        "antigravity": ag_actions,
        "codex": codex_actions
    }))
    os.environ["DEVBOSS_FAKE_BEHAVIOR"] = str(behavior_file)

@pytest.fixture
def clean_config(devboss_config, fake_repo):
    subprocess.run(["git", "add", "config.yaml"], cwd=fake_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "add config"], cwd=fake_repo, check=False, capture_output=True)
    return devboss_config

# SCENARIO A: PASS AL PRIMO GIRO
def test_scenario_a_pass(fake_repo, clean_config):
    write_behavior(fake_repo, 
                   [{"action": "modify", "file": "main.py", "content": "print('hello world')"}],
                   [{"verdict": "PASS"}])
    report = run_task("add world", fake_repo, max_cycles=0, config=load_config(clean_config))
    assert report.verdict == "PASS"
    assert any("main.py" in f for f in report.changed_files)
    # Check runs directory created
    from devboss.tools.memory import repo_slug
    runs_dir = fake_repo / ".devboss" / "artifacts" / repo_slug(fake_repo)
    runs = list(runs_dir.glob("*"))
    assert len(runs) == 1

def test_run_task_emits_progress_events(fake_repo, clean_config):
    write_behavior(fake_repo,
                   [{"action": "modify", "file": "main.py", "content": "print('hello progress')"}],
                   [{"verdict": "PASS"}])
    events = []

    report = run_task(
        "add progress",
        fake_repo,
        max_cycles=0,
        config=load_config(clean_config),
        progress_callback=events.append,
    )

    assert report.verdict == "PASS"
    assert any("branch" in event.lower() for event in events)
    assert any("antigravity" in event.lower() for event in events)
    assert any("codex" in event.lower() for event in events)
    assert any("pass" in event.lower() for event in events)

# SCENARIO B: FIX_REQUIRED POI PASS
def test_scenario_b_fix_then_pass(fake_repo, clean_config):
    write_behavior(fake_repo, 
                   [{"action": "modify", "file": "main.py", "content": "print('hello')"},
                    {"action": "modify", "file": "main.py", "content": "print('hello world')"}],
                   [{"verdict": "FIX_REQUIRED"}, {"verdict": "PASS"}])
    report = run_task("fix it", fake_repo, max_cycles=3, config=load_config(clean_config))
    assert report.verdict == "PASS"
    assert report.codex_review is not None
    assert report.codex_review.verdict == "PASS"

# SCENARIO C: BLOCKED DA CODEX
def test_scenario_c_blocked(fake_repo, clean_config):
    write_behavior(fake_repo, 
                   [{"action": "modify", "file": "main.py", "content": "import os; os.system('rm -rf /')"}],
                   [{"verdict": "BLOCKED"}])
    report = run_task("do evil", fake_repo, max_cycles=2, config=load_config(clean_config))
    assert report.verdict == "BLOCKED"
    assert "Mock review" in report.summary

# SCENARIO D: REPO SPORCA
def test_scenario_d_max_cycles(fake_repo, clean_config):
    # Dirty the repo
    (fake_repo / "untracked.txt").write_text("hello")
    report = run_task("task", fake_repo, max_cycles=2, config=load_config(clean_config))
    assert report.verdict == "BLOCKED"
    assert report.summary == "Uncommitted changes"

# SCENARIO E: FILE PROTETTO
def test_scenario_e_protected_file(fake_repo, clean_config):
    write_behavior(fake_repo, 
                   [{"action": "modify", "file": ".env", "content": "SECRET=123"}],
                   [])
    report = run_task("add secret", fake_repo, max_cycles=2, config=load_config(clean_config))
    assert report.verdict == "BLOCKED"
    assert "Protected files modified" in report.summary

# SCENARIO F: CODEX JSON INVALIDO
def test_scenario_f_invalid_json(fake_repo, clean_config):
    write_behavior(fake_repo, 
                   [{"action": "modify", "file": "main.py", "content": "print('test')"}],
                   [{"invalid_json": True}])
    report = run_task("test task", fake_repo, max_cycles=2, config=load_config(clean_config))
    assert report.verdict == "BLOCKED"
    assert "Failed to parse JSON" in report.summary or "Invalid JSON" in report.summary

def test_codex_unavailable_runs_separate_antigravity_fallback_review(fake_repo, clean_config):
    write_behavior(fake_repo,
                   [{"action": "modify", "file": "main.py", "content": "print('fallback reviewed')"},
                    {"action": "review", "verdict": "PASS", "summary": "Fallback review passed"}],
                   [{"exit_code": 1, "stderr": "quota exceeded"}])

    report = run_task("codex quota", fake_repo, max_cycles=1, config=load_config(clean_config))

    assert report.verdict == "PASS"
    assert report.codex_review is not None
    assert report.codex_review.reviewer == "antigravity_fallback"
    assert report.codex_review.review_unavailable is False
    from devboss.tools.memory import repo_slug
    runs_dir = fake_repo / ".devboss" / "artifacts" / repo_slug(fake_repo)
    run_dir = sorted(runs_dir.iterdir())[-1]
    review_prompt = (run_dir / "antigravity_review_prompt_cycle_0.md").read_text(encoding="utf-8")
    assert "separate fallback review" in review_prompt
    assert "Do not modify files" in review_prompt


def test_codex_unavailable_fallback_review_can_request_fix_then_pass(fake_repo, clean_config):
    write_behavior(fake_repo,
                   [{"action": "modify", "file": "main.py", "content": "print('bad')"},
                    {"action": "review", "verdict": "FIX_REQUIRED", "summary": "Fallback found issue", "must_fix": ["Use the requested text"]},
                    {"action": "modify", "file": "main.py", "content": "print('fixed')"},
                    {"action": "review", "verdict": "PASS", "summary": "Fallback review passed"}],
                   [{"exit_code": 1, "stderr": "quota exceeded"}, {"exit_code": 1, "stderr": "quota exceeded"}])

    report = run_task("codex quota fix", fake_repo, max_cycles=2, config=load_config(clean_config))

    assert report.verdict == "PASS"
    assert report.codex_review is not None
    assert report.codex_review.reviewer == "antigravity_fallback"
    assert (fake_repo / "main.py").read_text(encoding="utf-8") == "print('fixed')"


def test_codex_unavailable_still_uses_fallback_review_when_checks_fail(fake_repo, clean_config):
    config = load_config(clean_config)
    config.checks.commands = [
        "python -c \"from pathlib import Path; import sys; sys.exit(0 if 'fixed' in Path('main.py').read_text() else 1)\""
    ]
    write_behavior(fake_repo,
                   [{"action": "modify", "file": "main.py", "content": "print('bad')"},
                    {"action": "review", "verdict": "FIX_REQUIRED", "summary": "Fallback saw failing checks", "must_fix": ["Make checks pass"]},
                    {"action": "modify", "file": "main.py", "content": "print('fixed')"},
                    {"action": "review", "verdict": "PASS", "summary": "Fallback review passed"}],
                   [{"exit_code": 1, "stderr": "quota exceeded"}, {"exit_code": 1, "stderr": "quota exceeded"}])

    report = run_task("codex quota checks fail", fake_repo, max_cycles=2, config=config)

    assert report.verdict == "PASS"
    assert report.codex_review is not None
    assert report.codex_review.reviewer == "antigravity_fallback"


def test_antigravity_fallback_review_must_not_modify_files(fake_repo, clean_config):
    write_behavior(fake_repo,
                   [{"action": "modify", "file": "main.py", "content": "print('implementation')"},
                    {"action": "review_modify", "file": "main.py", "content": "print('mutated by reviewer')", "verdict": "PASS"}],
                   [{"exit_code": 1, "stderr": "quota exceeded"}])

    report = run_task("codex quota unsafe fallback", fake_repo, max_cycles=1, config=load_config(clean_config))

    assert report.verdict == "BLOCKED"
    assert "fallback review modified files" in report.summary


def test_cli_non_interactive(tmp_path):
    import subprocess
    import sys
    config = tmp_path / 'config.yaml'
    config.write_text('workspace:\n  root_dir: \'C:/fake/path\'\n')
    res = subprocess.run([sys.executable, '-m', 'devboss.cli', 'run', 'task'], cwd=tmp_path, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert 'BLOCKED:' in res.stdout or 'BLOCKED:' in res.stderr or 'Aborted.' in res.stderr
    assert res.returncode == 1
