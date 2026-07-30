from pydantic import BaseModel, Field
from typing import List, Optional
import yaml
from pathlib import Path

class WorkspaceConfig(BaseModel):
    root_dir: Optional[str] = None
    allow_create_project: bool = True
    require_git_repo: bool = True
    project_scan_depth: int = 1
    ignore_dirs: List[str] = Field(
        default_factory=lambda: [
            "node_modules", ".git", ".devboss", ".venv", "dist", "build"
        ]
    )

class ToolConfig(BaseModel):
    command_template: str
    pass_prompt_via_stdin: bool = False

class OllamaModelsConfig(BaseModel):
    planner: str = "qwen2.5-coder:latest"
    lightweight_review: str = "qwen3-coder:30b"
    fast_summary: str = "llama3:latest"
    vision: str = "qwen2.5vl:7b"
    heavy_coder: str = "qwen3-coder-next:latest"
    lesson_extraction: Optional[str] = None
    heavy_review: Optional[str] = None

class OllamaRolesConfig(BaseModel):
    planner: bool = True
    lightweight_review: bool = True
    lesson_extraction: bool = True
    vision_analysis: bool = False
    heavy_review: bool = False

class OllamaConfig(BaseModel):
    enabled: bool = False
    model: Optional[str] = None
    base_url: str = "http://localhost:11434"
    timeout_seconds: int = 180
    models: OllamaModelsConfig = Field(default_factory=OllamaModelsConfig)
    roles: OllamaRolesConfig = Field(default_factory=OllamaRolesConfig)

    def get_planner_model(self) -> str:
        if self.model and self.models.planner == "qwen2.5-coder:latest":
            return self.model
        return self.models.planner

class ChecksConfig(BaseModel):
    commands: List[str] = Field(default_factory=list)
    continue_on_failure: bool = False

class SafetyConfig(BaseModel):
    max_cycles: int = 2
    max_changed_files: int = 12
    protected_paths: List[str] = Field(
        default_factory=lambda: [
            ".env", ".env.local", ".env.production",
            "secrets", "credentials", "node_modules", ".git"
        ]
    )
    forbidden_commands: List[str] = Field(
        default_factory=lambda: [
            "rm -rf", "git push --force", "git reset --hard",
            "vercel --prod", "firebase deploy", "npm publish"
        ]
    )

class ReportConfig(BaseModel):
    output_format: str = "markdown"

class TelegramConfig(BaseModel):
    enabled: bool = False
    bot_token: Optional[str] = None
    bot_token_env: str = "DEVBOSS_TELEGRAM_BOT_TOKEN"
    allowed_chat_ids: List[int] = Field(default_factory=list)
    allow_first_chat_auth: bool = False
    state_path: str = "~/.devboss/telegram_state.json"
    polling_timeout_seconds: int = 30
    require_approval_for_run: bool = True
    max_task_chars: int = 4000
    webhook_url: Optional[str] = None
    webhook_path: str = "/api/telegram/webhook"
    webapp_url: Optional[str] = None

class GithubConfig(BaseModel):
    enabled: bool = False
    token: Optional[str] = None
    token_env: str = "GITHUB_TOKEN"
    webhook_secret: Optional[str] = None

class ArtifactsConfig(BaseModel):
    root_dir: str = "~/.devboss/artifacts"

class LearningConfig(BaseModel):
    enabled: bool = True
    root_dir: str = "~/.devboss/learning"
    write_run_records: bool = True
    extract_lessons_after_run: bool = True
    use_lessons_in_prompts: bool = True
    require_approval_for_prompt_updates: bool = True
    max_lessons_in_prompt: int = 8
    min_repeated_failures_for_rule_proposal: int = 2

class MemoryConfig(BaseModel):
    enabled: bool = True
    root_dir: str = "~/.devboss/memory"
    load_global_memory: bool = True
    load_project_memory: bool = True
    write_run_summary: bool = True
    max_memory_chars: int = 12000
    max_project_memory_chars: int = 6000
    redact_sensitive_content: bool = True
    use_rag: bool = True

class LLMConfig(BaseModel):
    enabled: bool = False
    planner_model: str = "gpt-4o"
    reviewer_model: str = "claude-3-5-sonnet-20241022"
    voice_transcription_model: str = "whisper-1"

class TDDConfig(BaseModel):
    enabled: bool = False

class DevbossConfig(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    tdd: TDDConfig = Field(default_factory=TDDConfig)
    antigravity: ToolConfig = Field(default_factory=lambda: ToolConfig(command_template="antigravity run --prompt-file {prompt_file}"))
    codex: ToolConfig = Field(default_factory=lambda: ToolConfig(command_template="codex exec --ask-for-approval never --sandbox read-only -", pass_prompt_via_stdin=True))
    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    checks: ChecksConfig = Field(default_factory=ChecksConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    artifacts: ArtifactsConfig = Field(default_factory=ArtifactsConfig)
    report: ReportConfig = Field(default_factory=ReportConfig)
    workspace: WorkspaceConfig = Field(default_factory=WorkspaceConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    github: GithubConfig = Field(default_factory=GithubConfig)
    learning: LearningConfig = Field(default_factory=LearningConfig)

def load_config(path: Path) -> DevbossConfig:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found at {path}")
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if data is None:
        data = {}
    return DevbossConfig(**data)
