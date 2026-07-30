import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class TelegramState:
    active_project: Optional[Path] = None
    latest_report_path: Optional[Path] = None
    latest_report_summary: Optional[str] = None


def load_telegram_state(path: Path) -> TelegramState:
    if not path.exists():
        return TelegramState()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return TelegramState()

    active_project = None
    raw_active_project = data.get("active_project")
    if raw_active_project:
        candidate = Path(raw_active_project).expanduser()
        if candidate.exists():
            active_project = candidate

    latest_report_path = None
    raw_latest_report_path = data.get("latest_report_path")
    if raw_latest_report_path:
        latest_report_path = Path(raw_latest_report_path).expanduser()

    latest_report_summary = data.get("latest_report_summary")
    if not isinstance(latest_report_summary, str):
        latest_report_summary = None

    return TelegramState(
        active_project=active_project,
        latest_report_path=latest_report_path,
        latest_report_summary=latest_report_summary,
    )


def save_telegram_state(path: Path, state: TelegramState) -> None:
    data = {
        "active_project": str(state.active_project) if state.active_project else None,
        "latest_report_path": str(state.latest_report_path) if state.latest_report_path else None,
        "latest_report_summary": state.latest_report_summary,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
