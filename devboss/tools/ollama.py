import json
import urllib.request
import urllib.error
from typing import List, Optional, Dict
from dataclasses import dataclass
from devboss.config import OllamaConfig
from rich.console import Console

console = Console()

@dataclass
class LocalPlannerResult:
    available: bool
    note: Optional[str]
    warning: Optional[str]

def get_available_models(config: OllamaConfig) -> List[str]:
    """Interroga Ollama per ottenere la lista dei modelli scaricati localmente."""
    if not config.enabled:
        return []

    req = urllib.request.Request(f"{config.base_url}/api/tags")
    try:
        with urllib.request.urlopen(req, timeout=config.timeout_seconds) as response:
            result = json.loads(response.read().decode())
            return [m["name"] for m in result.get("models", [])]
    except Exception:
        return []

def check_models_status(config: OllamaConfig) -> List[Dict]:
    """Verifica la disponibilità dei modelli configurati per i ruoli abilitati."""
    available = get_available_models(config)
    status_list = []

    roles_dict = config.roles.model_dump()
    models_dict = config.models.model_dump()

    for role, enabled in roles_dict.items():
        if enabled:
            model_name = models_dict.get(role)
            if role == "planner":
                model_name = config.get_planner_model()

            is_present = model_name in available
            is_cloud = ":cloud" in model_name if model_name else False

            status_list.append({
                "role": role,
                "model": model_name,
                "present": is_present,
                "is_cloud": is_cloud,
                "status": "WARNING" if not is_present or is_cloud else "OK"
            })

    return status_list

def generate_structured_task(task: str, config: OllamaConfig) -> LocalPlannerResult:
    """Uses Ollama to generate a local planner note. Fallbacks gracefully."""
    if not config.enabled or not config.roles.planner:
        return LocalPlannerResult(available=False, note=None, warning=None)

    model_name = config.get_planner_model()
    prompt = f"Analyze the following task and create a short implementation plan:\n\n{task}"
    data = json.dumps({
        "model": model_name,
        "prompt": prompt,
        "stream": False
    }).encode('utf-8')

    req = urllib.request.Request(
        f"{config.base_url}/api/generate",
        data=data,
        headers={'Content-Type': 'application/json'}
    )

    try:
        with urllib.request.urlopen(req, timeout=config.timeout_seconds) as response:
            result = json.loads(response.read().decode())
            return LocalPlannerResult(
                available=True,
                note=result.get("response", "").strip(),
                warning=None
            )
    except Exception as e:
        warning_msg = f"Ollama unavailable or failed ({type(e).__name__}), continuing without local planning."
        console.print(f"[yellow]Warning: {warning_msg}[/yellow]")
        return LocalPlannerResult(
            available=False,
            note=None,
            warning=warning_msg
        )
