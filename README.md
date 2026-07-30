<p align="center">
  <img src="./docs/readme/hero.svg" alt="BotBoss — local multi-agent development orchestration" width="100%">
</p>

<p align="center">
  Turn one development task into a supervised multi-agent run — planned, implemented, tested, reviewed, and observable from your terminal, browser, or phone.
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="https://fastapi.tiangolo.com/"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-dashboard-009688?logo=fastapi&logoColor=white"></a>
  <a href="https://core.telegram.org/bots/api"><img alt="Telegram" src="https://img.shields.io/badge/Telegram-control-26A5E4?logo=telegram&logoColor=white"></a>
  <a href="https://www.docker.com/"><img alt="Docker" src="https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white"></a>
</p>

## Your coding agents need a control plane

BotBoss — internally still exposed through the `devboss` CLI — is a local orchestrator for AI-assisted software development. It coordinates specialized agents, gives them constrained tools, records what happened, and keeps a human approval boundary around consequential work.

It is designed for developers who want more than a single opaque prompt: a visible workflow with planning, implementation, review, testing, memory, and safety controls.

### One task, a complete delivery loop

- **Planner agent** breaks broad goals into smaller, inspectable steps.
- **ReAct implementer** explores the repository and iterates with real file and shell tools.
- **Reviewer and tester agents** challenge the implementation and request corrections.
- **Configurable model routing** supports local Ollama models and external LLM providers through LiteLLM.
- **Long-term memory and RAG** recover useful project context and repeated lessons.
- **Live web dashboard** streams terminal activity and exposes project controls.
- **Telegram control surface** lets you approve, monitor, inspect, and stop runs from a phone.
- **Artifacts and reports** preserve prompts, checks, diffs, reviews, and outcomes.

## Orchestration model

```mermaid
flowchart LR
    USER["Task"] --> PLAN["Planner"]
    PLAN --> APPROVAL{"Human approval"}
    APPROVAL -->|Approved| IMPL["ReAct implementer"]
    IMPL --> CHECKS["Project checks"]
    CHECKS --> REVIEW["Reviewer"]
    REVIEW -->|Fix required| IMPL
    REVIEW -->|Accepted| REPORT["Report + artifacts"]
    MEMORY[("Memory + lessons")] --> PLAN
    MEMORY --> IMPL
    REPORT --> MEMORY
```

## Control it your way

| Surface | Best for |
|---|---|
| CLI | Direct local runs and diagnostics |
| Web dashboard | Project selection, live output, and visual supervision |
| Telegram bot | Remote approval, status, diffs, reports, and emergency stop |

## Install

```powershell
git clone https://github.com/ChronoSLM/BotBoss.git
cd BotBoss
python -m pip install -e .
devboss version
devboss doctor
```

Copy `config.example.yaml` to `config.yaml` and customize only the local copy.

```yaml
workspace:
  root_dir: "C:/path/to/your/workspace"
  allow_create_project: true

llm:
  enabled: true
  use_local_agent: true
  planner_model: "gpt-4o"

checks:
  commands:
    - "npm run lint"
    - "npm run build"
```

## Run from the CLI

```powershell
devboss run "fix the login flow" --repo C:\path\to\workspace\MyRepo
devboss status --repo C:\path\to\workspace\MyRepo
devboss check --repo C:\path\to\workspace\MyRepo
```

## Launch the web dashboard

```powershell
python -m devboss.server
```

Open the local address printed in the console to access the dashboard and live terminal stream.

## Supervise from Telegram

Store the bot token in a local environment variable:

```powershell
$env:DEVBOSS_TELEGRAM_BOT_TOKEN="your-telegram-bot-token"
devboss telegram
```

Recommended configuration:

```yaml
telegram:
  enabled: true
  bot_token_env: "DEVBOSS_TELEGRAM_BOT_TOKEN"
  allowed_chat_ids:
    - 123456789
  allow_first_chat_auth: false
  require_approval_for_run: true
```

Main commands:

```text
/projects       choose a repository
/run <task>     prepare a run
/approve        approve the pending run
/cancel         cancel it
/status         inspect project or run state
/check          execute configured checks
/diff           receive a redacted mini diff
/report         retrieve the latest report
/stop           stop the bot
```

## Safety is part of the product

> [!IMPORTANT]
> BotBoss can modify files and execute configured tools. Use it on dedicated branches, inspect the diff, and keep human approval enabled.

The orchestrator:

- refuses non-Git repositories and dirty working trees;
- creates a dedicated `devboss/<task>` branch;
- protects paths such as `.env`, credentials, secrets, dependencies, and `.git`;
- blocks configured destructive, deployment, and publishing commands;
- sends Codex prompts through stdin instead of command-line arguments;
- redacts sensitive lines before storing reports, memory, or Telegram messages;
- restores normal system power behavior when a Telegram session stops.

## Artifacts and memory

Artifacts and memory live outside project repositories by default:

```yaml
artifacts:
  root_dir: "~/.devboss/artifacts"

memory:
  root_dir: "~/.devboss/memory"
```

## Verification

```powershell
python -m pytest
```

The suite covers orchestration, CLI behavior, Telegram, safety boundaries, memory, learning, Ollama integration, workspace operations, and end-to-end runs with fake agents.

## Project status

BotBoss is an experimental local orchestration platform for supervised development workflows. It is not a substitute for code review, isolated execution, backups, or least-privilege credentials.

If you are building agents that should be observable and accountable, not merely autonomous, star the repository and explore the orchestration layer.
