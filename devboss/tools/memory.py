import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from devboss.config import MemoryConfig
from devboss.models import ReviewResult
from devboss.tools.redaction import redact_sensitive_text


def resolve_memory_root(config: MemoryConfig, base_dir: Path) -> Path:
    root = Path(config.root_dir).expanduser()
    if not root.is_absolute():
        root = base_dir / root
    return root


def repo_slug(repo: Path) -> str:
    try:
        resolved = repo.resolve()
    except Exception:
        resolved = repo.absolute()

    name = resolved.name
    slug_base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "repo"

    import hashlib
    path_hash = hashlib.sha256(str(resolved).encode('utf-8')).hexdigest()[:8]
    return f"{slug_base}-{path_hash}"


def init_memory(config: MemoryConfig, base_dir: Path) -> Path:
    root = resolve_memory_root(config, base_dir)
    (root / "projects").mkdir(parents=True, exist_ok=True)
    (root / "runs").mkdir(parents=True, exist_ok=True)
    (root / "MEMORY.md").touch(exist_ok=True)
    (root / "decisions.md").touch(exist_ok=True)
    return root


def project_memory_path(config: MemoryConfig, repo: Path, base_dir: Path) -> Path:
    return resolve_memory_root(config, base_dir) / "projects" / f"{repo_slug(repo)}.md"


def _read_text(path: Path, limit: Optional[int], redact: bool) -> str:
    if not path.exists():
        return ""

    text = path.read_text(encoding="utf-8")
    if redact:
        text = redact_sensitive_text(text)
    if limit and len(text) > limit:
        return text[:limit].rstrip() + "\n[truncated]"
    return text.strip()


def _truncate(text: str, limit: int) -> str:
    if limit and len(text) > limit:
        return text[:limit].rstrip() + "\n[truncated]"
    return text


def load_relevant_memory(config: MemoryConfig, repo: Path, base_dir: Path, task: str = "") -> Optional[str]:
    if not config.enabled:
        return None

    root = resolve_memory_root(config, base_dir)
    parts = []
    redact = config.redact_sensitive_content

    if config.load_global_memory:
        global_memory = _read_text(root / "MEMORY.md", None, redact)
        if global_memory:
            parts.append("### Global Memory\n" + global_memory)

        decisions = _read_text(root / "decisions.md", None, redact)
        if decisions:
            parts.append("### Decisions\n" + decisions)

    if config.load_project_memory:
        project_memory = _read_text(
            project_memory_path(config, repo, base_dir),
            config.max_project_memory_chars,
            redact,
        )
        if project_memory:
            parts.append("### Project Memory\n" + project_memory)
            
    if getattr(config, "use_rag", False) and task:
        try:
            # We import here to avoid loading chromadb globally if it's not used
            from devboss.config import DevbossConfig
            from devboss.tools.rag import search_codebase
            
            # Since memory config doesn't have the full DevbossConfig, we'll create a stub 
            # to pass to RAG (or RAG can be updated to not need it)
            temp_config = DevbossConfig()
            
            rag_results = search_codebase(temp_config, repo, task)
            if rag_results:
                parts.append("### Relevant Code Snippets (Semantic Search)\n" + rag_results)
        except ImportError:
            pass # chromadb not installed

    if not parts:
        return "No relevant memory available."

    return _truncate("\n\n".join(parts), config.max_memory_chars)


def append_memory_note(
    config: MemoryConfig,
    base_dir: Path,
    note: str,
    repo: Optional[Path] = None,
    project: bool = False,
    decisions: bool = False,
) -> Path:
    root = init_memory(config, base_dir)
    safe_note = redact_sensitive_text(note) if config.redact_sensitive_content else note

    if project:
        if repo is None:
            repo = base_dir
        path = project_memory_path(config, repo, base_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
    elif decisions:
        path = root / "decisions.md"
    else:
        path = root / "MEMORY.md"

    timestamp = datetime.now().strftime("%Y-%m-%d")
    with open(path, "a", encoding="utf-8") as f:
        if path.stat().st_size:
            f.write("\n")
        f.write(f"- {timestamp}: {safe_note.strip()}\n")
    return path


def _summarize_checks(checks_summary: str) -> str:
    lines = []
    for line in checks_summary.splitlines():
        if line.startswith("Command:") or line.startswith("Exit Code:"):
            lines.append(line)
    return "\n".join(lines) if lines else "No checks recorded."


def _review_lessons(codex_review: Optional[ReviewResult]) -> str:
    if not codex_review:
        return "None recorded."

    lessons = []
    lessons.extend(codex_review.must_fix)
    lessons.extend(codex_review.bad)
    if not lessons and codex_review.summary:
        lessons.append(codex_review.summary)
    return "\n".join(f"- {item}" for item in lessons) if lessons else "None recorded."


def write_run_summary(
    config: MemoryConfig,
    base_dir: Path,
    run_id: str,
    task: str,
    verdict: str,
    summary: str,
    changed_files: list[str],
    checks_summary: str,
    codex_review: Optional[ReviewResult],
) -> Optional[Path]:
    if not config.enabled or not config.write_run_summary:
        return None

    root = init_memory(config, base_dir)
    path = root / "runs" / f"{run_id}.md"
    files = "\n".join(f"- {f}" for f in changed_files) if changed_files else "None"
    content = f"""# Devboss Run {run_id}

## Task
{task}

## Verdict
{verdict}

## Summary
{summary}

## Changed Files
{files}

## Check Status
{_summarize_checks(checks_summary)}

## Lessons Learned
{_review_lessons(codex_review)}
"""
    if config.redact_sensitive_content:
        content = redact_sensitive_text(content)
    path.write_text(content, encoding="utf-8")
    return path
