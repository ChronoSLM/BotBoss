import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.prompt import Prompt

from devboss import __version__
from devboss.config import DevbossConfig, load_config
from devboss.orchestrator import run_task
from devboss.tools.doctor import format_doctor_report, run_doctor
from devboss.tools.artifacts import report_path
from devboss.tools.memory import append_memory_note, init_memory, load_relevant_memory
from devboss.tools.project_ops import format_project_check, format_project_status, get_project_status, run_project_checks
from devboss.tools.telegram_bot import DevbossTelegramBot
from devboss.tools.workspace import create_new_project, list_projects, resolve_workspace_path

app = typer.Typer(help="Devboss CLI - Local Orchestrator Agent")
memory_app = typer.Typer(help="Manage local Devboss memory")
console = Console()


def _find_cli_config_path() -> Optional[Path]:
    package_root = Path(__file__).resolve().parents[1]
    for config_path in (
        Path("config.yaml"),
        Path("config.example.yaml"),
        package_root / "config.yaml",
        package_root / "config.example.yaml",
    ):
        if config_path.exists():
            return config_path
    return None


def _load_cli_config() -> DevbossConfig:
    config_path = _find_cli_config_path()
    if config_path:
        return load_config(config_path)
    return DevbossConfig()


def _load_cli_config_with_base() -> tuple[DevbossConfig, Path]:
    config_path = _find_cli_config_path()
    if config_path:
        return load_config(config_path), config_path.resolve().parent
    return DevbossConfig(), Path.cwd()


def _resolve_cli_repo(config: DevbossConfig, repo: Path) -> Path:
    if config.workspace.root_dir:
        return resolve_workspace_path(Path(config.workspace.root_dir), repo)
    return repo.expanduser().resolve()


def _resolve_artifact_report_path(config: DevbossConfig, repo: Path, run_id: str) -> Path:
    config_path = Path("config.yaml") if Path("config.yaml").exists() else Path("config.example.yaml")
    return report_path(config, repo, run_id, config_path.resolve().parent)


@app.command()
def version():
    """Show the version of Devboss."""
    console.print(f"Devboss v{__version__}")


@app.command()
def run(
    task: str = typer.Argument(..., help="Description of the task to perform"),
    repo: Optional[Path] = typer.Option(None, help="Path to the repository"),
    max_cycles: int = typer.Option(0, help="Max iteration cycles (0 to use config)"),
):
    """Run a task via Devboss."""
    config = _load_cli_config()

    if repo is not None:
        if config.workspace.root_dir:
            repo = resolve_workspace_path(Path(config.workspace.root_dir), repo)
        else:
            repo = repo.resolve()
    else:
        if not sys.stdin.isatty():
            console.print("[bold red]BLOCKED: Missing --repo in a non-interactive terminal.[/bold red]")
            raise typer.Exit(code=1)

        if not config.workspace.root_dir:
            console.print("[yellow]workspace.root_dir is not configured. Using current directory.[/yellow]")
            repo = Path(".").resolve()
        else:
            projects = list_projects(config.workspace)
            console.print(f"\nWorkspace: {config.workspace.root_dir}\n")
            console.print("Choose project:")
            for i, p in enumerate(projects):
                git_status = "git" if p["is_git"] else "no git"
                console.print(f"[{i + 1}] {p['name']} ({git_status})")

            create_idx = len(projects) + 1
            if config.workspace.allow_create_project:
                console.print(f"[{create_idx}] + Create new project")

            choice = Prompt.ask("\nChoice")

            try:
                choice_idx = int(choice)
            except ValueError:
                console.print("[red]Invalid choice.[/red]")
                raise typer.Exit(code=1)

            if 1 <= choice_idx <= len(projects):
                repo = projects[choice_idx - 1]["path"]
            elif config.workspace.allow_create_project and choice_idx == create_idx:
                new_name = Prompt.ask("New project name")
                repo = create_new_project(config.workspace, new_name)
                console.print(f"[green]Project created: {repo}[/green]")
            else:
                console.print("[red]Invalid choice.[/red]")
                raise typer.Exit(code=1)

    report = run_task(task, repo, max_cycles, config=config)

    color = "green" if report.verdict == "PASS" else "red" if report.verdict == "BLOCKED" else "yellow"
    console.print(f"\n[bold {color}]Final Verdict: {report.verdict}[/bold {color}]")
    console.print(f"Summary: {report.summary}")
    console.print(f"Report saved to {_resolve_artifact_report_path(config, repo, report.run_id)}")


