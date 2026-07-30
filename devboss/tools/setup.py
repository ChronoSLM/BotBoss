import subprocess
import json
from pathlib import Path
from typing import List

from devboss.config import DevbossConfig
from devboss.tools.llm import generate_text

def generate_setup_commands(task_desc: str, repo: Path, config: DevbossConfig) -> List[str]:
    """Generates bash commands to scaffold a new project if the LLM detects it."""
    if not config.llm.enabled:
        return []
        
    prompt = (
        f"You are the Scaffolding Agent. The user wants to start a task in a project that currently DOES NOT EXIST.\n"
        f"Task description: {task_desc}\n"
        f"Project path: {repo}\n\n"
        f"Based on the task description, determine the commands needed to scaffold or initialize this project.\n"
        f"For example, if they mention 'React app', output 'npx create-react-app .'.\n"
        f"If they mention 'Next.js', output 'npx create-next-app@latest .'.\n"
        f"If it's just a python project, you might output 'poetry init' or similar.\n"
        f"Return ONLY a JSON array of bash commands. If no scaffolding is needed, return an empty array []."
    )
    
    response = generate_text(prompt, model=config.llm.planner_model)
    try:
        response = response.strip()
        if response.startswith("```json"):
            response = response[7:]
        if response.endswith("```"):
            response = response[:-3]
        
        commands = json.loads(response.strip())
        if isinstance(commands, list):
            return commands
    except json.JSONDecodeError:
        pass
        
    return []

def run_scaffolding(task_desc: str, repo: Path, config: DevbossConfig, emit_progress) -> bool:
    """Runs the scaffolding commands and initializes git."""
    emit_progress("Analisi della richiesta di scaffolding...")
    commands = generate_setup_commands(task_desc, repo, config)
    
    if not commands:
        emit_progress("Nessun comando di scaffolding rilevato. Creazione cartella vuota.")
        repo.mkdir(parents=True, exist_ok=True)
        return True
        
    repo.mkdir(parents=True, exist_ok=True)
    
    for cmd in commands:
        emit_progress(f"Esecuzione setup: {cmd}")
        try:
            # Setting shell=True because LLM might return complex commands (e.g. npx create-react-app .)
            res = subprocess.run(cmd, shell=True, cwd=repo, capture_output=True, text=True)
            if res.returncode != 0:
                emit_progress(f"Errore durante lo scaffolding: {res.stderr}")
                return False
        except Exception as e:
            emit_progress(f"Eccezione durante lo scaffolding: {str(e)}")
            return False
            
    # Initialize Git
    emit_progress("Inizializzazione repository Git...")
    subprocess.run(["git", "init"], cwd=repo, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=repo, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit from Devboss scaffolding"], cwd=repo, capture_output=True)
    
    return True
