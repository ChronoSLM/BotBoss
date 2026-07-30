import hmac
import hashlib
import json
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional

from devboss.config import DevbossConfig
from devboss.orchestrator import run_task
from devboss.tools.workspace import resolve_workspace_path

def verify_signature(payload_body: bytes, secret_token: str, signature_header: str) -> bool:
    """Verify that the payload was sent from GitHub by validating SHA256."""
    if not signature_header:
        return False
    hash_object = hmac.new(secret_token.encode('utf-8'), msg=payload_body, digestmod=hashlib.sha256)
    expected_signature = "sha256=" + hash_object.hexdigest()
    return hmac.compare_digest(expected_signature, signature_header)

def process_github_webhook(config: DevbossConfig, event: str, signature: str, payload_bytes: bytes):
    """Handles github webhooks in background."""
    if not verify_signature(payload_bytes, config.github.webhook_secret, signature):
        return
        
    if event != "pull_request":
        return
        
    data = json.loads(payload_bytes.decode('utf-8'))
    action = data.get("action")
    if action not in ["opened", "synchronize"]:
        return
        
    pr_data = data.get("pull_request", {})
    repo_data = data.get("repository", {})
    
    repo_name = repo_data.get("name")
    if not repo_name:
        return
        
    # Assume the repo directory matches the GitHub repo name inside the workspace
    if config.workspace.root_dir:
        repo_path = Path(config.workspace.root_dir) / repo_name
    else:
        repo_path = Path(repo_name)
        
    if not repo_path.exists():
        # Repository not found locally, cannot run Devboss review
        return

    pr_number = pr_data.get("number")
    pr_title = pr_data.get("title", "")
    pr_body = pr_data.get("body", "")
    comments_url = pr_data.get("comments_url")
    
    task_desc = f"Review Pull Request #{pr_number}: {pr_title}\n\n{pr_body}"
    
    # Run the orchestrator
    report = run_task(
        task_desc=task_desc,
        repo=repo_path,
        config=config,
    )
    
    # Post comment back to GitHub
    if comments_url and config.github.token:
        comment_body = f"## Devboss PR Review\n**Verdict:** {report.verdict}\n\n{report.summary}"
        _post_github_comment(comments_url, config.github.token, comment_body)

def _post_github_comment(url: str, token: str, body: str):
    req = urllib.request.Request(url, method="POST")
    req.add_header("Authorization", f"token {token}")
    req.add_header("Accept", "application/vnd.github.v3+json")
    req.add_header("Content-Type", "application/json")
    
    payload = json.dumps({"body": body}).encode("utf-8")
    try:
        with urllib.request.urlopen(req, data=payload, timeout=10) as response:
            pass
    except urllib.error.URLError:
        pass
