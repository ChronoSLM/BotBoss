from dataclasses import dataclass
from typing import Optional, List, Callable
from pathlib import Path
import threading

from devboss.config import DevbossConfig
from devboss.models import ReviewResult
from devboss.tools.llm import generate_text, generate_review
from devboss.tools_engine import execute_tool
import json

@dataclass
class AgentContext:
    config: DevbossConfig
    repo: Path
    task: str
    memory: Optional[str] = None
    diff: str = ""
    checks_output: str = ""
    emit_progress: Optional[Callable[[str], None]] = None
    stream_terminal: Optional[Callable[[str], None]] = None
    cancel_event: Optional[threading.Event] = None

class Agent:
    def __init__(self, name: str, config: DevbossConfig):
        self.name = name
        self.config = config
        
    def act(self, context: AgentContext) -> str:
        raise NotImplementedError()

class ImplementerAgent(Agent):
    def __init__(self, config: DevbossConfig):
        super().__init__("Implementer", config)
        
    def act(self, context: AgentContext) -> str:
        if not self.config.llm.enabled:
            return "Fallback to tool execution for Implementer (not fully implemented in agent mode without LLM config)"

        history = (
            f"Task: {context.task}\n\nContext:\n{context.memory}\n\n"
            f"You are a ReAct agent. You have access to the following tools:\n"
            f"1. read_file (args: path)\n"
            f"2. list_dir (args: path)\n"
            f"3. run_bash (args: command)\n"
            f"4. write_file (args: path, content)\n\n"
            f"To use a tool, output a JSON block like this:\n"
            f"```json\n{{\"thought\": \"Cosa sto facendo ora (breve)\", \"tool\": \"tool_name\", \"args\": {{\"arg1\": \"value\"}}}}\n```\n"
            f"Wait for the tool result to be appended to the history. "
            f"If you are finished investigating and ready to submit the final code/implementation note, output your final text WITHOUT a tool block.\n\n"
            f"--- BEGIN EXECUTION ---\n"
        )
        
        max_iterations = 10
        for i in range(max_iterations):
            if context.cancel_event and context.cancel_event.is_set():
                break
                
            prompt = history + "\nYour next move (Tool call or final response):"
            response = generate_text(prompt, model=self.config.llm.planner_model)
            
            tool_call = None
            try:
                if "```json" in response:
                    json_str = response.split("```json")[1].split("```")[0].strip()
                    tool_call = json.loads(json_str)
            except Exception:
                pass
                
            if tool_call and "tool" in tool_call:
                tool_name = tool_call["tool"]
                args = tool_call.get("args", {})
                
                if context.emit_progress:
                    thought = tool_call.get("thought")
                    if thought:
                        context.emit_progress(f"🧠 {thought}")
                    else:
                        context.emit_progress(f"🛠️ {tool_name} {args}")
                    
                result = execute_tool(tool_name, args, context.repo, on_output_chunk=context.stream_terminal, cancel_event=context.cancel_event)
                
                history += f"\nAgent Output:\n{response}\n"
                history += f"\nTool Result ({tool_name}):\n{result}\n"
            else:
                # No valid tool call found, assume final answer
                return response
                
        return "Reached maximum ReAct iterations. Returning last context."

class ReviewerAgent(Agent):
    def __init__(self, config: DevbossConfig):
        super().__init__("Reviewer", config)
        
    def act(self, context: AgentContext) -> ReviewResult:
        if not context.diff:
            return ReviewResult(
                verdict="PASS",
                summary="No changes to review.",
                good=[],
                must_fix=[],
                bad=[],
                risk_level="LOW",
                changed_files_assessment="None",
                test_assessment="None",
                should_continue=True
            )
            
        prompt = f"Review the following diff for task: {context.task}\n\nDiff:\n{context.diff}\n\nEnsure no security vulnerabilities or architectural violations."
        
        if self.config.llm.enabled:
            return generate_review(prompt, model=self.config.llm.reviewer_model)
        else:
            return ReviewResult(
                verdict="PASS",
                summary="Fallback review passed.",
                good=["Fallback used"],
                must_fix=[],
                bad=[],
                risk_level="LOW",
                changed_files_assessment="None",
                test_assessment="None",
                should_continue=True
            )

class TesterAgent(Agent):
    __test__ = False
    def __init__(self, config: DevbossConfig):
        super().__init__("Tester", config)
        
    def act(self, context: AgentContext) -> str:
        if "FAILED" in context.checks_output or "Exit Code: 1" in context.checks_output:
            prompt = f"The following tests failed for task: {context.task}\n\n{context.checks_output}\n\nSuggest how to fix them."
            if self.config.llm.enabled:
                return generate_text(prompt, model=self.config.llm.reviewer_model)
            else:
                return "Tests failed. Please review the output."
        return "Tests passed."

class PlannerAgent(Agent):
    def __init__(self, config: DevbossConfig):
        super().__init__("Planner", config)
        
    def act(self, context: AgentContext) -> List[str]:
        prompt = (
            f"You are the Planner Agent. The user wants to accomplish the following task:\n\n"
            f"{context.task}\n\n"
            f"Context:\n{context.memory}\n\n"
            f"Break this task down into a sequential list of completely independent sub-tasks that an implementer can execute one by one. "
            f"Return ONLY a JSON array of strings, where each string is a detailed sub-task. "
            f"Do not include markdown blocks, just the JSON array."
        )
        if self.config.llm.enabled:
            response = generate_text(prompt, model=self.config.llm.planner_model)
            try:
                # Basic cleanup in case the LLM returned markdown blocks
                response = response.strip()
                if response.startswith("```json"):
                    response = response[7:]
                if response.endswith("```"):
                    response = response[:-3]
                
                tasks = json.loads(response.strip())
                if isinstance(tasks, list):
                    return tasks
            except json.JSONDecodeError:
                pass
        
        # Fallback if parsing fails or LLM is disabled
        return [context.task]
