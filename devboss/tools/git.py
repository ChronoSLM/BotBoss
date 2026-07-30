import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

def run_git(args: List[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False
    )

def is_git_repo(cwd: Path) -> bool:
    res = run_git(["rev-parse", "--is-inside-work-tree"], cwd)
    return res.returncode == 0

def current_branch(cwd: Path) -> str:
    res = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd)
    return res.stdout.strip()

def create_branch(name: str, cwd: Path) -> bool:
    res = run_git(["checkout", "-b", name], cwd)
    return res.returncode == 0

def sync_with_remote(cwd: Path) -> Tuple[bool, str]:
    """Fetches and attempts to rebase on top of the remote tracking branch."""
    run_git(["fetch"], cwd)
    upstream_check = run_git(["rev-parse", "--abbrev-ref", "@{u}"], cwd)
    if upstream_check.returncode != 0:
        return True, "No upstream tracking branch"
        
    res = run_git(["pull", "--rebase"], cwd)
    if res.returncode != 0:
        run_git(["rebase", "--abort"], cwd)
        return False, res.stderr or res.stdout
    return True, res.stdout

def status_porcelain(cwd: Path) -> str:
    res = run_git(["status", "--porcelain"], cwd)
    return res.stdout

def diff(cwd: Path) -> str:
    res = run_git(["diff", "HEAD"], cwd)
    return res.stdout

def diff_stat(cwd: Path) -> str:
    res = run_git(["diff", "HEAD", "--stat"], cwd)
    return res.stdout

def changed_files(cwd: Path) -> List[str]:
    # NUL-delimited porcelain handles spaces and quoted paths more reliably.
    res = run_git(["status", "--porcelain", "-z"], cwd)
    files = []
    entries = res.stdout.split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        if not entry or len(entry) <= 3:
            i += 1
            continue

        status = entry[:2]
        path = entry[3:]
        if path:
            files.append(path)

        if "R" in status or "C" in status:
            i += 1
            if i < len(entries) and entries[i]:
                files.append(entries[i])

        i += 1
    return list(dict.fromkeys(files))

def _normalize_repo_path(path: str) -> str:
    normalized = str(path).replace("\\", "/").strip().strip('"')
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized.rstrip("/").casefold()

def _normalize_protected_path(cwd: Path, path: str) -> str:
    protected = Path(path)
    if protected.is_absolute():
        try:
            path = str(protected.resolve().relative_to(cwd.resolve()))
        except ValueError:
            path = str(protected)
    return _normalize_repo_path(path)

def has_protected_changes(cwd: Path, protected_paths: List[str], files: Optional[List[str]] = None) -> Tuple[bool, List[str]]:
    if files is None:
        files = changed_files(cwd)

    normalized_protected = [
        p for p in (_normalize_protected_path(cwd, protected) for protected in protected_paths)
        if p
    ]
    violated = []
    for f in files:
        normalized_file = _normalize_repo_path(f)
        for p in normalized_protected:
            if normalized_file == p or normalized_file.startswith(p + "/"):
                violated.append(f)
                break
    return len(violated) > 0, violated
