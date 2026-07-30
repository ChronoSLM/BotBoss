import os
import json
import pytest
from pathlib import Path
from devboss.config import DevbossConfig, LearningConfig
from devboss.tools.learning import (
    init_learning_workspace,
    write_run_record,
    extract_and_save_lessons,
    check_proposed_rules,
    get_relevant_lessons_text,
    _get_learning_dir
)

@pytest.fixture
def base_config(tmp_path):
    config = DevbossConfig()
    config.learning = LearningConfig(
        enabled=True,
        root_dir=str(tmp_path / "learning"),
        write_run_records=True,
        extract_lessons_after_run=True,
        use_lessons_in_prompts=True,
        require_approval_for_prompt_updates=True,
        max_lessons_in_prompt=8,
        min_repeated_failures_for_rule_proposal=2
    )
    return config

def test_init_learning_workspace(base_config):
    init_learning_workspace(base_config)
    learning_dir = _get_learning_dir(base_config)
    
    assert learning_dir.exists()
    assert (learning_dir / "projects").exists()
    assert (learning_dir / "templates").exists()
    assert (learning_dir / "runs.jsonl").exists()
    assert (learning_dir / "lessons.md").exists()
    assert (learning_dir / "proposed_rules.md").exists()

def test_write_run_record(base_config):
    init_learning_workspace(base_config)
    run_data = {
        "run_id": "test_1",
        "final_verdict": "PASS",
        "secret_key": "my_secret_token"
    }
    
    # We don't have explicit redaction in test for "secret_key" because redact_sensitive_text 
    # typically works on known patterns, but let's just ensure it writes JSON correctly.
    write_run_record(run_data, base_config)
    
    runs_file = _get_learning_dir(base_config) / "runs.jsonl"
    with open(runs_file, "r") as f:
        lines = f.readlines()
        assert len(lines) == 1
        saved_data = json.loads(lines[0])
        assert saved_data["run_id"] == "test_1"

def test_extract_and_save_lessons_must_fix(base_config):
    init_learning_workspace(base_config)
    run_data = {
        "run_id": "test_2",
        "project_slug": "test_project",
        "final_verdict": "FIX_REQUIRED",
        "codex_verdict": "FIX_REQUIRED\nMust fix:\n- Do not use global state",
        "checks": {}
    }
    
    extract_and_save_lessons(run_data, base_config)
    
    learning_dir = _get_learning_dir(base_config)
    
    with open(learning_dir / "lessons.md", "r") as f:
        content = f.read()
        assert "Do not use global state" in content
        
    with open(learning_dir / "projects" / "test_project.md", "r") as f:
        content = f.read()
        assert "Do not use global state" in content

def test_extract_and_save_lessons_blocked(base_config):
    init_learning_workspace(base_config)
    run_data = {
        "run_id": "test_3",
        "project_slug": "test_project",
        "final_verdict": "BLOCKED",
        "errors_redacted": ["Protected files modified: .env"],
        "checks": {}
    }
    
    extract_and_save_lessons(run_data, base_config)
    
    learning_dir = _get_learning_dir(base_config)
    
    with open(learning_dir / "lessons.md", "r") as f:
        content = f.read()
        assert "blocked by protected paths" in content

def test_check_proposed_rules(base_config):
    init_learning_workspace(base_config)
    run_data = {
        "run_id": "test_4",
        "checks": {"npm run lint": "FAIL"}
    }
    # Write twice to hit min_repeated_failures_for_rule_proposal = 2
    write_run_record(run_data, base_config)
    write_run_record(run_data, base_config)
    
    check_proposed_rules(base_config)
    
    prop_file = _get_learning_dir(base_config) / "proposed_rules.md"
    with open(prop_file, "r") as f:
        content = f.read()
        assert "npm run lint" in content
        assert "PENDING_APPROVAL" in content

def test_get_relevant_lessons_text(base_config):
    init_learning_workspace(base_config)
    
    # Pre-populate project lessons
    proj_file = _get_learning_dir(base_config) / "projects" / "test_project.md"
    with open(proj_file, "w") as f:
        f.write("- Avoid global variables\n")
        
    text = get_relevant_lessons_text("test_project", base_config)
    
    assert "<devboss_lessons>" in text
    assert "- Avoid global variables" in text
    assert "advisory only" in text
