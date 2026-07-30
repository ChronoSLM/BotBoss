from pathlib import Path
from typing import Optional

from devboss.config import DevbossConfig
from devboss.tools.memory import repo_slug


def resolve_artifacts_root(config: DevbossConfig, config_base_dir: Path) -> Path:
    root = Path(config.artifacts.root_dir).expanduser()
    if not root.is_absolute():
        root = config_base_dir / root
    return root


def repo_runs_root(config: DevbossConfig, repo: Path, config_base_dir: Path) -> Path:
    return resolve_artifacts_root(config, config_base_dir) / repo_slug(repo)


def report_path(config: DevbossConfig, repo: Path, run_id: str, config_base_dir: Path) -> Path:
    return repo_runs_root(config, repo, config_base_dir) / run_id / "report.md"


def find_latest_report(config: DevbossConfig, repo: Path, config_base_dir: Path) -> Optional[Path]:
    runs_root = repo_runs_root(config, repo, config_base_dir)
    if not runs_root.exists():
        return None

    reports = [path for path in runs_root.glob("*/report.md") if path.is_file()]
    if not reports:
        return None
    return max(reports, key=lambda path: path.stat().st_mtime)
