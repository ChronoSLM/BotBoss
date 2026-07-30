import pytest
from unittest.mock import patch, MagicMock
import json
import urllib.error
from devboss.config import OllamaConfig
from devboss.tools.ollama import get_available_models, check_models_status, generate_structured_task, LocalPlannerResult

@pytest.fixture
def base_config():
    config = OllamaConfig(enabled=True)
    return config

def test_get_available_models_success(base_config):
    mock_response = MagicMock()
    mock_response.read.return_value = json.dumps({
        "models": [{"name": "qwen2.5-coder:latest"}, {"name": "llama3:latest"}]
    }).encode('utf-8')
    mock_response.__enter__.return_value = mock_response
    
    with patch('urllib.request.urlopen', return_value=mock_response):
        models = get_available_models(base_config)
        assert "qwen2.5-coder:latest" in models
        assert "llama3:latest" in models
        assert len(models) == 2

def test_get_available_models_timeout(base_config):
    with patch('urllib.request.urlopen', side_effect=urllib.error.URLError("Timeout")):
        models = get_available_models(base_config)
        assert models == []

def test_check_models_status(base_config):
    mock_response = MagicMock()
    mock_response.read.return_value = json.dumps({
        "models": [{"name": "qwen2.5-coder:latest"}, {"name": "kimi-k2.5:cloud"}]
    }).encode('utf-8')
    mock_response.__enter__.return_value = mock_response
    
    base_config.roles.planner = True
    base_config.models.planner = "qwen2.5-coder:latest"
    
    base_config.roles.lightweight_review = True
    base_config.models.lightweight_review = "qwen3-coder:30b" # Missing
    
    base_config.roles.lesson_extraction = True
    base_config.models.lesson_extraction = "kimi-k2.5:cloud" # Cloud model
    
    with patch('urllib.request.urlopen', return_value=mock_response):
        status = check_models_status(base_config)
        
        # Planner: Present, Local -> OK
        planner_stat = next(s for s in status if s["role"] == "planner")
        assert planner_stat["present"] is True
        assert planner_stat["is_cloud"] is False
        assert planner_stat["status"] == "OK"
        
        # Lightweight Review: Missing -> WARNING
        lw_stat = next(s for s in status if s["role"] == "lightweight_review")
        assert lw_stat["present"] is False
        assert lw_stat["status"] == "WARNING"
        
        # Lesson Extraction: Present but Cloud -> WARNING
        lesson_stat = next(s for s in status if s["role"] == "lesson_extraction")
        assert lesson_stat["present"] is True
        assert lesson_stat["is_cloud"] is True
        assert lesson_stat["status"] == "WARNING"

def test_generate_structured_task_success(base_config):
    mock_response = MagicMock()
    mock_response.read.return_value = json.dumps({
        "response": "Generated note"
    }).encode('utf-8')
    mock_response.__enter__.return_value = mock_response
    
    with patch('urllib.request.urlopen', return_value=mock_response):
        res = generate_structured_task("some task", base_config)
        assert res.available is True
        assert res.note == "Generated note"
        assert res.warning is None

def test_generate_structured_task_disabled(base_config):
    base_config.enabled = False
    res = generate_structured_task("some task", base_config)
    assert res.available is False
    assert res.note is None

def test_generate_structured_task_role_disabled(base_config):
    base_config.roles.planner = False
    res = generate_structured_task("some task", base_config)
    assert res.available is False
    assert res.note is None

def test_generate_structured_task_failure(base_config):
    with patch('urllib.request.urlopen', side_effect=urllib.error.URLError("Refused")):
        res = generate_structured_task("some task", base_config)
        assert res.available is False
        assert res.note is None
        assert "URLError" in res.warning

def test_legacy_model_config():
    config = OllamaConfig(model="custom-gemma")
    assert config.get_planner_model() == "custom-gemma"
    
    # Overriding specific model takes precedence
    config.models.planner = "new-model"
    assert config.get_planner_model() == "new-model"
