import os
import subprocess
import threading
from pathlib import Path
from typing import Dict, Any, Callable, Optional

def read_file_tool(args: Dict[str, Any], cwd: Path) -> str:
    path = args.get("path")
    if not path:
        return "Error: missing 'path' argument."
    
    target = cwd / path
    if not target.exists() or not target.is_file():
        return f"Error: File '{path}' does not exist or is not a file."
        
    try:
        return target.read_text(encoding="utf-8")
    except Exception as e:
        return f"Error reading file: {str(e)}"

def write_file_tool(args: Dict[str, Any], cwd: Path) -> str:
    path = args.get("path")
    content = args.get("content")
    if not path or content is None:
        return "Error: missing 'path' or 'content' argument."
        
    target = cwd / path
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Successfully wrote to {path}"
    except Exception as e:
        return f"Error writing file: {str(e)}"

def list_dir_tool(args: Dict[str, Any], cwd: Path) -> str:
    path = args.get("path", ".")
    target = cwd / path
    if not target.exists() or not target.is_dir():
        return f"Error: Directory '{path}' does not exist or is not a directory."
        
    try:
        items = os.listdir(target)
        return "\n".join(sorted(items)) if items else "(Empty directory)"
    except Exception as e:
        return f"Error listing directory: {str(e)}"

def run_bash_tool(
    args: Dict[str, Any], 
    cwd: Path, 
    on_output_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None
) -> str:
    command = args.get("command")
    if not command:
        return "Error: missing 'command' argument."
        
    try:
        process = subprocess.Popen(
            command,
            shell=True,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        
        output_lines = []
        while True:
            if cancel_event and cancel_event.is_set():
                process.terminate()
                return "Error: Process terminated by user cancellation."
            
            line = process.stdout.readline()
            if not line and process.poll() is not None:
                break
            if line:
                if on_output_chunk:
                    on_output_chunk(line)
                output_lines.append(line)
            
        process.stdout.close()
        return_code = process.wait(timeout=30)
        
        output = "".join(output_lines)
        if return_code != 0:
            output += f"\n[Process exited with code {return_code}]"
            
        return output.strip() if output.strip() else "(Command executed successfully with no output)"
    except subprocess.TimeoutExpired:
        process.kill()
        return "Error: Command execution timed out after 30 seconds."
    except Exception as e:
        return f"Error running command: {str(e)}"

# Registry mapping tool names to functions
TOOLS_REGISTRY: Dict[str, Callable[..., str]] = {
    "read_file": read_file_tool,
    "write_file": write_file_tool,
    "list_dir": list_dir_tool,
    "run_bash": run_bash_tool
}

def execute_tool(
    tool_name: str, 
    args: Dict[str, Any], 
    cwd: Path, 
    on_output_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None
) -> str:
    """Executes a tool from the registry."""
    tool_fn = TOOLS_REGISTRY.get(tool_name)
    if not tool_fn:
        return f"Error: Unknown tool '{tool_name}'"
        
    if tool_name == "run_bash":
        return tool_fn(args, cwd, on_output_chunk, cancel_event)
    else:
        return tool_fn(args, cwd)
