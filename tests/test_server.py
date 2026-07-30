import os
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from devboss.server import app, get_config, get_artifacts_root
from devboss.config import DevbossConfig

client = TestClient(app)

def test_index_route():
    response = client.get("/")
    assert response.status_code == 200
    assert "Devboss Live Dashboard" in response.text
    assert "hx-get=\"/api/reports/html\"" in response.text

@patch("devboss.server.get_artifacts_root")
def test_api_reports_html_no_reports(mock_get_artifacts_root, tmp_path):
    # Simulate an empty artifacts root
    mock_get_artifacts_root.return_value = tmp_path
    
    response = client.get("/api/reports/html")
    assert response.status_code == 200
    assert "<i>No reports found.</i>" in response.text

@patch("devboss.server.get_artifacts_root")
def test_api_reports_html_with_reports(mock_get_artifacts_root, tmp_path):
    repo_dir = tmp_path / "test_repo"
    run_dir = repo_dir / "test_run_123"
    run_dir.mkdir(parents=True)
    report_file = run_dir / "report.md"
    report_file.write_text("Test report content", encoding="utf-8")
    
    mock_get_artifacts_root.return_value = tmp_path
    
    response = client.get("/api/reports/html")
    assert response.status_code == 200
    assert "test_repo" in response.text
    assert "test_run_123" in response.text
    assert "hx-get='/api/reports/test_repo/test_run_123'" in response.text

@patch("devboss.server.get_artifacts_root")
def test_api_report_content_exists(mock_get_artifacts_root, tmp_path):
    repo_dir = tmp_path / "test_repo"
    run_dir = repo_dir / "test_run_123"
    run_dir.mkdir(parents=True)
    report_file = run_dir / "report.md"
    report_file.write_text("## Awesome Report\nEverything passed.", encoding="utf-8")
    
    mock_get_artifacts_root.return_value = tmp_path
    
    response = client.get("/api/reports/test_repo/test_run_123")
    assert response.status_code == 200
    assert "Awesome Report" in response.text
    assert "Everything passed." in response.text

@patch("devboss.server.get_artifacts_root")
def test_api_report_content_not_found(mock_get_artifacts_root, tmp_path):
    mock_get_artifacts_root.return_value = tmp_path
    
    response = client.get("/api/reports/test_repo/test_run_404")
    assert response.status_code == 200
    assert "Report not found" in response.text

def test_get_config_fallback():
    with patch("devboss.server._find_cli_config_path", return_value=None):
        config = get_config()
        assert isinstance(config, DevbossConfig)

def test_get_artifacts_root_fallback(tmp_path):
    config = DevbossConfig()
    config.artifacts.root_dir = str(tmp_path / "dummy_artifacts")
    
    with patch("devboss.server._find_cli_config_path", return_value=None):
        root = get_artifacts_root(config)
        assert str(root).endswith("dummy_artifacts")

def test_websocket_stream():
    with client.websocket_connect("/ws/stream") as websocket:
        # We don't send anything, just check connection is accepted
        pass

def test_telegram_webhook_ignored_if_disabled():
    response = client.post("/api/telegram/webhook", json={"message": {"text": "hello"}})
    assert response.status_code == 200
    assert response.json()["status"] == "ignored"

@patch("devboss.server.get_config")
def test_telegram_webhook_accepted(mock_get_config):
    config = DevbossConfig()
    config.telegram.enabled = True
    config.telegram.webhook_url = "https://example.com"
    mock_get_config.return_value = config
    
    response = client.post("/api/telegram/webhook", json={"message": {"text": "hello", "chat": {"id": 123}}})
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

def test_github_webhook_ignored_if_disabled():
    response = client.post("/api/github/webhook", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "ignored"

@patch("devboss.server.get_config")
def test_github_webhook_accepted(mock_get_config):
    config = DevbossConfig()
    config.github.enabled = True
    config.github.webhook_secret = "secret"
    mock_get_config.return_value = config
    
    response = client.post("/api/github/webhook", json={"action": "opened"}, headers={"X-GitHub-Event": "pull_request"})
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
