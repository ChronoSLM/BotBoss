import os
import json
import urllib.request
import urllib.error
import time
import threading
import uuid
import mimetypes
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, Dict

from rich.console import Console

from devboss.config import DevbossConfig
from devboss.orchestrator import run_task, FinalReport
from devboss.tools.doctor import format_doctor_report, run_doctor
from devboss.tools import git
from devboss.tools.artifacts import report_path
from devboss.tools.project_ops import run_project_checks
from devboss.tools.redaction import redact_sensitive_text
from devboss.tools.telegram_messages import (
    GREETING_RESPONSE,
    HELP_TEXT,
    STARTUP_MESSAGE,
    STOP_MESSAGE,
    STOP_REJECTED_MESSAGE,
    approval_markup,
    check_result_snippet,
    home_text,
    main_menu_markup,
    message_snippet,
    project_selection_markup,
    report_excerpt_message,
    run_completion_message,
)
from devboss.tools.telegram_state import TelegramState, load_telegram_state, save_telegram_state
from devboss.tools.workspace import list_projects, resolve_workspace_path

console = Console()

def keep_system_awake():
    if os.name != "nt":
        return

    import ctypes

    es_continuous = 0x80000000
    es_system_required = 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)

def allow_system_sleep():
    if os.name != "nt":
        return

    import ctypes

    es_continuous = 0x80000000
    ctypes.windll.kernel32.SetThreadExecutionState(es_continuous)

@dataclass
class PendingRun:
    task: str
    repo: Optional[Path] = None

@dataclass
class ActiveRun:
    chat_id: int
    task: str
    repo: Path
    started_at: float
    cancel_event: threading.Event
    phase: str = "Avvio run"
    status_message_id: Optional[int] = None

