from pathlib import Path
from typing import Optional

from devboss.models import FinalReport
from devboss.tools.redaction import redact_sensitive_text


STARTUP_MESSAGE = (
    "Devboss e online.\n\n"
    "Posso lavorare sulle repo del tuo workspace da Telegram. "
    "Finche questo processo resta aperto, tengo il PC sveglio.\n\n"
    "Parti da qui:\n"
    "/projects - scegli una repo\n"
    "/run <task> - prepara un lavoro\n"
    "/check - controlla il progetto attivo\n"
    "/diff - mostra le modifiche correnti\n"
    "/status - controlla lo stato\n"
    "/stop - spegne il bot"
)
GREETING_RESPONSE = "Sono qui. Per iniziare usa /projects oppure scrivi /run <task>."
HELP_TEXT = (
    "Devboss lavora sulle repo locali dal telefono.\n\n"
    "Flusso consigliato:\n"
    "1. /projects\n"
    "2. /run <task>\n"
    "3. scegli il numero della repo\n"
    "4. /approve\n\n"
    "Comandi:\n"
    "/projects - mostra i progetti disponibili\n"
    "/run <task> - prepara un task\n"
    "/check - controlla il progetto attivo senza sviluppare\n"
    "/diff - mostra file modificati e mini diff\n"
    "/approve - avvia il task selezionato\n"
    "/cancel - annulla il task in attesa\n"
    "/status - mostra lo stato\n"
    "/report - mostra l'ultimo report\n"
    "/lessons - mostra le lezioni recenti\n"
    "/stop - spegne il bot Telegram"
)
STOP_MESSAGE = "Spengo il bot Telegram. Il PC torna alla gestione energia normale."
STOP_REJECTED_MESSAGE = "Non spengo il bot: Devboss sta lavorando. Usa /status per seguire il run."


def home_text(active_project: Optional[Path]) -> str:
    if active_project:
        return (
            "Devboss e online.\n\n"
            f"Progetto attivo: {active_project.name}\n\n"
            "Azioni disponibili:\n"
            "/status - stato progetto\n"
            "/run <task> - nuovo sviluppo\n"
            "/check - controlla il progetto\n"
            "/diff - modifiche correnti\n"
            "/report - ultimo report\n"
            "/projects - cambia progetto"
        )

    return STARTUP_MESSAGE + "\n\nPrima scegli un progetto attivo."


def main_menu_markup(has_active_project: bool, webapp_url: Optional[str] = None) -> dict:
    if not has_active_project:
        markup = {
            "inline_keyboard": [
                [{"text": "Scegli progetto", "callback_data": "cmd:projects"}],
                [
                    {"text": "Stato", "callback_data": "cmd:status"},
                    {"text": "Doctor", "callback_data": "cmd:doctor"},
                ],
                [
                    {"text": "Stop bot", "callback_data": "cmd:stop"},
                ],
            ]
        }
        if webapp_url:
            markup["inline_keyboard"].insert(0, [{"text": "💻 Apri Live Dashboard", "web_app": {"url": webapp_url}}])
        return markup

    markup = {
        "inline_keyboard": [
            [
                {"text": "Stato progetto", "callback_data": "cmd:status"},
                {"text": "Nuovo task", "callback_data": "cmd:run_help"},
            ],
            [
                {"text": "Fai una domanda", "callback_data": "cmd:ask_help"},
                {"text": "Check progetto", "callback_data": "cmd:check"},
            ],
            [
                {"text": "Diff", "callback_data": "cmd:diff"},
                {"text": "Report", "callback_data": "cmd:report"},
            ],
            [
                {"text": "Cambia progetto", "callback_data": "cmd:change_project"},
                {"text": "Doctor", "callback_data": "cmd:doctor"},
            ],
            [
                {"text": "Stop bot", "callback_data": "cmd:stop"},
            ],
        ]
    }
    
    if webapp_url:
        markup["inline_keyboard"].insert(0, [{"text": "💻 Apri Live Dashboard", "web_app": {"url": webapp_url}}])
        
    return markup


def approval_markup() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "Approva", "callback_data": "cmd:approve"},
                {"text": "Annulla", "callback_data": "cmd:cancel"},
            ],
            [
                {"text": "Stato", "callback_data": "cmd:status"},
            ],
        ]
    }


def project_selection_markup(projects: list[dict]) -> Optional[dict]:
    if len(projects) > 20:
        return None

    rows = []
    for index, project in enumerate(projects, start=1):
        rows.append([{
            "text": f"{index}. {project['name']}",
            "callback_data": f"project:set:{index}",
        }])
    rows.append([{"text": "Annulla", "callback_data": "cmd:cancel"}])
    return {"inline_keyboard": rows}


def check_result_snippet(text: str, limit: int = 240) -> str:
    clean = redact_sensitive_text(text.strip())
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip() + "..."


def message_snippet(text: str, limit: int = 320) -> str:
    clean = redact_sensitive_text((text or "").strip())
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip() + "..."


def run_completion_message(report: FinalReport, report_path: Optional[Path]) -> str:
    lines = [
        "Run completato.",
        f"Verdict: {report.verdict}",
    ]

    summary = message_snippet(report.summary)
    if summary:
        lines.append(f"Summary: {summary}")

    if report.codex_review:
        lines.append(f"Reviewer: {report.codex_review.reviewer}")
        if report.codex_review.must_fix:
            lines.append("Must fix:")
            for item in report.codex_review.must_fix[:3]:
                lines.append(f"- {message_snippet(item, limit=180)}")
            if len(report.codex_review.must_fix) > 3:
                lines.append(f"- ... altri {len(report.codex_review.must_fix) - 3}")

    lines.append("File modificati:")
    if report.changed_files:
        for item in report.changed_files[:3]:
            lines.append(f"- {redact_sensitive_text(item)}")
        if len(report.changed_files) > 3:
            lines.append(f"- ... altri {len(report.changed_files) - 3}")
    else:
        lines.append("- nessuno")

    if report_path:
        lines.append(f"Report: {redact_sensitive_text(str(report_path))}")

    return "\n".join(lines)


def markdown_section(content: str, heading: str) -> str:
    marker = f"## {heading}"
    section_lines = []
    in_section = False

    for line in content.splitlines():
        stripped = line.strip()
        if stripped == marker:
            in_section = True
            continue
        if in_section and stripped.startswith("## "):
            break
        if in_section:
            section_lines.append(line)

    return "\n".join(section_lines).strip()


def report_excerpt_message(report_path: Path, latest_report_summary: Optional[str]) -> str:
    lines = ["Ultimo report:", str(report_path)]

    if not report_path.exists():
        lines.append("")
        lines.append("Report non trovato.")
        if latest_report_summary:
            lines.append(f"Verdict: {latest_report_summary}")
        return message_snippet("\n".join(lines), limit=3500)

    try:
        content = report_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        lines.append("")
        lines.append(f"Report non leggibile: {exc}")
        if latest_report_summary:
            lines.append(f"Verdict: {latest_report_summary}")
        return message_snippet("\n".join(lines), limit=3500)

    for heading, limit in (
        ("Task", 360),
        ("Verdict", 160),
        ("Summary", 520),
        ("Changed Files", 520),
        ("Review", 800),
    ):
        section = markdown_section(content, heading)
        if section:
            lines.append("")
            lines.append(f"{heading}:")
            lines.append(message_snippet(section, limit=limit))

    if len(lines) == 2 and latest_report_summary:
        lines.append("")
        lines.append(f"Verdict: {latest_report_summary}")

    return message_snippet("\n".join(lines), limit=3500)
