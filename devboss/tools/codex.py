import json
from pathlib import Path

from devboss.config import ToolConfig
from devboss.models import AgentResult, ReviewResult
from devboss.tools.shell import ForbiddenCommandError, run_command

def _classify_codex_failure(text: str) -> str:
    normalized = text.casefold()
    if "quota" in normalized or "credit" in normalized or "billing" in normalized or "rate limit" in normalized:
        return "quota"
    if "auth" in normalized or "login" in normalized or "unauthorized" in normalized or "api key" in normalized:
        return "auth"
    if "command not found" in normalized or "not recognized" in normalized:
        return "command_not_found"
    return "command_failed"

def run_codex_review(config: ToolConfig, prompt_file: Path, cwd: Path, forbidden: list[str] = None) -> ReviewResult:
    """Runs Codex to get a review and parses the JSON output."""
    command = config.command_template.format(prompt_file=str(prompt_file.absolute()))

    stdin_data = prompt_file.read_text(encoding="utf-8") if config.pass_prompt_via_stdin else None
    try:
        res = run_command(command, cwd=cwd, timeout=600, forbidden=forbidden, stdin_data=stdin_data)
    except ForbiddenCommandError as e:
        return ReviewResult(
            verdict="BLOCKED",
            summary=str(e),
            risk_level="HIGH",
            changed_files_assessment="Unknown",
            test_assessment="Unknown",
            should_continue=False
        )
    
    if res.exit_code != 0:
        # If Codex fails, we assume blocked
        failure_text = f"{res.stdout}\n{res.stderr}"
        return ReviewResult(
            verdict="BLOCKED",
            summary=f"Codex command failed. Stderr: {res.stderr}",
            risk_level="HIGH",
            changed_files_assessment="Unknown",
            test_assessment="Unknown",
            should_continue=False,
            review_unavailable=True,
            failure_kind=_classify_codex_failure(failure_text),
        )
    
    return parse_review_json(res.stdout)

def _candidate_json_objects(text: str):
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            data, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            yield data


def parse_review_json(text: str, source: str = "Codex", review_unavailable_on_error: bool = True) -> ReviewResult:
    """Extracts and parses review JSON from a reviewer output."""
    last_error = None
    saw_json = False
    for data in _candidate_json_objects(text):
        saw_json = True
        try:
            return ReviewResult(**data)
        except Exception as e:
            last_error = e
            continue

    if not saw_json:
        return ReviewResult(
            verdict="BLOCKED",
            summary=f"Failed to parse JSON from {source} output.",
            risk_level="HIGH",
            changed_files_assessment="",
            test_assessment="",
            should_continue=False,
            review_unavailable=review_unavailable_on_error,
            failure_kind="invalid_output",
        )

    return ReviewResult(
        verdict="BLOCKED",
        summary=f"Invalid JSON format from {source}: {last_error}",
        risk_level="HIGH",
        changed_files_assessment="",
        test_assessment="",
        should_continue=False,
        review_unavailable=review_unavailable_on_error,
        failure_kind="invalid_output",
    )
