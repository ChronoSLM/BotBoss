from pathlib import Path

from devboss.config import ToolConfig
from devboss.models import AgentResult, ReviewResult
from devboss.tools.codex import parse_review_json
from devboss.tools.shell import run_command

def run_antigravity(config: ToolConfig, prompt_file: Path, cwd: Path, forbidden: list[str] = None) -> AgentResult:
    """Runs Antigravity using the configured command template."""
    command = config.command_template.format(
        prompt_file=str(prompt_file.absolute())
    )
    # We allow long execution for the main agent
    return run_command(command, cwd=cwd, timeout=3600, forbidden=forbidden)

def run_antigravity_review(config: ToolConfig, prompt_file: Path, cwd: Path, forbidden: list[str] = None) -> ReviewResult:
    """Runs Antigravity as a separate fallback reviewer and parses JSON output."""
    res = run_antigravity(config, prompt_file, cwd=cwd, forbidden=forbidden)
    if res.exit_code != 0:
        return ReviewResult(
            verdict="BLOCKED",
            summary=f"Antigravity fallback review failed. Stderr: {res.stderr}",
            reviewer="antigravity_fallback",
            risk_level="HIGH",
            changed_files_assessment="Unknown",
            test_assessment="Unknown",
            should_continue=False,
        )

    review = parse_review_json(
        res.stdout,
        source="Antigravity fallback review",
        review_unavailable_on_error=False,
    )
    review.reviewer = "antigravity_fallback"
    review.review_unavailable = False
    if review.failure_kind != "invalid_output":
        review.failure_kind = None
    return review
