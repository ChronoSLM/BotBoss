import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from rich.console import Console

from devboss.config import DevbossConfig, load_config
from devboss.models import FinalReport, ReviewResult
from devboss.prompts import (
    build_antigravity_fix_prompt,
    build_antigravity_implement_prompt,
    build_antigravity_review_prompt,
    build_antigravity_test_prompt,
    build_codex_review_prompt,
)
from devboss.tools import checks, git
from devboss.tools.artifacts import repo_runs_root
from devboss.tools.antigravity import run_antigravity, run_antigravity_review
from devboss.tools.codex import run_codex_review
from devboss.tools.llm import generate_text, generate_review
from devboss.tools.memory import load_relevant_memory, write_run_summary
from devboss.tools.ollama import generate_structured_task, LocalPlannerResult
from devboss.tools.redaction import redact_sensitive_text
from devboss.tools.shell import ForbiddenCommandError
from devboss.agents import AgentContext, ImplementerAgent, ReviewerAgent, TesterAgent, PlannerAgent
from devboss.tools.setup import run_scaffolding

console = Console()


@dataclass(frozen=True)
class RunIdentity:
    timestamp: str
    slug: str
    run_id: str


@dataclass
class CycleOutcome:
    verdict: Optional[str] = None
    summary: str = ""
    changed_files: list = field(default_factory=list)
    checks_output: str = ""
    review: Optional[ReviewResult] = None
    codex_feedback: str = ""
    should_break: bool = False


def slugify(text: str) -> str:
    text = text.lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:30]


def _run_identity(task_desc: str, now: Optional[datetime] = None) -> RunIdentity:
    now = now or datetime.now()
    timestamp = now.strftime("%Y-%m-%d_%H%M")
    slug = slugify(task_desc) or "task"
    return RunIdentity(timestamp=timestamp, slug=slug, run_id=f"{timestamp}_{slug}")


def _load_task_config(
    repo: Path,
    config: Optional[DevbossConfig] = None,
    max_cycles: int = 0,
) -> tuple[DevbossConfig, Path]:
    if config is None:
        config_path = Path("config.yaml")
        if not config_path.exists():
            console.print("[red]config.yaml not found. Using defaults but tool commands might fail.[/red]")
            config_path = Path("config.example.yaml")
        config = load_config(config_path)
        config_base_dir = config_path.resolve().parent
    else:
        config_base_dir = repo

    if max_cycles > 0:
        config.safety.max_cycles = max_cycles

    return config, config_base_dir


def _create_unique_run_dir(runs_dir: Path, run_id: str) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    run_dir = runs_dir / run_id
    counter = 1
    while run_dir.exists():
        run_dir = runs_dir / f"{run_id}-{counter}"
        counter += 1
    run_dir.mkdir(exist_ok=True)
    return run_dir


def _format_checks_output(check_results) -> str:
    out = []
    for result in check_results:
        out.append(
            "Command: "
            f"{result.command}\n"
            f"Exit Code: {result.exit_code}\n"
            f"Stdout: {result.stdout}\n"
            f"Stderr: {result.stderr}"
        )
    return "\n\n".join(out)


def redact_review(review: ReviewResult) -> ReviewResult:
    review.summary = redact_sensitive_text(review.summary)
    review.good = [redact_sensitive_text(item) for item in review.good]
    review.bad = [redact_sensitive_text(item) for item in review.bad]
    review.must_fix = [redact_sensitive_text(item) for item in review.must_fix]
    review.nice_to_have = [redact_sensitive_text(item) for item in review.nice_to_have]
    review.changed_files_assessment = redact_sensitive_text(review.changed_files_assessment)
    review.test_assessment = redact_sensitive_text(review.test_assessment)
    return review


def generate_final_report(
    run_id: str,
    task: str,
    verdict: str,
    summary: str,
    changed_files: list,
    checks_summary: str,
    codex_review: Optional[ReviewResult],
    run_dir: Path,
) -> FinalReport:
    report_content = f"""# Devboss Report

## Task
{task}

## Verdict
{verdict}

## Summary
{summary}

## Changed Files
{chr(10).join(f"- {f}" for f in changed_files) if changed_files else "None"}

## Checks
{checks_summary}

## Review
"""
    if codex_review:
        report_content += f"\n**Reviewer**: {codex_review.reviewer}\n"
        if codex_review.review_unavailable:
            report_content += "\n**Warning**: Codex review was unavailable.\n"
        report_content += f"""
**Summary**: {codex_review.summary}
**Risk Level**: {codex_review.risk_level}

### Good
{chr(10).join(f"- {item}" for item in codex_review.good)}

### Must Fix
{chr(10).join(f"- {item}" for item in codex_review.must_fix)}
"""

    report_path = run_dir / "report.md"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(redact_sensitive_text(report_content))

    return FinalReport(
        run_id=run_id,
        task=task,
        verdict=verdict,
        summary=summary,
        changed_files=changed_files,
        checks_summary=checks_summary,
        codex_review=codex_review,
    )


