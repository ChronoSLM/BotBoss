from pathlib import Path
from unittest.mock import patch

from devboss.config import DevbossConfig
from devboss.agents import AgentContext, PlannerAgent

@patch("devboss.agents.generate_text")
def test_planner_agent_success(mock_generate):
    mock_generate.return_value = '```json\n["Step 1", "Step 2"]\n```'
    config = DevbossConfig()
    config.llm.enabled = True
    agent = PlannerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Do it", memory="")
    
    result = agent.act(context)
    assert result == ["Step 1", "Step 2"]
    mock_generate.assert_called_once()

@patch("devboss.agents.generate_text")
def test_planner_agent_invalid_json(mock_generate):
    mock_generate.return_value = "Just do it manually"
    config = DevbossConfig()
    config.llm.enabled = True
    agent = PlannerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Do it", memory="")
    
    result = agent.act(context)
    assert result == ["Do it"] # Fallback to original task
    mock_generate.assert_called_once()

def test_planner_agent_fallback():
    config = DevbossConfig()
    config.llm.enabled = False
    agent = PlannerAgent(config)
    context = AgentContext(config=config, repo=Path("."), task="Do it", memory="")
    
    result = agent.act(context)
    assert result == ["Do it"] # Fallback to original task
