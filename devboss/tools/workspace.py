import os
import re
import subprocess
from pathlib import Path
from typing import List, Dict

from devboss.config import WorkspaceConfig

class WorkspacePathError(Exception):
    pass

def resolve_workspace_path(root: Path, candidate: Path) -> Path:
    """
    Risolve il path 'candidate' rispetto a 'root'.
    Solleva WorkspacePathError se il candidate tenta di uscire dalla root
    (es. path traversal '..', symlink furbi, o path assoluti fuori root).
    """
    root_resolved = root.expanduser().resolve()
    candidate_resolved = candidate.expanduser().resolve()
    
    try:
        # Fallback sicuro compatibile con Python < 3.9
        candidate_resolved.relative_to(root_resolved)
    except ValueError:
        raise WorkspacePathError(f"Il path '{candidate}' è fuori dalla workspace root ('{root}')")
        
    return candidate_resolved

def list_projects(config: WorkspaceConfig) -> List[Dict]:
    if not config.root_dir:
        return []
        
    root = Path(config.root_dir).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return []
        
    projects = []
    
    def scan(current_dir: Path, current_depth: int):
        if current_depth > config.project_scan_depth:
            return
            
        try:
            for item in current_dir.iterdir():
                if not item.is_dir():
                    continue
                if item.name in config.ignore_dirs:
                    continue
                    
                is_git = (item / ".git").is_dir()
                projects.append({
                    "name": item.name,
                    "path": item,
                    "is_git": is_git
                })
                
                scan(item, current_depth + 1)
        except PermissionError:
            pass

    scan(root, 1)
    projects.sort(key=lambda x: x["name"])
    return projects

def create_new_project(config: WorkspaceConfig, name: str) -> Path:
    if not config.root_dir:
        raise ValueError("Workspace root_dir non è configurato.")
        
    root = Path(config.root_dir).expanduser().resolve()
    
    # Sanitizzazione nome
    safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '', name)
    if not safe_name:
        raise WorkspacePathError("Il nome progetto non è valido o è vuoto.")
        
    project_path = root / safe_name
    
    # Evitiamo collisioni
    if project_path.exists():
        raise WorkspacePathError(f"Il progetto '{safe_name}' esiste già in '{root}'.")
        
    project_path.mkdir(parents=True, exist_ok=False)
    
    if config.require_git_repo:
        subprocess.run(["git", "init"], cwd=project_path, check=True, capture_output=True)
        readme = project_path / "README.md"
        readme.write_text(f"# {safe_name}\n\nProject created by Devboss.\n", encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=project_path, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "Initial project"], cwd=project_path, check=True, capture_output=True)
        
    return project_path
