import pytest
from unittest.mock import patch, MagicMock

from devboss.tools.llm import generate_text, generate_review, _candidate_json_objects

class MockChoice:
    def __init__(self, content):
        self.message = MagicMock()
        self.message.content = content

class MockResponse:
    def __init__(self, content):
        self.choices = [MockChoice(content)]

@patch("devboss.tools.llm.litellm.completion")
def test_generate_text_success(mock_completion):
    mock_completion.return_value = MockResponse("Hello world")
    result = generate_text("prompt", "model")
    assert result == "Hello world"
    mock_completion.assert_called_once()

@patch("devboss.tools.llm.litellm.completion")
def test_generate_text_failure(mock_completion):
    mock_completion.side_effect = Exception("API error")
    with pytest.raises(RuntimeError, match="LLM request failed: API error"):
        generate_text("prompt", "model")

def test_candidate_json_objects():
    text = 'some prefix {"key": "value"} some suffix {"a": 1}'
    objs = list(_candidate_json_objects(text))
    assert len(objs) == 2
    assert objs[0] == {"key": "value"}
    assert objs[1] == {"a": 1}
    
    bad_text = "no json here"
    assert len(list(_candidate_json_objects(bad_text))) == 0

@patch("devboss.tools.llm.litellm.completion")
def test_generate_review_success(mock_completion):
    valid_json = '''
    {
        "verdict": "PASS",
        "summary": "good",
        "risk_level": "LOW",
        "changed_files_assessment": "none",
        "test_assessment": "none",
        "should_continue": true
    }
    '''
    mock_completion.return_value = MockResponse(valid_json)
    result = generate_review("prompt", "model")
    assert result.verdict == "PASS"
    assert result.reviewer == "model"

@patch("devboss.tools.llm.litellm.completion")
def test_generate_review_invalid_json(mock_completion):
    mock_completion.return_value = MockResponse("just some text, no json")
    result = generate_review("prompt", "model")
    assert result.verdict == "BLOCKED"
    assert result.review_unavailable is True
    assert "Failed to parse JSON" in result.summary

@patch("devboss.tools.llm.litellm.completion")
def test_generate_review_bad_json_schema(mock_completion):
    mock_completion.return_value = MockResponse('{"missing": "fields"}')
    result = generate_review("prompt", "model")
    assert result.verdict == "BLOCKED"
    assert "Invalid JSON format" in result.summary

@patch("devboss.tools.llm.litellm.completion")
def test_generate_review_api_failure(mock_completion):
    mock_completion.side_effect = Exception("API Timeout")
    result = generate_review("prompt", "model")
    assert result.verdict == "BLOCKED"
    assert "request failed" in result.summary
    assert result.review_unavailable is True