def _write_text_artifact(path: Path, content: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(redact_sensitive_text(content))


def _write_cycle_prompt(
    run_dir: Path,
    cycle: int,
    structured_task: str,
    repo: Path,
    codex_feedback: str,
    checks_output: str,
    memory_text: Optional[str],
    planner_note: Optional[str],
    is_tdd_phase: bool = False,
) -> Path:
    if is_tdd_phase:
        prompt = build_antigravity_test_prompt(
            structured_task,
            repo,
            codex_feedback,
            checks_output,
            memory_text=memory_text,
            planner_note=planner_note,
        )
    elif cycle == 0:
        prompt = build_antigravity_implement_prompt(
            structured_task,
            repo,
            codex_feedback,
            checks_output,
            memory_text=memory_text,
            planner_note=planner_note,
        )
    else:
        prompt = build_antigravity_fix_prompt(
            structured_task,
            repo,
            codex_feedback,
            memory_text=memory_text,
        )

    prompt_file = run_dir / f"prompt_cycle_{cycle}.md"
    _write_text_artifact(prompt_file, prompt)
    return prompt_file


def _write_antigravity_output(run_dir: Path, cycle: int, stdout: str, stderr: str) -> None:
    _write_text_artifact(run_dir / f"ag_out_cycle_{cycle}.txt", stdout + "\n" + stderr)


def _write_diff_artifact(repo: Path, run_dir: Path, cycle: int) -> tuple[str, str]:
    diff = git.diff(repo)
    safe_diff = redact_sensitive_text(diff)
    with open(run_dir / f"diff_cycle_{cycle}.diff", "w", encoding="utf-8") as f:
        f.write(safe_diff)
    return diff, safe_diff


def _run_checks_cycle(
    config: DevbossConfig,
    repo: Path,
    run_dir: Path,
    cycle: int,
) -> tuple[str, list]:
    check_results = checks.run_configured_checks(
        config.checks,
        repo,
        forbidden=config.safety.forbidden_commands,
    )
    checks_output = _format_checks_output(check_results)
    _write_text_artifact(run_dir / f"checks_cycle_{cycle}.txt", checks_output)
    failed_checks = [result for result in check_results if result.exit_code != 0]
    return checks_output, failed_checks


def _run_codex_review_cycle(
    config: DevbossConfig,
    repo: Path,
    run_dir: Path,
    cycle: int,
    structured_task: str,
    safe_diff: str,
    changed_files: list,
    checks_output: str,
    memory_text: Optional[str],
) -> ReviewResult:
    files_str = "\n".join(changed_files)
    review_prompt = build_codex_review_prompt(
        structured_task,
        safe_diff,
        files_str,
        checks_output,
        memory_text=memory_text,
    )

    codex_prompt_file = run_dir / f"codex_prompt_cycle_{cycle}.txt"
    _write_text_artifact(codex_prompt_file, review_prompt)

    if getattr(config, "llm", None) and config.llm.enabled:
        console.print(f"[blue]Reviewing with LLM ({config.llm.reviewer_model})...[/blue]")
        review = generate_review(review_prompt, config.llm.reviewer_model, source="LLM Review")
    else:
        review = run_codex_review(
            config.codex,
            codex_prompt_file,
            repo,
            forbidden=config.safety.forbidden_commands,
        )
    review = redact_review(review)

    with open(run_dir / f"codex_review_cycle_{cycle}.json", "w", encoding="utf-8") as f:
        f.write(review.model_dump_json(indent=2))

    return review


def _run_fallback_review_cycle(
    config: DevbossConfig,
    repo: Path,
    run_dir: Path,
    cycle: int,
    structured_task: str,
    safe_diff: str,
    files_str: str,
    checks_output: str,
    memory_text: Optional[str],
    changed_files: list,
    last_review: ReviewResult,
    emit_progress: Callable[[str], None],
) -> tuple[ReviewResult, Optional[CycleOutcome]]:
    console.print("[yellow]Codex unavailable. Running separate Antigravity fallback review...[/yellow]")
    emit_progress("Codex non disponibile: review Antigravity separata")
    fallback_prompt = build_antigravity_review_prompt(
        structured_task,
        repo,
        safe_diff,
        files_str,
        checks_output,
        memory_text=memory_text,
    )
    fallback_prompt = redact_sensitive_text(fallback_prompt)
    fallback_prompt_file = run_dir / f"antigravity_review_prompt_cycle_{cycle}.md"
    with open(fallback_prompt_file, "w", encoding="utf-8") as f:
        f.write(fallback_prompt)

    diff_before_fallback = git.diff(repo)
    try:
        fallback_review = run_antigravity_review(
            config.antigravity,
            fallback_prompt_file,
            cwd=repo,
            forbidden=config.safety.forbidden_commands,
        )
    except ForbiddenCommandError as exc:
        console.print(f"[red]{exc}[/red]")
        return last_review, CycleOutcome("BLOCKED", str(exc), changed_files, checks_output, last_review)

    fallback_review = redact_review(fallback_review)
    diff_after_fallback = git.diff(repo)
    changed_after_fallback = git.changed_files(repo)

    if diff_after_fallback != diff_before_fallback:
        msg = "Antigravity fallback review modified files; reviewer must be read-only"
        fallback_review.verdict = "BLOCKED"
        fallback_review.summary = msg
        fallback_review.should_continue = False
        with open(run_dir / f"antigravity_review_cycle_{cycle}.json", "w", encoding="utf-8") as f:
            f.write(fallback_review.model_dump_json(indent=2))
        return fallback_review, CycleOutcome("BLOCKED", msg, changed_after_fallback, checks_output, fallback_review)

    has_prot_after, prot_files_after = git.has_protected_changes(
        repo,
        config.safety.protected_paths,
        changed_after_fallback,
    )
    if has_prot_after:
        msg = f"Protected files modified during fallback review: {prot_files_after}"
        fallback_review.verdict = "BLOCKED"
        fallback_review.summary = msg
        fallback_review.should_continue = False
        with open(run_dir / f"antigravity_review_cycle_{cycle}.json", "w", encoding="utf-8") as f:
            f.write(fallback_review.model_dump_json(indent=2))
        return fallback_review, CycleOutcome("BLOCKED", msg, changed_after_fallback, checks_output, fallback_review)

    with open(run_dir / f"antigravity_review_cycle_{cycle}.json", "w", encoding="utf-8") as f:
        f.write(fallback_review.model_dump_json(indent=2))

    console.print(f"Fallback Review Verdict: [bold]{fallback_review.verdict}[/bold]")
    emit_progress(f"Antigravity fallback verdict: {fallback_review.verdict}")
    return fallback_review, None


def _run_task_cycle(
    cycle: int,
    config: DevbossConfig,
    repo: Path,
    run_dir: Path,
    structured_task: str,
    codex_feedback: str,
    checks_output: str,
    memory_text: Optional[str],
    planner_note: Optional[str],
    last_review: Optional[ReviewResult],
    emit_progress: Callable[[str], None],
    terminal_callback: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    is_tdd_phase: bool = False,
) -> CycleOutcome:
    
    if cancel_event and cancel_event.is_set():
        return CycleOutcome("BLOCKED", "Run cancelled by user", [], "", last_review)

    if is_tdd_phase:
        console.print(f"\n[bold magenta]=== TDD Phase (Writing Tests) ===[/bold magenta]")
        emit_progress("Fase TDD: scrittura test")
    else:
        console.print(f"\n[bold magenta]=== Cycle {cycle + 1}/{config.safety.max_cycles} ===[/bold magenta]")
        emit_progress(f"Ciclo {cycle + 1}/{config.safety.max_cycles}")

    prompt_file = _write_cycle_prompt(
        run_dir,
        cycle,
        structured_task,
        repo,
        codex_feedback,
        checks_output,
        memory_text,
        planner_note,
        is_tdd_phase=is_tdd_phase,
    )

    if getattr(config, "llm", None) and config.llm.enabled and getattr(config.llm, "use_local_agent", False):
        console.print("Running ReAct ImplementerAgent...")
        emit_progress(f"Agente ReAct ciclo {cycle + 1}")
        agent = ImplementerAgent(config)
        context = AgentContext(
            config=config,
            repo=repo,
            task=structured_task,
            memory=memory_text,
            checks_output=checks_output,
            emit_progress=emit_progress,
            stream_terminal=terminal_callback,
            cancel_event=cancel_event
        )
        try:
            agent_res = agent.act(context)
            _write_antigravity_output(run_dir, cycle, agent_res, "")
            res_ag_exit_code = 0
        except Exception as exc:
            console.print(f"[red]Agent Error: {exc}[/red]")
            _write_antigravity_output(run_dir, cycle, "", str(exc))
            res_ag_exit_code = 1
    else:
        console.print("Running Antigravity...")
        emit_progress(f"Antigravity ciclo {cycle + 1}")
        try:
            res_ag = run_antigravity(
                config.antigravity,
                prompt_file,
                cwd=repo,
                forbidden=config.safety.forbidden_commands,
            )
            res_ag_exit_code = res_ag.exit_code
            _write_antigravity_output(run_dir, cycle, res_ag.stdout, res_ag.stderr)
        except ForbiddenCommandError as exc:
            console.print(f"[red]{exc}[/red]")
            return CycleOutcome("BLOCKED", str(exc), [], checks_output, last_review)

    changed_files = git.changed_files(repo)
    has_prot, prot_files = git.has_protected_changes(repo, config.safety.protected_paths, changed_files)

    if res_ag_exit_code != 0:
        console.print("[red]Antigravity exited with error.[/red]")
        return CycleOutcome(
            "BLOCKED",
            "Antigravity process failed",
            changed_files if not has_prot else [],
            checks_output,
            last_review,
        )

    if has_prot:
        msg = f"Protected files modified: {prot_files}"
        console.print(f"[bold red]{msg}[/bold red]")
        return CycleOutcome("BLOCKED", msg, changed_files, checks_output, last_review)

    diff, safe_diff = _write_diff_artifact(repo, run_dir, cycle)

    if len(changed_files) > config.safety.max_changed_files:
        msg = f"Too many files changed ({len(changed_files)} > {config.safety.max_changed_files})"
        console.print(f"[bold red]{msg}[/bold red]")
        return CycleOutcome("BLOCKED", msg, changed_files, checks_output, last_review)

    if not diff.strip() and not changed_files:
        console.print("[yellow]No changes made by Antigravity.[/yellow]")
        if cycle > 0:
            return CycleOutcome(
                changed_files=changed_files,
                checks_output=checks_output,
                review=last_review,
                should_break=True,
            )
        return CycleOutcome("PASS", "No changes needed", changed_files, checks_output, last_review)

    console.print("Running checks...")
    emit_progress(f"Checks ciclo {cycle + 1}")
    try:
        checks_output, failed_checks = _run_checks_cycle(config, repo, run_dir, cycle)
    except ForbiddenCommandError as exc:
        console.print(f"[red]{exc}[/red]")
        return CycleOutcome("BLOCKED", str(exc), changed_files, checks_output, last_review)

    checks_failed = bool(failed_checks)

    console.print("Running Codex review...")
    emit_progress(f"Codex review ciclo {cycle + 1}")
    files_str = "\n".join(changed_files)
    last_review = _run_codex_review_cycle(
        config,
        repo,
        run_dir,
        cycle,
        structured_task,
        safe_diff,
        changed_files,
        checks_output,
        memory_text,
    )

    console.print(f"Review Verdict: [bold]{last_review.verdict}[/bold]")
    emit_progress(f"Codex verdict: {last_review.verdict}")

    if last_review.review_unavailable:
        last_review, fallback_outcome = _run_fallback_review_cycle(
            config,
            repo,
            run_dir,
            cycle,
            structured_task,
            safe_diff,
            files_str,
            checks_output,
            memory_text,
            changed_files,
            last_review,
            emit_progress,
        )
        if fallback_outcome:
            return fallback_outcome

    if checks_failed and not config.checks.continue_on_failure:
        console.print("[red]Checks failed! Forcing review to FIX_REQUIRED/BLOCKED.[/red]")
        if last_review.verdict == "PASS":
            last_review.verdict = "FIX_REQUIRED"
            last_review.summary = f"Checks failed: {failed_checks[0].command}"
            last_review.must_fix.append(f"Fix failing checks: {failed_checks[0].command}")

    if last_review.verdict == "PASS":
        console.print("[green]Task completed successfully![/green]")
        return CycleOutcome("PASS", "Passed review", changed_files, checks_output, last_review)

    if last_review.verdict == "BLOCKED":
        console.print(f"[red]Task blocked by review! {last_review.summary}[/red]")
        return CycleOutcome("BLOCKED", last_review.summary, changed_files, checks_output, last_review)

    if last_review.verdict == "FIX_REQUIRED":
        codex_feedback = last_review.summary + "\nMust fix:\n" + "\n".join(last_review.must_fix)
        if not last_review.should_continue:
            console.print("[red]Review said FIX_REQUIRED but should_continue is False.[/red]")
            return CycleOutcome("BLOCKED", "Review halted iteration", changed_files, checks_output, last_review)
            
        # Agent integration: TesterAgent intervenes if checks failed
        if checks_failed:
            tester = TesterAgent(config)
            test_ctx = AgentContext(config, repo, structured_task, checks_output=checks_output, stream_terminal=terminal_callback)
            test_advice = tester.act(test_ctx)
            codex_feedback += f"\n\n[TESTER AGENT FEEDBACK]\n{test_advice}"
            
        return CycleOutcome(
            changed_files=changed_files,
            checks_output=checks_output,
            review=last_review,
            codex_feedback=codex_feedback,
        )

    return CycleOutcome(
        changed_files=changed_files,
        checks_output=checks_output,
        review=last_review,
    )


def run_task(
    task_desc: str,
    repo: Path,
    max_cycles: int = 0,
    config: Optional[DevbossConfig] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
    terminal_callback: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> FinalReport:
    def emit_progress(message: str) -> None:
        if progress_callback:
            progress_callback(message)

    console.print(f"[bold blue]Starting Devboss for task:[/bold blue] {task_desc}")
    emit_progress("Avvio task")

    config, config_base_dir = _load_task_config(repo, config=config, max_cycles=max_cycles)

    if not git.is_git_repo(repo):
        if getattr(config, "workspace", None) and getattr(config.workspace, "allow_create_project", False):
            console.print("[bold yellow]Not a git repository! Attempting scaffolding...[/bold yellow]")
            emit_progress("Repo non trovato. Avvio scaffolding...")
            run_scaffolding(task_desc, repo)
        else:
            console.print("[bold red]Not a git repository![/bold red]")
            emit_progress("BLOCKED: repo Git non valida")
            return FinalReport(
                run_id="0",
                task=task_desc,
                verdict="BLOCKED",
                summary="Not a git repository",
                changed_files=[],
                checks_summary="",
            )

    status = git.status_porcelain(repo)
    
    if cancel_event and cancel_event.is_set():
        emit_progress("Run annullato dall'utente.")
        return FinalReport(run_id="0", task=task_desc, verdict="CANCELLED", summary="User cancelled", changed_files=[], checks_summary="")

    if status.strip():
        console.print("[yellow]Warning: Uncommitted changes found![/yellow]")
        console.print(status)
        console.print("[red]Execution blocked. Please commit or stash your changes before running Devboss.[/red]")
        emit_progress("BLOCKED: repo sporca")
        return FinalReport(
            run_id="0",
            task=task_desc,
            verdict="BLOCKED",
            summary="Uncommitted changes",
            changed_files=[],
            checks_summary="",
        )

    identity = _run_identity(task_desc)
    timestamp = identity.timestamp
    slug = identity.slug
    run_id = identity.run_id

    runs_dir = repo_runs_root(config, repo, config_base_dir)
    run_dir = _create_unique_run_dir(runs_dir, run_id)

    def finish(
        verdict: str,
        summary: str,
        changed_files: list,
        checks_summary: str,
        codex_review: Optional[ReviewResult] = None,
    ) -> FinalReport:
        report = generate_final_report(
            run_id,
            task_desc,
            verdict,
            summary,
            changed_files,
            checks_summary,
            codex_review,
            run_dir,
        )
        write_run_summary(
            config.memory,
            config_base_dir,
            run_id,
            task_desc,
            verdict,
            summary,
            changed_files,
            checks_summary,
            codex_review,
        )
        console.print(f"[bold green]Report and artifacts saved to:[/bold green] {run_dir}")
        emit_progress(f"{verdict}: {summary}")
        return report

    console.print("[blue]Syncing with remote...[/blue]")
    emit_progress("Sincronizzazione con il remote...")
    success, git_msg = git.sync_with_remote(repo)
    if not success:
        console.print(f"[bold red]Git sync failed. Aborting to avoid conflicts:\n{git_msg}[/bold red]")
        return finish("BLOCKED", "Git sync failed", [], "")

    branch_name = f"devboss/{slug}"
    if not git.create_branch(branch_name, repo):
        branch_name = f"devboss/{timestamp}_{slug}"
        if not git.create_branch(branch_name, repo):
            console.print(f"[bold red]Failed to create branch {branch_name}![/bold red]")
            return finish("BLOCKED", "Branch creation failed", [], "")

    console.print(f"[green]Created branch {branch_name} and run dir {run_dir}[/green]")
    emit_progress(f"Branch creato: {branch_name}")

    if cancel_event and cancel_event.is_set():
        emit_progress("Run annullato dall'utente.")
        return FinalReport(run_id="0", task=task_desc, verdict="CANCELLED", summary="User cancelled", changed_files=[], checks_summary="")

    planner = PlannerAgent(config)
    sub_tasks = planner.act(AgentContext(config, repo, task_desc, memory=load_relevant_memory(config.memory, repo, config_base_dir), stream_terminal=terminal_callback))
    
    console.print(f"[bold magenta]Planner broke task into {len(sub_tasks)} sub-tasks.[/bold magenta]")
    emit_progress(f"Il Planner ha diviso il task in {len(sub_tasks)} sotto-task.")
    
    planner_note = "\n".join(f"{i+1}. {st}" for i, st in enumerate(sub_tasks))
    with open(run_dir / "task_plan.txt", "w", encoding="utf-8") as f:
        f.write(redact_sensitive_text(planner_note))

    # We will iterate through sub-tasks. If there's only 1, it's just the original task.
    final_reports = []
    for step_idx, structured_task in enumerate(sub_tasks):
        console.print(f"\n[bold cyan]--- Executing Sub-Task {step_idx + 1}/{len(sub_tasks)} ---[/bold cyan]")
        emit_progress(f"Avvio Sotto-task {step_idx + 1}/{len(sub_tasks)}: {structured_task[:50]}...")
        
        with open(run_dir / f"task_step_{step_idx+1}.txt", "w", encoding="utf-8") as f:
            f.write(redact_sensitive_text(structured_task))

        codex_feedback = ""
        checks_output_str = ""
        last_review = None
        memory_text = load_relevant_memory(config.memory, repo, config_base_dir)

        if getattr(config, "tdd", None) and config.tdd.enabled:
            outcome = _run_task_cycle(
                -1,
                config,
                repo,
                run_dir,
                structured_task,
                codex_feedback,
                checks_output_str,
                memory_text,
                planner_note,
                last_review,
                emit_progress,
                terminal_callback,
                cancel_event,
                is_tdd_phase=True,
            )
            checks_output_str = outcome.checks_output
            last_review = outcome.review
            if outcome.verdict == "BLOCKED":
                return finish(outcome.verdict, outcome.summary, outcome.changed_files, checks_output_str, last_review)
            codex_feedback = outcome.codex_feedback

        step_verdict = "MAX_CYCLES_REACHED"
        step_summary = f"Reached max cycles ({config.safety.max_cycles})"
        for cycle in range(config.safety.max_cycles):
            outcome = _run_task_cycle(
                cycle,
                config,
                repo,
                run_dir,
                structured_task,
                codex_feedback,
                checks_output_str,
                memory_text,
                planner_note,
                last_review,
                emit_progress,
                terminal_callback,
                cancel_event,
            )

            checks_output_str = outcome.checks_output
            last_review = outcome.review

            if outcome.verdict:
                step_verdict = outcome.verdict
                step_summary = outcome.summary
                break

            if outcome.should_break:
                step_verdict = "PASS"
                step_summary = "No further changes needed."
                break

            codex_feedback = outcome.codex_feedback
            
        if step_verdict == "BLOCKED":
            return finish(step_verdict, f"Sub-task {step_idx+1} blocked: {step_summary}", git.changed_files(repo), checks_output_str, last_review)

    return finish(
        "PASS",
        f"Successfully completed all {len(sub_tasks)} sub-tasks.",
        git.changed_files(repo),
        checks_output_str,
        last_review,
    )
