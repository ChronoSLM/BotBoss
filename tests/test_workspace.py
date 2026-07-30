import pytest
import os
import shutil
from pathlib import Path

from devboss.config import WorkspaceConfig
from devboss.tools.workspace import (
    resolve_workspace_path,
    list_projects,
    create_new_project,
    WorkspacePathError
)

@pytest.fixture
def workspace_root(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    return root

@pytest.fixture
def ws_config(workspace_root):
    return WorkspaceConfig(
        root_dir=str(workspace_root),
        allow_create_project=True,
        require_git_repo=True,
        project_scan_depth=1
    )

def test_resolve_workspace_path_valid(workspace_root):
    candidate = workspace_root / "my_project"
    candidate.mkdir()
    resolved = resolve_workspace_path(workspace_root, candidate)
    assert resolved == candidate.resolve()

def test_resolve_workspace_path_traversal(workspace_root):
    # Passare un path che cerca di uscire
    candidate = workspace_root / "my_project" / ".." / ".."
    with pytest.raises(WorkspacePathError):
        resolve_workspace_path(workspace_root, candidate)

def test_resolve_workspace_path_absolute_out_of_bounds(workspace_root, tmp_path):
    out_of_bounds = tmp_path / "other_folder"
    out_of_bounds.mkdir()
    with pytest.raises(WorkspacePathError):
        resolve_workspace_path(workspace_root, out_of_bounds)

def test_list_projects(workspace_root, ws_config):
    # Setup some projects
    p1 = workspace_root / "proj_git"
    p1.mkdir()
    (p1 / ".git").mkdir()
    
    p2 = workspace_root / "proj_nogit"
    p2.mkdir()
    
    ignored = workspace_root / "node_modules"
    ignored.mkdir()
    
    file_item = workspace_root / "some_file.txt"
    file_item.write_text("hello")
    
    projects = list_projects(ws_config)
    
    assert len(projects) == 2
    
    # Dovrebbero essere ordinati alfabeticamente
    assert projects[0]["name"] == "proj_git"
    assert projects[0]["is_git"] is True
    
    assert projects[1]["name"] == "proj_nogit"
    assert projects[1]["is_git"] is False

def test_create_new_project_valid(ws_config, workspace_root):
    proj_path = create_new_project(ws_config, "new-test_proj")
    
    assert proj_path.exists()
    assert proj_path.name == "new-test_proj"
    assert (proj_path / ".git").exists()
    assert (proj_path / "README.md").exists()
    
    # Check that git status is clean
    import subprocess
    res = subprocess.run(["git", "status", "--short"], cwd=proj_path, capture_output=True, text=True)
    assert res.stdout.strip() == ""

def test_create_new_project_sanitization(ws_config, workspace_root):
    proj_path = create_new_project(ws_config, "../evil\\project!")
    assert proj_path.name == "evilproject"
    assert proj_path.exists()

def test_create_new_project_collision(ws_config, workspace_root):
    (workspace_root / "testproj").mkdir()
    with pytest.raises(WorkspacePathError, match="esiste già"):
        create_new_project(ws_config, "testproj")

def test_create_new_project_empty_sanitized(ws_config, workspace_root):
    with pytest.raises(WorkspacePathError, match="non è valido"):
        create_new_project(ws_config, "../../")
