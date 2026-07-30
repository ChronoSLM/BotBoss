import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import List

from devboss.config import DevbossConfig
from devboss.tools.redaction import redact_sensitive_text


@dataclass
class DoctorItem:
    name: str
    status: str
    message: str


@dataclass
class DoctorReport:
    verdict: str
    items: List[DoctorItem]


def _status(items: List[DoctorItem], name: str, status: str, message: str) -> None:
    items.append(DoctorItem(name=name, status=status, message=redact_sensitive_text(message)))


def _configured_root_writable(root_value: str) -> bool:
    root = Path(root_value).expanduser()
    target = root if root.exists() else root.parent
    return target.exists() and os.access(target, os.W_OK)


def run_doctor(config: DevbossConfig) -> DoctorReport:
    items: List[DoctorItem] = []

    if config.workspace.root_dir:
        workspace = Path(config.workspace.root_dir).expanduser()
        if workspace.exists() and workspace.is_dir():
            _status(items, "workspace", "PASS", f"Workspace ok: {workspace}")
        else:
            _status(items, "workspace", "BLOCKED", f"Workspace missing: {workspace}")
    else:
        _status(items, "workspace", "WARN", "workspace.root_dir is not configured")

    if shutil.which("git"):
        _status(items, "git", "PASS", "Git available")
    else:
        _status(items, "git", "BLOCKED", "Git executable not found")

    if config.antigravity.command_template.strip():
        _status(items, "antigravity", "PASS", "Antigravity command_template configured")
    else:
        _status(items, "antigravity", "BLOCKED", "Antigravity command_template missing")

    if config.codex.command_template.strip():
        _status(items, "codex", "PASS", "Codex command_template configured")
    else:
        _status(items, "codex", "WARN", "Codex command_template missing")

    if _configured_root_writable(config.artifacts.root_dir):
        _status(items, "artifacts", "PASS", f"Artifacts root writable: {Path(config.artifacts.root_dir).expanduser()}")
    else:
        _status(items, "artifacts", "BLOCKED", f"Artifacts root is not writable: {config.artifacts.root_dir}")

    if not config.memory.enabled:
        _status(items, "memory", "WARN", "Memory disabled")
    elif _configured_root_writable(config.memory.root_dir):
        _status(items, "memory", "PASS", f"Memory root writable: {Path(config.memory.root_dir).expanduser()}")
    else:
        _status(items, "memory", "BLOCKED", f"Memory root is not writable: {config.memory.root_dir}")

    token = config.telegram.bot_token or os.environ.get(config.telegram.bot_token_env)
    if token:
        _status(items, "telegram_token", "PASS", "Telegram token configured")
    else:
        _status(items, "telegram_token", "WARN", f"Telegram token missing: {config.telegram.bot_token_env}")

    if config.telegram.allowed_chat_ids:
        _status(items, "telegram_allowed_chats", "PASS", "Telegram allowed_chat_ids configured")
    elif config.telegram.allow_first_chat_auth:
        _status(items, "telegram_allowed_chats", "WARN", "Telegram allowed_chat_ids empty; first-chat setup mode is enabled")
    elif config.telegram.enabled:
        _status(items, "telegram_allowed_chats", "BLOCKED", "Telegram enabled but allowed_chat_ids is empty")
    else:
        _status(items, "telegram_allowed_chats", "WARN", "Telegram allowed_chat_ids empty; Telegram command will refuse chats until configured")

    if any(item.status == "BLOCKED" for item in items):
        verdict = "BLOCKED"
    elif any(item.status == "WARN" for item in items):
        verdict = "WARN"
    else:
        verdict = "PASS"

    return DoctorReport(verdict=verdict, items=items)


def format_doctor_report(report: DoctorReport) -> str:
    lines = [f"Doctor: {report.verdict}", ""]
    for item in report.items:
        lines.append(f"- {item.status} {item.name}: {item.message}")
    return "\n".join(lines)
