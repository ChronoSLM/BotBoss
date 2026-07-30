from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from devboss.config import ChecksConfig, DevbossConfig
from devboss.models import CheckResult
from devboss.tools import checks, git
from devboss.tools.artifacts import find_latest_report as _find_latest_report
from devboss.tools.artifacts import resolve_artifacts_root as _resolve_artifacts_root
from devboss.tools.redaction import redact_sensitive_text
from devboss.tools.shell import ForbiddenCommandError


@dataclass
class ProjectStatus:
    repo: Path
    is_git_repo: bool
    branch: str = "unknown"
    dirty: bool = False
    changed_files: List[str] = field(default_factory=list)
    latest_report: Optional[Path] = None
    error: Optional[str] = None


@dataclass
class ProjectCheckReport:
    verdict: str
    results: List[CheckResult] = field(default_factory=list)
    error: Optional[str] = None


def resolve_artifacts_root(config: DevbossConfig, config_base_dir: Path) -> Path:
    return _resolve_artifacts_root(config, config_base_dir)


def find_latest_report(config: DevbossConfig, repo: Path, config_base_dir: Path) -> Optional[Path]:
    return _find_latest_report(config, repo, config_base_dir)


def get_project_status(config: DevbossConfig, repo: Path, config_base_dir: Path) -> ProjectStatus:
    repo = repo.expanduser().resolve()
    try:
        if not git.is_git_repo(repo):
            return ProjectStatus(repo=repo, is_git_repo=False, error="Not a git repository")
        status = git.status_porcelain(repo)
        changed = git.changed_files(repo) if status.strip() else []
        return ProjectStatus(
            repo=repo,
            is_git_repo=True,
            branch=git.current_branch(repo) or "unknown",
            dirty=bool(status.strip()),
            changed_files=changed,
            latest_report=find_latest_report(config, repo, config_base_dir),
        )
    except FileNotFoundError:
        return ProjectStatus(repo=repo, is_git_repo=False, error="Repository path not found")


def run_project_checks(config: ChecksConfig, repo: Path, forbidden: List[str]) -> ProjectCheckReport:
    if not config.commands:
        return ProjectCheckReport(verdict="NO_CHECKS")
    try:
        results = checks.run_configured_checks(config, repo, forbidden=forbidden)
    except ForbiddenCommandError as exc:
        return ProjectCheckReport(verdict="BLOCKED", error=redact_sensitive_text(str(exc)))

    failed = [result for result in results if result.exit_code != 0]
    return ProjectCheckReport(verdict="FIX_REQUIRED" if failed else "PASS", results=results)


def format_project_status(status: ProjectStatus) -> str:
    lines = [f"Repo: {status.repo}"]
    if not status.is_git_repo:
        lines.append(f"Stato repo: {status.error or 'non Git'}")
        return "\n".join(lines)

    lines.append(f"Branch: {status.branch}")
    lines.append(f"Repo: {'modifiche presenti' if status.dirty else 'pulita'}")
    if status.changed_files:
        lines.append("File:")
        lines.extend(f"- {item}" for item in status.changed_files[:10])
        if len(status.changed_files) > 10:
            lines.append(f"- ... altri {len(status.changed_files) - 10}")
    if status.latest_report:
        lines.append(f"Ultimo report: {status.latest_report}")
    return "\n".join(redact_sensitive_text(line) for line in lines)


def format_project_check(report: ProjectCheckReport) -> str:
    lines = [f"Risultato: {report.verdict}"]
    if report.error:
        lines.append(report.error)
        return "\n".join(lines)
    if not report.results:
        lines.append("Checks: nessun comando configurato")
        return "\n".join(lines)
    lines.append("Checks:")
    for result in report.results:
        label = "PASS" if result.exit_code == 0 else "FAIL"
        lines.append(f"- {label} {result.command} (exit {result.exit_code})")
        output = redact_sensitive_text((result.stderr or result.stdout or "").strip())
        if output:
            lines.append(output[:400].rstrip() + ("..." if len(output) > 400 else ""))
    return "\n".join(lines)