class DevbossTelegramBot:
    def __init__(self, config: DevbossConfig):
        self.config = config
        self.token = self.config.telegram.bot_token or os.environ.get(self.config.telegram.bot_token_env)
        self.offset = 0
        self.pending_runs: Dict[int, PendingRun] = {}
        self.dev_chat_id: Optional[int] = None
        self.is_running = False
        self.should_stop = False
        self.lock = threading.RLock()
        self.active_project: Optional[Path] = None
        self.active_run: Optional[ActiveRun] = None
        self.worker_thread: Optional[threading.Thread] = None
        self.latest_report_path: Optional[Path] = None
        self.latest_report_summary: Optional[str] = None
        self.last_progress_message: Optional[str] = None
        self.last_progress_at: float = 0.0
        self.progress_counter: int = 0
        self._load_state()
        
    def _get_api_url(self, method: str) -> str:
        if not self.token:
            raise ValueError("Telegram bot token not found")
        return f"https://api.telegram.org/bot{self.token}/{method}"

    def _call_api(self, method: str, payload: dict = None) -> dict:
        url = self._get_api_url(method)
        req = urllib.request.Request(url, method="POST" if payload else "GET")
        if payload:
            req.add_header("Content-Type", "application/json")
            data = json.dumps(payload).encode("utf-8")
        else:
            data = None
            
        try:
            with urllib.request.urlopen(req, data=data, timeout=self.config.telegram.polling_timeout_seconds + 5) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError) as e:
            return {"ok": False, "description": str(e)}

    def send_message(self, chat_id: int, text: str, reply_markup: dict = None, parse_mode: str = None) -> Optional[int]:
        payload = {"chat_id": chat_id, "text": text}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if parse_mode:
            payload["parse_mode"] = parse_mode
        res = self._call_api("sendMessage", payload)
        if res.get("ok"):
            return res["result"]["message_id"]
        return None

    def edit_message(self, chat_id: int, message_id: int, text: str, reply_markup: dict = None, parse_mode: str = None) -> bool:
        payload = {"chat_id": chat_id, "message_id": message_id, "text": text}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if parse_mode:
            payload["parse_mode"] = parse_mode
        res = self._call_api("editMessageText", payload)
        return res.get("ok", False)

    def send_document(self, chat_id: int, document_path: Path, caption: Optional[str] = None, reply_markup: dict = None) -> bool:
        if not document_path.exists():
            return False
            
        boundary = uuid.uuid4().hex
        body = []
        
        body.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n")
        if caption:
            body.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n")
        if reply_markup:
            markup_json = json.dumps(reply_markup)
            body.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"reply_markup\"\r\n\r\n{markup_json}\r\n")
            
        filename = document_path.name
        mime = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
        body.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n")
        
        body_bytes = "".join(body).encode('utf-8')
        with open(document_path, 'rb') as f:
            file_bytes = f.read()
            
        footer = f"\r\n--{boundary}--\r\n".encode('utf-8')
        data = body_bytes + file_bytes + footer
        
        url = self._get_api_url("sendDocument")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        
        try:
            with urllib.request.urlopen(req, timeout=self.config.telegram.polling_timeout_seconds + 10) as response:
                res = json.loads(response.read().decode("utf-8"))
                return res.get("ok", False)
        except Exception as e:
            console.print(f"[red]Error uploading document: {e}[/red]")
            return False

    def _send_startup_message(self):
        for chat_id in self.config.telegram.allowed_chat_ids:
            self.send_message(chat_id, self._home_text(), reply_markup=self._main_menu_markup())

    def _home_text(self) -> str:
        with self.lock:
            active_project = self.active_project
        return home_text(active_project)

    def _main_menu_markup(self) -> dict:
        with self.lock:
            has_active_project = self.active_project is not None
        return main_menu_markup(has_active_project, self.config.telegram.webapp_url)

    def _state_path(self) -> Path:
        return Path(self.config.telegram.state_path).expanduser()

    def _load_state(self):
        state = load_telegram_state(self._state_path())
        self.active_project = state.active_project
        self.latest_report_path = state.latest_report_path
        self.latest_report_summary = state.latest_report_summary

    def _save_state(self):
        path = self._state_path()
        try:
            save_telegram_state(
                path,
                TelegramState(
                    active_project=self.active_project,
                    latest_report_path=self.latest_report_path,
                    latest_report_summary=self.latest_report_summary,
                ),
            )
        except OSError as exc:
            console.print(f"[yellow]Could not save Telegram state: {redact_sensitive_text(str(exc))}[/yellow]")

    def _approval_markup(self) -> dict:
        return approval_markup()

    def _project_selection_markup(self, projects: list[dict]) -> Optional[dict]:
        return project_selection_markup(projects)

    def _is_authorized(self, chat_id: int) -> bool:
        if self.config.telegram.allowed_chat_ids:
            return chat_id in self.config.telegram.allowed_chat_ids

        if not self.config.telegram.allow_first_chat_auth:
            console.print(
                "[bold red]Telegram allowed_chat_ids is empty; refusing chat. "
                "Set allowed_chat_ids or enable allow_first_chat_auth only for setup.[/bold red]"
            )
            return False
            
        if self.dev_chat_id is None:
            self.dev_chat_id = chat_id
            console.print(f"\n[bold yellow]Dev mode: add this chat_id to config.allowed_chat_ids to persist authorization: {chat_id}[/bold yellow]\n")
            return True
            
        return chat_id == self.dev_chat_id

    def start_polling(self):
        if not self.token:
            console.print(
                "[bold red]Telegram bot token not found. "
                f"Set telegram.bot_token in local config.yaml or env var: {self.config.telegram.bot_token_env}[/bold red]"
            )
            return

        console.print("[green]Starting Telegram Bot (Long Polling)...[/green]")
        if not self.config.telegram.allowed_chat_ids:
            if self.config.telegram.allow_first_chat_auth:
                console.print("[yellow]Warning: allowed_chat_ids is empty. Will authorize the first chat_id that sends a message.[/yellow]")
            else:
                console.print("[red]Warning: allowed_chat_ids is empty and first-chat setup is disabled. Incoming chats will be refused.[/red]")
        else:
            self._send_startup_message()

        self.should_stop = False
        keep_system_awake()
        try:
            while not self.should_stop:
                payload = {
                    "offset": self.offset,
                    "timeout": self.config.telegram.polling_timeout_seconds
                }
                res = self._call_api("getUpdates", payload)
                
                if res.get("ok"):
                    for update in res.get("result", []):
                        self.offset = update["update_id"] + 1
                        if "message" in update and ("text" in update["message"] or "voice" in update["message"]):
                            self._handle_message(update["message"])
                        elif "callback_query" in update:
                            self._handle_callback_query(update["callback_query"])
                        if self.should_stop:
                            break
                
                if not self.should_stop:
                    time.sleep(1)
        except KeyboardInterrupt:
            console.print("\n[yellow]Stopping Telegram Bot...[/yellow]")
        finally:
            allow_system_sleep()

    def process_update(self, update: dict):
        if "message" in update and ("text" in update["message"] or "voice" in update["message"]):
            self._handle_message(update["message"])
        elif "callback_query" in update:
            self._handle_callback_query(update["callback_query"])

    def _handle_message(self, message: dict):
        chat_id = message["chat"]["id"]

        if not self._is_authorized(chat_id):
            return

        if "voice" in message:
            self._handle_voice(chat_id, message["voice"])
            return

        text = message.get("text", "").strip()

        if not text:
            return

        parts = text.split(maxsplit=1)
        command = parts[0].lower()
        args = parts[1] if len(parts) > 1 else ""

        handler = self._message_command_handlers().get(command)
        if handler:
            handler(chat_id, args)
            return

        if text.isdigit() and chat_id in self.pending_runs and self.pending_runs[chat_id].repo is None:
            self._handle_project_selection(chat_id, int(text))
        elif command.startswith("/"):
            self.send_message(chat_id, "Comando non riconosciuto. Usa /help per vedere cosa posso fare.")
        else:
            self._handle_plain_text(chat_id, text)

    def _handle_voice(self, chat_id: int, voice: dict):
        if not self.config.llm.enabled:
            self.send_message(chat_id, "❌ LLM non configurato (config.llm.enabled=false). Non posso trascrivere l'audio.", reply_markup=self._main_menu_markup())
            return
            
        file_id = voice.get("file_id")
        if not file_id:
            return
            
        res = self._call_api("getFile", {"file_id": file_id})
        if not res.get("ok"):
            self.send_message(chat_id, "❌ Errore nel recupero dell'audio da Telegram.")
            return
            
        file_path = res["result"]["file_path"]
        url = f"https://api.telegram.org/file/bot{self.token}/{file_path}"
        
        temp_dir = Path(self.config.artifacts.root_dir).expanduser() / "temp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        ogg_path = temp_dir / f"{file_id}.ogg"
        
        try:
            msg_id = self.send_message(chat_id, "🎙️ Sto ascoltando...")
            urllib.request.urlretrieve(url, ogg_path)
            
            import litellm
            with open(ogg_path, "rb") as f:
                transcription = litellm.transcription(
                    model=self.config.llm.voice_transcription_model,
                    file=f
                )
            
            task_text = transcription.text
            if not task_text.strip():
                if msg_id:
                    self.edit_message(chat_id, msg_id, "Non ho capito nulla :(")
                else:
                    self.send_message(chat_id, "Non ho capito nulla :(")
                return
                
            msg_text = f"📝 Ho capito questo:\n\n_{task_text}_"
            if msg_id:
                self.edit_message(chat_id, msg_id, msg_text, parse_mode="Markdown")
            else:
                self.send_message(chat_id, msg_text, parse_mode="Markdown")
            
            # Start run flow
            with self.lock:
                active_project = self.active_project
            if not active_project:
                self.send_message(chat_id, "Seleziona prima un progetto con /projects.", reply_markup=self._main_menu_markup())
                return
                
            with self.lock:
                self.pending_runs[chat_id] = PendingRun(task=task_text, repo=active_project)
            
            self.send_message(
                chat_id,
                f"Task preparato su `{active_project.name}`. Approvi l'esecuzione?",
                reply_markup=self._approval_markup(),
                parse_mode="Markdown"
            )
        except Exception as e:
            self.send_message(chat_id, f"❌ Errore trascrizione: {e}")
        finally:
            if ogg_path.exists():
                ogg_path.unlink()

    def _message_command_handlers(self) -> dict:
        no_args = {
            "/start": self._cmd_help,
            "/help": self._cmd_help,
            "/status": self._cmd_status,
            "/projects": self._cmd_projects,
            "/check": self._cmd_check,
            "/diff": self._cmd_diff,
            "/doctor": self._cmd_doctor,
            "/approve": self._cmd_approve,
            "/cancel": self._cmd_cancel,
            "/report": self._cmd_report,
            "/lessons": self._cmd_lessons,
            "/stop": self._cmd_stop,
            "/shutdown": self._cmd_stop,
            "/exit": self._cmd_stop,
        }
        handlers = {command: (lambda chat_id, args, fn=fn: fn(chat_id)) for command, fn in no_args.items()}
        handlers["/run"] = lambda chat_id, args: self._cmd_run(chat_id, args)
        handlers["/ask"] = lambda chat_id, args: self._cmd_ask(chat_id, args)
        return handlers

    def _handle_callback_query(self, callback_query: dict):
        query_id = callback_query.get("id")
        message = callback_query.get("message") or {}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        data = callback_query.get("data", "")

        if chat_id is None:
            return

        if not self._is_authorized(chat_id):
            return

        if query_id:
            self._call_api("answerCallbackQuery", {"callback_query_id": query_id})

        handler = self._callback_handlers().get(data)
        if handler:
            handler(chat_id)
        elif data.startswith("project:set:"):
            try:
                self._handle_project_selection(chat_id, int(data.split(":", 2)[2]))
            except ValueError:
                self.send_message(chat_id, "Selezione progetto non valida.")
        elif data.startswith("project:"):
            try:
                self._handle_project_selection(chat_id, int(data.split(":", 1)[1]))
            except ValueError:
                self.send_message(chat_id, "Selezione progetto non valida.")
        else:
            self.send_message(chat_id, "Azione non riconosciuta. Usa /help.")

    def _callback_handlers(self) -> dict:
        return {
            "cmd:projects": self._cmd_projects,
            "cmd:change_project": self._cmd_projects,
            "cmd:run_help": lambda chat_id: self.send_message(chat_id, "Scrivi il task cosi:\n/run sistema il login"),
            "cmd:ask_help": lambda chat_id: self.send_message(chat_id, "Fai una domanda sul codice cosi:\n/ask come si chiama la funzione di login?"),
            "cmd:status": self._cmd_status,
            "cmd:report": self._cmd_report,
            "cmd:check": self._cmd_check,
            "cmd:diff": self._cmd_diff,
            "cmd:doctor": self._cmd_doctor,
            "cmd:stop": self._cmd_stop,
            "cmd:approve": self._cmd_approve,
            "cmd:cancel": self._cmd_cancel,
        }

    def _handle_plain_text(self, chat_id: int, text: str):
        normalized = text.casefold().strip()
        compact = normalized.strip(" ?!.")

        if compact in {"aiuto", "help"} or "cosa puoi fare" in normalized or "come ti uso" in normalized or "non capisco" in normalized:
            self._cmd_help(chat_id)
            return

        if compact in {"ciao", "buongiorno", "buonasera", "hey", "ehi"} or "ci sei" in normalized or "sei pronto" in normalized:
            self.send_message(chat_id, GREETING_RESPONSE)
            return

        if "come va" in normalized or "status" in normalized or "stato" in normalized:
            self._cmd_status(chat_id)
            return

        if "progett" in normalized or "repo" in normalized:
            self._cmd_projects(chat_id)
            return

        if "report" in normalized:
            self._cmd_report(chat_id)
            return

        with self.lock:
            has_active_project = self.active_project is not None

        if has_active_project:
            self._cmd_run(chat_id, text)
            return

        self.send_message(
            chat_id,
            "Posso trasformarlo in un task.\n\n"
            f"Invia:\n/run {text}\n\n"
            "Prima puoi vedere le repo disponibili con /projects."
        )

    def _cmd_help(self, chat_id: int):
        self.send_message(chat_id, HELP_TEXT, reply_markup=self._main_menu_markup())

    def _cmd_doctor(self, chat_id: int):
        self.send_message(
            chat_id,
            redact_sensitive_text(format_doctor_report(run_doctor(self.config))),
            reply_markup=self._main_menu_markup(),
        )

    def _cmd_stop(self, chat_id: int):
        with self.lock:
            if self.is_running:
                self.send_message(chat_id, STOP_REJECTED_MESSAGE)
                return
            self.should_stop = True
        self.send_message(chat_id, STOP_MESSAGE)

    def _cmd_status(self, chat_id: int):
        with self.lock:
            active_run = self.active_run
            is_running = self.is_running
            has_pending = chat_id in self.pending_runs
            latest_summary = self.latest_report_summary
            active_project = self.active_project

        if is_running and active_run:
            elapsed = int(time.time() - active_run.started_at)
            self.send_message(
                chat_id,
                "Stato: sto lavorando.\n"
                f"Repo: {active_run.repo.name}\n"
                f"Task: {active_run.task}\n"
                f"Fase: {active_run.phase}\n"
                f"Tempo: {elapsed}s",
            )
        elif has_pending:
            self.send_message(chat_id, "Stato: task pronto, in attesa di /approve o /cancel.", reply_markup=self._approval_markup())
        elif active_project:
            self.send_message(chat_id, self._project_status_text(active_project), reply_markup=self._main_menu_markup())
        else:
            status_text = "Nessun progetto attivo.\nScegli un progetto per iniziare."
            if latest_summary:
                status_text += f"\nUltimo run: {latest_summary}"
            self.send_message(chat_id, status_text, reply_markup=self._main_menu_markup())

    def _project_status_text(self, project: Path) -> str:
        lines = ["Devboss e online.", "", f"Progetto attivo: {project.name}", f"Path: {project}"]

        try:
            if not git.is_git_repo(project):
                lines.append("Stato repo: non Git")
                lines.append("Repo: non Git")
                lines.append("Prossimo passo: cambia progetto o sistema la repo.")
                return "\n".join(lines)
        except FileNotFoundError:
            lines.append("Stato repo: path non trovato")
            lines.append("Repo: path non trovato")
            lines.append("Prossimo passo: cambia progetto.")
            return "\n".join(lines)

        branch = git.current_branch(project) or "unknown"
        status = git.status_porcelain(project)
        lines.append(f"Branch: {branch}")

        if status.strip():
            changed = git.changed_files(project)
            lines.append("Stato repo: modifiche presenti")
            lines.append("Repo: modifiche presenti")
            if changed:
                lines.append("File:")
                lines.extend(f"- {item}" for item in changed[:10])
                if len(changed) > 10:
                    lines.append(f"- ... altri {len(changed) - 10}")
            lines.append("Prossimo passo: controlla lo stato dei file prima di avviare un nuovo run.")
        else:
            lines.append("Stato repo: pulita")
            lines.append("Repo: pulita")

        if self.latest_report_summary:
            lines.append(f"Ultimo run: {self.latest_report_summary}")
        else:
            lines.append("Ultimo run: nessuno")
        if self.latest_report_path:
            lines.append(f"Report: {self.latest_report_path}")

        if not status.strip():
            lines.append("Prossimo passo: puoi avviare un nuovo sviluppo o fare un check.")

        return "\n".join(lines)

    def _check_result_snippet(self, text: str, limit: int = 240) -> str:
        return check_result_snippet(text, limit=limit)

    def _message_snippet(self, text: str, limit: int = 320) -> str:
        return message_snippet(text, limit=limit)

    def _run_completion_message(self, report: FinalReport, report_path: Optional[Path]) -> str:
        return run_completion_message(report, report_path)

    def _report_excerpt_message(self, report_path: Path, latest_report_summary: Optional[str]) -> str:
        return report_excerpt_message(report_path, latest_report_summary)

    def _cmd_diff(self, chat_id: int):
        with self.lock:
            active_project = self.active_project

        if active_project is None:
            self.send_message(
                chat_id,
                "Scegli prima un progetto, poi posso mostrarti il diff.\nUsa /projects.",
                reply_markup=self._main_menu_markup(),
            )
            return

        try:
            if not git.is_git_repo(active_project):
                self.send_message(
                    chat_id,
                    f"Diff progetto: {active_project.name}\nRepo: non Git",
                    reply_markup=self._main_menu_markup(),
                )
                return
        except FileNotFoundError:
            self.send_message(
                chat_id,
                f"Diff progetto: {active_project.name}\nRepo: path non trovato",
                reply_markup=self._main_menu_markup(),
            )
            return

        changed = git.changed_files(active_project)
        diff_text = git.diff(active_project)
        lines = [f"Diff progetto: {active_project.name}", f"Path: {active_project}"]

        if not changed and not diff_text.strip():
            lines.append("Nessuna modifica corrente.")
            self.send_message(chat_id, "\n".join(lines), reply_markup=self._main_menu_markup())
            return

        lines.append("File modificati:")
        if changed:
            lines.extend(f"- {redact_sensitive_text(item)}" for item in changed[:12])
            if len(changed) > 12:
                lines.append(f"- ... altri {len(changed) - 12}")
        else:
            lines.append("- nessuno")

        if diff_text.strip():
            lines.append("")
            lines.append("Mini diff:")
            lines.append(self._message_snippet(diff_text, limit=2200))

        self.send_message(chat_id, "\n".join(lines), reply_markup=self._main_menu_markup())

    def _cmd_check(self, chat_id: int):
        with self.lock:
            active_project = self.active_project
            is_running = self.is_running

        if is_running:
            self.send_message(chat_id, "Un run e gia attivo. Usa /status per seguirlo.")
            return

        if active_project is None:
            self.send_message(
                chat_id,
                "Scegli prima un progetto, poi posso fare il check.\nUsa /projects.",
                reply_markup=self._main_menu_markup(),
            )
            return

        try:
            if not git.is_git_repo(active_project):
                self.send_message(chat_id, f"Check progetto: {active_project.name}\nRepo: non Git")
                return
        except FileNotFoundError:
            self.send_message(chat_id, f"Check progetto: {active_project.name}\nRepo: path non trovato")
            return

        branch = git.current_branch(active_project) or "unknown"
        status = git.status_porcelain(active_project)
        changed = git.changed_files(active_project) if status.strip() else []

        lines = [
            f"Check progetto: {active_project.name}",
            f"Path: {active_project}",
            f"Branch: {branch}",
        ]

        if status.strip():
            lines.append("Repo: modifiche presenti")
            if changed:
                lines.append("File:")
                lines.extend(f"- {item}" for item in changed[:10])
                if len(changed) > 10:
                    lines.append(f"- ... altri {len(changed) - 10}")
        else:
            lines.append("Repo: pulita")

        if not self.config.checks.commands:
            lines.extend(["", "Checks: nessun comando configurato", "Risultato: NO_CHECKS"])
            self.send_message(chat_id, "\n".join(lines), reply_markup=self._main_menu_markup())
            return

        check_report = run_project_checks(
            self.config.checks,
            active_project,
            forbidden=self.config.safety.forbidden_commands,
        )
        lines.extend(["", f"Risultato: {check_report.verdict}"])
        if check_report.error:
            lines.append(check_report.error)
            self.send_message(chat_id, "\n".join(lines), reply_markup=self._main_menu_markup())
            return

        lines.append("Checks:")

        for result in check_report.results:
            label = "PASS" if result.exit_code == 0 else "FAIL"
            lines.append(f"- {label} {result.command} (exit {result.exit_code})")
            snippet = self._check_result_snippet(result.stderr or result.stdout)
            if snippet:
                lines.append(f"  {snippet}")

        self.send_message(chat_id, "\n".join(lines), reply_markup=self._main_menu_markup())

    def _cmd_projects(self, chat_id: int):
        if not self.config.workspace.root_dir:
            self.send_message(chat_id, "Workspace non configurato. Imposta workspace.root_dir in config.yaml.")
            return

        projects = list_projects(self.config.workspace)
        lines = [f"Workspace: {self.config.workspace.root_dir}", "", "Progetti:"]
        if not projects:
            self.send_message(chat_id, "\n".join(lines + ["Nessuna repo trovata."]))
            return

        for i, p in enumerate(projects):
            git_status = "git" if p["is_git"] else "no git"
            lines.append(f"[{i+1}] {p['name']} - {git_status}")

        self.send_message(chat_id, "\n".join(lines), reply_markup=self._project_selection_markup(projects))

    def _cmd_run(self, chat_id: int, task: str):
        if not task:
            self.send_message(chat_id, "Scrivi il task dopo il comando.\nEsempio: /run sistema il login")
            return

        if len(task) > self.config.telegram.max_task_chars:
            self.send_message(chat_id, f"Task troppo lungo. Limite: {self.config.telegram.max_task_chars} caratteri.")
            return
            
        with self.lock:
            if self.is_running:
                self.send_message(chat_id, "C'e gia un run in corso. Controlla con /status.")
                return

            if chat_id in self.pending_runs:
                self.send_message(
                    chat_id,
                    "Hai gia un task in attesa. Usa /approve per avviarlo oppure /cancel per annullarlo.",
                    reply_markup=self._approval_markup(),
                )
                return

            self.pending_runs[chat_id] = PendingRun(task=task, repo=self.active_project)
            active_project = self.active_project
        
        if not self.config.telegram.require_approval_for_run:
             # Advanced/Not recommended mode
             self.send_message(chat_id, "Avvio senza approvazione non supportato da Telegram.")
             return
             
        if active_project:
            self._send_pending_summary(chat_id)
            return

        self._cmd_projects(chat_id)
        self.send_message(chat_id, "Scegli il progetto da usare per questo sviluppo.")

    def _cmd_ask(self, chat_id: int, question: str):
        if not question:
            self.send_message(chat_id, "Scrivi la tua domanda dopo il comando.\nEsempio: /ask come si chiama la funzione di login?")
            return

        with self.lock:
            active_project = self.active_project

        if not active_project:
            self.send_message(
                chat_id,
                "Scegli prima un progetto.\nUsa /projects.",
                reply_markup=self._main_menu_markup(),
            )
            return

        self.send_message(chat_id, f"🤔 Ci penso su... (progetto: {active_project.name})")

        def _ask_worker():
            try:
                from devboss.tools import memory
                from devboss.tools import llm
                from pathlib import Path
                
                config_path = Path("config.yaml") if Path("config.yaml").exists() else Path("config.example.yaml")
                memory_root = memory.resolve_memory_root(self.config, config_path.resolve().parent)
                mem = memory.load_relevant_memory(active_project, memory_root)
                
                prompt = (
                    f"Sei Devboss, un assistente AI per sviluppatori. Rispondi alla domanda in modo conciso e in italiano.\n"
                    f"Contesto sul progetto corrente:\n{mem or 'Nessun contesto disponibile.'}\n\n"
                    f"Domanda dell'utente: {question}"
                )
                
                response = llm.generate_text(prompt, model=self.config.llm.planner_model)
                self.send_message(chat_id, response, parse_mode="Markdown", reply_markup=self._main_menu_markup())
            except Exception as e:
                self.send_message(chat_id, f"Errore durante la chat: {str(e)}", reply_markup=self._main_menu_markup())

        threading.Thread(target=_ask_worker, daemon=True).start()

    def _handle_project_selection(self, chat_id: int, choice: int):
        if not self.config.workspace.root_dir:
            return

        with self.lock:
            if self.is_running:
                self.send_message(chat_id, "Non posso cambiare progetto mentre Devboss sta lavorando. Usa /status.")
                return
            pending = self.pending_runs.get(chat_id)
            
        projects = list_projects(self.config.workspace)
        if choice < 1 or choice > len(projects):
            self.send_message(chat_id, "Numero progetto non valido. Usa /projects per rivedere la lista.")
            return
            
        proj = projects[choice - 1]
        repo_path = proj["path"]
        
        if self.config.workspace.require_git_repo and not proj["is_git"]:
            self.send_message(chat_id, "Il progetto scelto non e una repo Git.")
            return
            
        with self.lock:
            self.active_project = repo_path
            if pending is not None:
                self.pending_runs[chat_id].repo = repo_path
            self._save_state()

        if pending is None:
            self.send_message(chat_id, self._project_status_text(repo_path), reply_markup=self._main_menu_markup())
            return

        self._send_pending_summary(chat_id)

    def _send_pending_summary(self, chat_id: int):
        with self.lock:
            pending = self.pending_runs.get(chat_id)

        if pending is None:
            self.send_message(chat_id, "Non c'e nessun task in attesa.", reply_markup=self._main_menu_markup())
            return
        if pending.repo is None:
            self.send_message(chat_id, "Scegli prima il progetto.", reply_markup=self._main_menu_markup())
            return

        summary = (
            "Task:\n"
            f"{pending.task}\n\n"
            "Progetto:\n"
            f"{pending.repo.name}\n\n"
            "Path:\n"
            f"{pending.repo}\n\n"
            "Confermi?\n"
            "/approve oppure /cancel"
        )
        self.send_message(chat_id, summary, reply_markup=self._approval_markup())

    def _cmd_approve(self, chat_id: int):
        with self.lock:
            if chat_id not in self.pending_runs:
                self.send_message(chat_id, "Non c'e nessun task da approvare. Inizia con /run <task>.")
                return

            pending = self.pending_runs[chat_id]
            if pending.repo is None:
                self.send_message(chat_id, "Scegli prima il progetto rispondendo con il numero.")
                return

            if self.is_running:
                self.send_message(chat_id, "C'e gia un run in corso. Controlla con /status.")
                return

            del self.pending_runs[chat_id]
            self.is_running = True
            cancel_event = threading.Event()
            self.active_run = ActiveRun(
                chat_id=chat_id,
                task=pending.task,
                repo=pending.repo,
                started_at=time.time(),
                cancel_event=cancel_event,
            )

            self.worker_thread = threading.Thread(
                target=self._run_task_worker,
                args=(chat_id, pending.task, pending.repo, cancel_event),
                daemon=True,
            )
            self.worker_thread.start()

        self.send_message(chat_id, "Run avviato. Ti aggiorno quando finisce.", reply_markup=self._main_menu_markup())

    def _resolve_report_path(self, repo: Path, run_id: str) -> Path:
        config_path = Path("config.yaml") if Path("config.yaml").exists() else Path("config.example.yaml")
        return report_path(self.config, repo, run_id, config_path.resolve().parent)

    def _set_active_phase(self, chat_id: int, phase: str):
        with self.lock:
            if self.active_run and self.active_run.chat_id == chat_id:
                self.active_run.phase = phase

    def _notify_progress(self, chat_id: int, message: str, force: bool = False):
        text = redact_sensitive_text(message.strip())
        if not text:
            return

        now = time.time()
        with self.lock:
            if not force and text == self.last_progress_message:
                return
            if not force and self.last_progress_at and now - self.last_progress_at < 2:
                return
                
            self.last_progress_message = text
            self.last_progress_at = now
            self.progress_counter += 1

            if self.active_run and self.active_run.chat_id == chat_id:
                self.active_run.phase = text
                
                # ASCII animation
                bars = ["[■□□□□□]", "[■■□□□□]", "[■■■□□□]", "[■■■■□□]", "[■■■■■□]", "[■■■■■■]"]
                bar = bars[self.progress_counter % len(bars)]
                
                # Try to use Markdown for nicer UI
                status_text = f"🔄 *Devboss is working...*\n{bar}\n\nCurrent phase:\n`{text}`"
                
                # Add inline keyboard with Cancel button
                cancel_markup = {
                    "inline_keyboard": [
                        [{"text": "🛑 Annulla Run", "callback_data": "cmd:cancel"}]
                    ]
                }
                
                if self.active_run.status_message_id is None:
                    msg_id = self.send_message(chat_id, status_text, parse_mode="Markdown", reply_markup=cancel_markup)
                    self.active_run.status_message_id = msg_id
                else:
                    self.edit_message(chat_id, self.active_run.status_message_id, status_text, parse_mode="Markdown", reply_markup=cancel_markup)
                return

        self.send_message(chat_id, text)

    def _run_task_worker(self, chat_id: int, task: str, repo: Path, cancel_event: threading.Event):
        def progress_callback(message: str):
            self._notify_progress(chat_id, message)

        try:
            report = run_task(
                task,
                repo,
                config=self.config,
                progress_callback=progress_callback,
                cancel_event=cancel_event,
            )
            report_path = None if report.run_id == "0" else self._resolve_report_path(repo, report.run_id)

            with self.lock:
                self.latest_report_summary = report.verdict
                self.latest_report_path = report_path
                self._save_state()

            if report.verdict == "CANCELLED":
                self.send_message(chat_id, "Run terminato in sicurezza.", reply_markup=self._main_menu_markup())
            else:
                caption = self._run_completion_message(report, report_path)
                if report_path and report_path.exists():
                    self.send_document(chat_id, report_path, caption=caption)
                    self.send_message(chat_id, "Scegli un'azione:", reply_markup=self._main_menu_markup())
                else:
                    self.send_message(chat_id, caption, reply_markup=self._main_menu_markup())
        except Exception as e:
            reason = self._message_snippet(str(e), limit=300)
            hint = "Usa /status per controllare lo stato."
            if self.latest_report_path:
                hint += " Usa /report per l'ultimo report disponibile."
            self.send_message(chat_id, f"Run fallito.\nMotivo: {reason}\n{hint}")
        finally:
            with self.lock:
                self.is_running = False
                self.active_run = None

    def _cmd_cancel(self, chat_id: int):
        with self.lock:
            if chat_id in self.pending_runs:
                del self.pending_runs[chat_id]
                self.send_message(chat_id, "Task annullato.", reply_markup=self._main_menu_markup())
                return

            is_running = self.is_running
            active_run = self.active_run

        if is_running and active_run and active_run.chat_id == chat_id:
            active_run.cancel_event.set()
            self.send_message(chat_id, "🛑 Segnale di stop inviato. Chiusura in corso...")
        else:
            self.send_message(chat_id, "Non c'e nessun task in attesa.", reply_markup=self._main_menu_markup())

    def _cmd_report(self, chat_id: int):
        with self.lock:
            latest_report_path = self.latest_report_path
            latest_report_summary = self.latest_report_summary
            is_running = self.is_running

        if not latest_report_path or not latest_report_path.exists():
            if is_running:
                self.send_message(chat_id, "Il run e in corso. Il report sara disponibile a fine lavoro.")
            else:
                self.send_message(chat_id, "Nessun report disponibile.", reply_markup=self._main_menu_markup())
            return
            
        caption = self._report_excerpt_message(latest_report_path, latest_report_summary)
        self.send_document(chat_id, latest_report_path, caption=caption)
        self.send_message(chat_id, "Scegli un'azione:", reply_markup=self._main_menu_markup())

    def _cmd_lessons(self, chat_id: int):
        from devboss.tools.learning import _get_learning_dir
        learning_dir = _get_learning_dir(self.config)
        
        msg = "*Devboss Lessons*\n\n"
        lessons_file = learning_dir / "lessons.md"
        if lessons_file.exists():
            with open(lessons_file, "r", encoding="utf-8") as f:
                content = f.read()
                # Just take the last 1500 chars roughly to avoid exceeding limits
                if len(content) > 1500:
                    content = "..." + content[-1500:]
                msg += f"Recent Lessons:\n{content}\n"
        else:
            msg += "No lessons learned yet.\n"
            
        proposed_file = learning_dir / "proposed_rules.md"
        if proposed_file.exists():
            with open(proposed_file, "r", encoding="utf-8") as f:
                content = f.read()
                if len(content) > 1000:
                    content = "..." + content[-1000:]
                msg += f"\nProposed Rules:\n{content}\n"
                
        self.send_message(chat_id, msg)