@app.command()
def telegram():
    """Start the Telegram long-polling bot."""
    config = _load_cli_config()
    if not config.telegram.enabled:
        console.print("[yellow]telegram.enabled is false; starting because the command was invoked explicitly.[/yellow]")
    bot = DevbossTelegramBot(config)
    bot.start_polling()


@app.command()
def doctor():
    """Check local Devboss configuration and dependencies."""
    config = _load_cli_config()
    console.print(format_doctor_report(run_doctor(config)))


@app.command()
def server(
    host: str = typer.Option("127.0.0.1", help="Host interface to bind to"),
    port: int = typer.Option(8000, help="Port to bind to"),
):
    """Start the local Web Dashboard server."""
    from devboss.server import run_server
    console.print(f"[green]Starting Devboss Dashboard on http://{host}:{port}[/green]")
    run_server(host, port)


@app.command()
def status(
    repo: Path = typer.Option(Path("."), help="Path to the repository"),
):
    """Show the status of a repository."""
    config, config_base_dir = _load_cli_config_with_base()
    resolved_repo = _resolve_cli_repo(config, repo)
    console.print(format_project_status(get_project_status(config, resolved_repo, config_base_dir)))


@app.command()
def check(
    repo: Path = typer.Option(Path("."), help="Path to the repository"),
):
    """Run configured checks for a repository without modifying code."""
    config, config_base_dir = _load_cli_config_with_base()
    resolved_repo = _resolve_cli_repo(config, repo)
    console.print(format_project_status(get_project_status(config, resolved_repo, config_base_dir)))
    console.print("")
    console.print(format_project_check(run_project_checks(config.checks, resolved_repo, config.safety.forbidden_commands)))


@app.command()
def review(
    repo: Path = typer.Option(Path("."), help="Path to the repository"),
):
    """Alias for read-only project checks."""
    check(repo=repo)


@memory_app.command("init")
def memory_init():
    """Create the local memory structure."""
    config = _load_cli_config()
    root = init_memory(config.memory, Path.cwd())
    console.print(f"Memory initialized at {root}")


@memory_app.command("show")
def memory_show(
    repo: Path = typer.Option(Path("."), help="Repository path for project memory"),
):
    """Show memory loaded for the current repository."""
    config = _load_cli_config()
    memory = load_relevant_memory(config.memory, repo.resolve(), Path.cwd())
    if memory is None:
        console.print("Memory disabled.")
    else:
        console.print(memory)


@memory_app.command("add")
def memory_add(
    text: str = typer.Argument(..., help="Memory note to add"),
    project: bool = typer.Option(False, "--project", help="Add to project memory for the current repo"),
    decisions: bool = typer.Option(False, "--decisions", help="Add to decisions.md"),
    repo: Path = typer.Option(Path("."), help="Repository path for project memory"),
):
    """Add a manual memory note."""
    if project and decisions:
        raise typer.BadParameter("Use either --project or --decisions, not both.")

    config = _load_cli_config()
    path = append_memory_note(
        config.memory,
        Path.cwd(),
        text,
        repo=repo.resolve(),
        project=project,
        decisions=decisions,
    )
    console.print(f"Memory note added to {path}")


app.add_typer(memory_app, name="memory")


if __name__ == "__main__":
    app()
