import subprocess
import time
import shlex
import re
from pathlib import Path
from typing import List, Optional

from devboss.models import AgentResult

class ForbiddenCommandError(Exception):
    pass

def run_command(command: str, cwd: Path, timeout: int = 300, forbidden: List[str] = None, stdin_data: Optional[str] = None) -> AgentResult:
    if forbidden is None:
        forbidden = []
    
    # Normalize command to catch bypasses
    normalized_cmd = re.sub(r'\s+', ' ', command.lower())
    for f in forbidden:
        normalized_f = re.sub(r'\s+', ' ', f.lower())
        if normalized_f in normalized_cmd:
            raise ForbiddenCommandError(f"Forbidden command contains forbidden string: {f}")
            
    start_time = time.time()
    try:
        # Avoid shell=True for security. shlex.split with posix=False handles Windows
        raw_args = shlex.split(command, posix=False)
        args = [arg.strip('"\'') for arg in raw_args]
        
        process = subprocess.run(
            args,
            cwd=cwd,
            shell=False,
            input=stdin_data,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        duration = time.time() - start_time
        return AgentResult(
            stdout=process.stdout,
            stderr=process.stderr,
            exit_code=process.returncode,
            duration_sec=duration
        )
    except subprocess.TimeoutExpired as e:
        duration = time.time() - start_time
        return AgentResult(
            stdout=e.stdout.decode('utf-8') if e.stdout else "",
            stderr=e.stderr.decode('utf-8') if e.stderr else f"Timeout after {timeout}s",
            exit_code=-1,
            duration_sec=duration
        )
    except FileNotFoundError as e:
        duration = time.time() - start_time
        return AgentResult(
            stdout="",
            stderr=f"Command not found: {args[0]} ({e})",
            exit_code=-1,
            duration_sec=duration
        )
