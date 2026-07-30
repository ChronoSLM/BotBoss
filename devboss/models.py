from pydantic import BaseModel, Field
from typing import List, Optional, Literal
from pathlib import Path

class TaskRequest(BaseModel):
    task: str
    repo: Path
    max_cycles: int

class AgentResult(BaseModel):
    stdout: str
    stderr: str
    exit_code: int
    duration_sec: float

class CheckResult(BaseModel):
    command: str
    stdout: str
    stderr: str
    exit_code: int

class ReviewResult(BaseModel):
    verdict: Literal["PASS", "FIX_REQUIRED", "BLOCKED"]
    summary: str
    reviewer: str = "codex"
    good: List[str] = Field(default_factory=list)
    bad: List[str] = Field(default_factory=list)
    must_fix: List[str] = Field(default_factory=list)
    nice_to_have: List[str] = Field(default_factory=list)
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    changed_files_assessment: str
    test_assessment: str
    should_continue: bool
    review_unavailable: bool = False
    failure_kind: Optional[str] = None

class RunState(BaseModel):
    run_id: str
    task: str
    repo_path: str
    branch_name: str
    current_cycle: int = 0
    max_cycles: int
    history: List[dict] = Field(default_factory=list)

class FinalReport(BaseModel):
    run_id: str
    task: str
    verdict: str
    summary: str
    changed_files: List[str]
    checks_summary: str
    codex_review: Optional[ReviewResult] = None
