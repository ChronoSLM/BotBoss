from pathlib import Path
from unittest.mock import patch, MagicMock
import json

from devboss.config import DevbossConfig
from devboss.tools.setup import generate_setup_commands, run_scaffolding

@patch("devboss.tools.setup.generate_text")
def test_generate_setup_commands_success(mock_generate):
    mock_generate.return_value = '```json\n["npx create-react-app ."]\n```'
    config = DevbossConfig()
    config.llm.enabled = True
    
    commands = generate_setup_commands("Create react app", Path("."), config)
    assert commands == ["npx create-react-app ."]

@patch("devboss.tools.setup.generate_text")
def test_generate_setup_commands_empty(mock_generate):
    mock_generate.return_value = "[]"
    config = DevbossConfig()
    config.llm.enabled = True
    
    commands = generate_setup_commands("Fix a bug", Path("."), config)
    assert commands == []

@patch("devboss.tools.setup.generate_text")
def test_generate_setup_commands_disabled(mock_generate):
    config = DevbossConfig()
    config.llm.enabled = False
    
    commands = generate_setup_commands("Fix a bug", Path("."), config)
    assert commands == []
    mock_generate.assert_not_called()

@patch("devboss.tools.setup.generate_setup_commands")
@patch("devboss.tools.setup.subprocess.run")
def test_run_scaffolding_success(mock_run, mock_generate, tmp_path):
    mock_generate.return_value = ["npx create-next-app ."]
    
    # Mock successful subprocess execution
    mock_run.return_value = MagicMock(returncode=0)
    
    config = DevbossConfig()
    def emit_progress(msg): pass
    
    repo = tmp_path / "new_project"
    
    assert run_scaffolding("Create next app", repo, config, emit_progress) is True
    assert repo.exists()
    assert mock_run.call_count == 4 # 1 for npx, 3 for git init/add/commit

@patch("devboss.tools.setup.generate_setup_commands")
@patch("devboss.tools.setup.subprocess.run")
def test_run_scaffolding_failure(mock_run, mock_generate, tmp_path):
    mock_generate.return_value = ["npx fail-app ."]
    
    # Mock failing subprocess execution
    mock_run.return_value = MagicMock(returncode=1, stderr="Failed")
    
    config = DevbossConfig()
    def emit_progress(msg): pass
    
    repo = tmp_path / "new_project"
    
    assert run_scaffolding("Create next app", repo, config, emit_progress) is False
    assert mock_run.call_count == 1 # stopped after npx failed
