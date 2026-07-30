import litellm
import json
from typing import Optional, Dict, Any

from devboss.config import DevbossConfig
from devboss.models import ReviewResult

def generate_text(prompt: str, model: str, temperature: float = 0.0) -> str:
    """Helper to generate plain text with litellm."""
    try:
        response = litellm.completion(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature
        )
        return response.choices[0].message.content
    except Exception as e:
        raise RuntimeError(f"LLM request failed: {e}")

def _candidate_json_objects(text: str):
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            data, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            yield data

def generate_review(prompt: str, model: str, source: str = "LLM") -> ReviewResult:
    """Helper to generate and parse a review using litellm."""
    try:
        response = litellm.completion(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0
        )
        text = response.choices[0].message.content
    except Exception as e:
        return ReviewResult(
            verdict="BLOCKED",
            summary=f"{source} request failed. Error: {e}",
            risk_level="HIGH",
            changed_files_assessment="Unknown",
            test_assessment="Unknown",
            should_continue=False,
            review_unavailable=True,
            reviewer=model,
        )

    last_error = None
    saw_json = False
    for data in _candidate_json_objects(text):
        saw_json = True
        try:
            res = ReviewResult(**data)
            res.reviewer = model
            return res
        except Exception as e:
            last_error = e
            continue

    return ReviewResult(
        verdict="BLOCKED",
        summary=f"Invalid JSON format from {model}: {last_error}" if saw_json else f"Failed to parse JSON from {model} output.",
        risk_level="HIGH",
        changed_files_assessment="",
        test_assessment="",
        should_continue=False,
        review_unavailable=True,
        failure_kind="invalid_output",
        reviewer=model,
    )
