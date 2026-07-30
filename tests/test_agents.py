from pathlib import Path
from unittest.mock import patch, MagicMock

from devboss.config import DevbossConfig
from devboss.agents import AgentContext, ImplementerAgent, ReviewerAgent, TesterAgent
from devboss.models import ReviewResult

@patch("devboss.agents.generate_text")
def test_implementer_agent(mock_generate):
    mock_generate.return_value = "def implementation(): pass"
    config = DevbossConfig()
    config.llm.enabled = True
    agent = ImplementerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test task", memory="")
    
    result = agent.act(context)
    assert result == "def implementation(): pass"
    mock_generate.assert_called_once()

@patch("devboss.agents.generate_text")
def test_implementer_agent_react_loop(mock_generate, tmp_path):
    # First response: ask to write a file
    # Second response: final answer
    mock_generate.side_effect = [
        "```json\n{\"tool\": \"write_file\", \"args\": {\"path\": \"output.py\", \"content\": \"print('hello')\"}}\n```",
        "Finished writing the file."
    ]
    
    config = DevbossConfig()
    config.llm.enabled = True
    agent = ImplementerAgent(config)
    context = AgentContext(config=config, repo=tmp_path, task="Test task", memory="")
    
    result = agent.act(context)
    
    assert result == "Finished writing the file."
    assert mock_generate.call_count == 2
    assert (tmp_path / "output.py").read_text() == "print('hello')"

@patch("devboss.agents.generate_review")
def test_reviewer_agent_passes(mock_review):
    mock_review.return_value = ReviewResult(
        verdict="PASS",
        summary="Looks good",
        good=[], must_fix=[], bad=[], risk_level="LOW",
        changed_files_assessment="None", test_assessment="None", should_continue=True
    )
    config = DevbossConfig()
    config.llm.enabled = True
    agent = ReviewerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test", diff="+new code")
    
    result = agent.act(context)
    assert result.verdict == "PASS"

def test_tester_agent_no_failures():
    config = DevbossConfig()
    config.llm.enabled = True
    agent = TesterAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test", checks_output="Exit Code: 0\nAll passing")
    
    result = agent.act(context)
    assert result == "Tests passed."

def test_implementer_agent_fallback():
    config = DevbossConfig()
    config.llm.enabled = False
    agent = ImplementerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test task", memory="")
    result = agent.act(context)
    assert "Fallback to tool execution" in result

def test_reviewer_agent_fallback_no_diff():
    config = DevbossConfig()
    config.llm.enabled = False
    agent = ReviewerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test", diff="")
    result = agent.act(context)
    assert result.verdict == "PASS"
    assert result.summary == "No changes to review."

def test_reviewer_agent_fallback_with_diff():
    config = DevbossConfig()
    config.llm.enabled = False
    agent = ReviewerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test", diff="+new line")
    result = agent.act(context)
    assert result.verdict == "PASS"
    assert result.summary == "Fallback review passed."

@patch("devboss.agents.generate_text")
def test_tester_agent_failures_llm_enabled(mock_generate):
    mock_generate.return_value = "Try fixing the syntax error on line 42."
    config = DevbossConfig()
    config.llm.enabled = True
    agent = TesterAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test task", checks_output="Exit Code: 1\nSyntaxError: invalid syntax")
    result = agent.act(context)
    assert "Try fixing" in result
    mock_generate.assert_called_once()

def test_tester_agent_failures_llm_disabled():
    config = DevbossConfig()
    config.llm.enabled = False
    agent = TesterAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Test task", checks_output="Exit Code: 1\nSyntaxError: invalid syntax")
    result = agent.act(context)
    assert "Tests failed. Please review the output." in result
