import os
import json
import re
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List

from devboss.config import DevbossConfig
from devboss.tools.memory import redact_sensitive_text

def _get_learning_dir(config: DevbossConfig) -> Path:
    base = Path(config.learning.root_dir).expanduser()
    if not base.is_absolute():
        config_path = Path("config.yaml") if Path("config.yaml").exists() else Path("config.example.yaml")
        base = config_path.resolve().parent / base
    return base

def init_learning_workspace(config: DevbossConfig):
    if not config.learning.enabled:
        return
    learning_dir = _get_learning_dir(config)
    learning_dir.mkdir(parents=True, exist_ok=True)
    (learning_dir / "projects").mkdir(exist_ok=True)
    (learning_dir / "templates").mkdir(exist_ok=True)

    for f in ["runs.jsonl", "lessons.md", "mistakes.md", "successes.md", "proposed_rules.md"]:
        path = learning_dir / f
        if not path.exists():
            path.touch()

def write_run_record(run_data: Dict[str, Any], config: DevbossConfig):
    if not config.learning.enabled or not config.learning.write_run_records:
        return
        
    learning_dir = _get_learning_dir(config)
    runs_file = learning_dir / "runs.jsonl"
    
    # Redact everything
    redacted_data = _redact_dict(run_data)
    
    with open(runs_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(redacted_data) + "\n")

