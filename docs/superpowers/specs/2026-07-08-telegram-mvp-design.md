# Devboss Telegram MVP Design

## Goal

A developer can write to a Telegram bot from a phone while the workstation is on, and Devboss runs locally on the configured workspace.

## Approach

Use Telegram long polling from the local CLI. Devboss starts with `devboss telegram`, reads updates from Telegram, and executes approved tasks on the local machine. No public webhook, no exposed local port, no HTTPS tunnel.

## Scope

- Start Telegram bot from CLI.
- Read token from `DEVBOSS_TELEGRAM_BOT_TOKEN` or configured env var.
- Restrict access with `allowed_chat_ids`; if empty, authorize only the first chat during the process lifetime.
- Support `/projects`, `/run <task>`, project selection, `/approve`, `/cancel`, `/status`, and `/report`.
- Require approval before starting a run.
- Run only inside `workspace.root_dir`.
- Keep artifacts and memory outside the repo by default.

## Out Of Scope

- Webhook hosting.
- Public server deployment.
- Telegram dashboard.
- Multiple concurrent runs.
- Automatic `.gitignore` edits.

## Safety

The bot never runs a task immediately unless approval is explicitly disabled in config. The default flow requires selecting a project and sending `/approve`. Workspace path resolution prevents running outside the configured workspace. Tokens are read from environment variables and must not be printed.

## Verification

Tests should cover CLI startup wiring, missing token behavior, authorization, pending run approval, cancellation, project selection, and that Telegram calls `run_task` with the selected repo and loaded config.
