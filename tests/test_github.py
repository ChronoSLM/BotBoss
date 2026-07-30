import json
import pytest
from unittest.mock import patch, MagicMock

from devboss.config import DevbossConfig
from devboss.tools.github import process_github_webhook, verify_signature

def test_verify_signature():
    secret = "my_secret"
    payload = b'{"action": "opened"}'
    
    # Pre-calculated HMAC SHA256 for the above
    import hmac, hashlib
    expected_mac = hmac.new(secret.encode('utf-8'), msg=payload, digestmod=hashlib.sha256).hexdigest()
    
    assert verify_signature(payload, secret, "sha256=" + expected_mac) is True
    assert verify_signature(payload, secret, "sha256=invalid") is False
    assert verify_signature(payload, secret, "") is False

@patch("devboss.tools.github.run_task")
@patch("devboss.tools.github._post_github_comment")
def test_process_github_webhook_success(mock_post_comment, mock_run_task):
    config = DevbossConfig()
    config.github.webhook_secret = "secret"
    config.github.token = "gh_token"
    
    payload_dict = {
        "action": "opened",
        "pull_request": {
            "number": 42,
            "title": "Fix bug",
            "body": "Fixes #1",
            "comments_url": "https://api.github.com/repos/test/test/issues/42/comments"
        },
        "repository": {
            "name": "test_repo"
        }
    }
    payload = json.dumps(payload_dict).encode("utf-8")
    
    import hmac, hashlib
    signature = "sha256=" + hmac.new(b"secret", msg=payload, digestmod=hashlib.sha256).hexdigest()
    
    mock_run_task.return_value = MagicMock(verdict="PASS", summary="Looks good")
    
    with patch("devboss.tools.github.Path.exists", return_value=True):
        process_github_webhook(config, "pull_request", signature, payload)
    
    mock_run_task.assert_called_once()
    assert mock_run_task.call_args[1]["task_desc"] == "Review Pull Request #42: Fix bug\n\nFixes #1"
    
    mock_post_comment.assert_called_once_with(
        "https://api.github.com/repos/test/test/issues/42/comments",
        "gh_token",
        "## Devboss PR Review\n**Verdict:** PASS\n\nLooks good"
    )

def test_process_github_webhook_invalid_signature():
    config = DevbossConfig()
    config.github.webhook_secret = "secret"
    
    payload = b'{"action": "opened"}'
    
    with patch("devboss.tools.github.run_task") as mock_run_task:
        process_github_webhook(config, "pull_request", "sha256=bad", payload)
        mock_run_task.assert_not_called()