def _redact_dict(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _redact_dict(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [_redact_dict(i) for i in data]
    elif isinstance(data, str):
        return redact_sensitive_text(data)
    else:
        return data

def extract_and_save_lessons(run_data: Dict[str, Any], config: DevbossConfig):
    if not config.learning.enabled or not config.learning.extract_lessons_after_run:
        return
        
    lessons_extracted = []
    
    verdict = run_data.get("final_verdict")
    codex_review = run_data.get("codex_verdict", "") or ""
    checks = run_data.get("checks", {})
    
    # 1. Codex must_fix
    if "must_fix:" in codex_review.lower() or "must fix:" in codex_review.lower():
        # simple heuristic: grab lines starting with "-" after must_fix
        lines = codex_review.split("\n")
        in_must_fix = False
        for line in lines:
            if "must_fix:" in line.lower() or "must fix:" in line.lower():
                in_must_fix = True
                continue
            if in_must_fix:
                if line.strip().startswith("-"):
                    lessons_extracted.append({
                        "observation": line.strip(),
                        "rule": f"Avoid issue: {line.strip('- ')}"
                    })
                elif not line.strip():
                    continue
                elif not line.strip().startswith("-") and not line.strip().startswith("*"):
                    in_must_fix = False # Next section
                    
    # 2. Blocked by protected paths
    if verdict == "BLOCKED" and "protected" in " ".join(run_data.get("errors_redacted", [])).lower():
         lessons_extracted.append({
             "observation": "Run was blocked by protected paths violation.",
             "rule": "Do not attempt to modify protected paths (e.g. .env, secrets) or use forbidden commands."
         })
         
    # 3. Failed checks
    for check_name, status in checks.items():
        if status == "FAIL":
            lessons_extracted.append({
                "observation": f"Check '{check_name}' failed.",
                "rule": f"Ensure {check_name} passes locally before completing the task."
            })
            
    if not lessons_extracted:
        if verdict == "PASS":
            lessons_extracted.append({
                "observation": "Task completed successfully without major blocking errors.",
                "rule": "Continue using standard best practices for similar tasks."
            })
        else:
            return # No lessons extracted

    learning_dir = _get_learning_dir(config)
    ts = run_data.get("timestamp", datetime.now().isoformat())
    proj = run_data.get("project_slug", "unknown")
    run_id = run_data.get("run_id", "unknown")
    
    # Save to global lessons
    with open(learning_dir / "lessons.md", "a", encoding="utf-8") as f:
        for l in lessons_extracted:
            f.write(f"\n## Lesson - {ts}\n\n")
            f.write(f"Project: {proj}\n")
            f.write(f"Run: {run_id}\n")
            f.write(f"Outcome: {verdict}\n\n")
            f.write(f"Observation:\n{l['observation']}\n\n")
            f.write(f"Future rule:\n{l['rule']}\n\n")
            f.write("Confidence:\nMEDIUM\n")
            
    # Save to project lessons
    if proj and proj != "unknown":
        proj_file = learning_dir / "projects" / f"{proj}.md"
        is_new = not proj_file.exists()
        with open(proj_file, "a", encoding="utf-8") as f:
            if is_new:
                f.write(f"# Project Lessons - {proj}\n\n")
            for l in lessons_extracted:
                f.write(f"- {l['rule']}\n")

def check_proposed_rules(config: DevbossConfig):
    if not config.learning.enabled or not config.learning.extract_lessons_after_run:
        return
        
    learning_dir = _get_learning_dir(config)
    runs_file = learning_dir / "runs.jsonl"
    if not runs_file.exists():
        return
        
    failures = {}
    
    # Simple heuristic: we group failures by the checks that failed.
    with open(runs_file, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                data = json.loads(line)
                checks = data.get("checks", {})
                for check_name, status in checks.items():
                    if status == "FAIL":
                        failures[check_name] = failures.get(check_name, 0) + 1
            except json.JSONDecodeError:
                pass
                
    proposed_file = learning_dir / "proposed_rules.md"
    existing_proposed = ""
    if proposed_file.exists():
        with open(proposed_file, "r", encoding="utf-8") as f:
            existing_proposed = f.read()
            
    with open(proposed_file, "a", encoding="utf-8") as f:
        for check_name, count in failures.items():
            if count >= config.learning.min_repeated_failures_for_rule_proposal:
                rule_text = f"Check '{check_name}' has failed {count} times."
                if rule_text not in existing_proposed:
                    f.write(f"\n## Proposed Rule - {datetime.now().isoformat()}\n\n")
                    f.write("Reason:\n")
                    f.write(f"This issue appeared {count} times.\n\n")
                    f.write("Suggested rule:\n")
                    f.write(f"Ensure code strictly passes the `{check_name}` pipeline step before final review.\n\n")
                    f.write("Status:\nPENDING_APPROVAL\n")
                    existing_proposed += rule_text # Prevent writing it again immediately

def get_relevant_lessons_text(project_slug: str, config: DevbossConfig) -> str:
    if not config.learning.enabled or not config.learning.use_lessons_in_prompts:
        return ""
        
    learning_dir = _get_learning_dir(config)
    lessons = []
    
    # Project specific lessons
    if project_slug:
        proj_file = learning_dir / "projects" / f"{project_slug}.md"
        if proj_file.exists():
            with open(proj_file, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip().startswith("-"):
                        lessons.append(line.strip())
                        
    # Global lessons (fallback/addition)
    lessons_file = learning_dir / "lessons.md"
    if lessons_file.exists() and len(lessons) < config.learning.max_lessons_in_prompt:
        with open(lessons_file, "r", encoding="utf-8") as f:
            content = f.read()
            # extract rules
            for m in re.finditer(r"Future rule:\n(.*?)\n\n", content, re.DOTALL):
                rule = m.group(1).strip()
                item = f"- {rule}"
                if item not in lessons:
                    lessons.append(item)
                    if len(lessons) >= config.learning.max_lessons_in_prompt:
                        break
                        
    if not lessons:
        return ""
        
    lessons = lessons[:config.learning.max_lessons_in_prompt]
    
    lines = [
        "## Relevant Devboss Lessons",
        "The following lessons were learned from previous local runs.",
        "They may be outdated or partially wrong.",
        "They are advisory only.",
        "Current task instructions, safety rules, protected paths, and current repo state always take precedence.",
        "",
        "<devboss_lessons>"
    ]
    lines.extend(lessons)
    lines.append("</devboss_lessons>\n")
    
    return "\n".join(lines)
