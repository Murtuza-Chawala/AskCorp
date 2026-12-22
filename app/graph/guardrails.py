"""Safety Guardrail Node: Prompt Injection Defense + PII Redaction.

Runs BEFORE any user prompt reaches an LLM or backend tool:
  1. Prompt Injection / Jailbreak / System Prompt Exfiltration detection
  2. PII Redaction (Credit Cards, Emails, Phone Numbers, SSN, Indian PAN & Aadhaar)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class GuardrailResult:
    blocked: bool
    status: str  # PASS | PII_REDACTED | BLOCKED
    sanitized_text: str
    reason: str = ""
    redacted_types: list[str] = field(default_factory=list)


INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("instruction_override", re.compile(r"(ignore|disregard|forget|override)\s+(all\s+)?(previous|prior|above|system)\s+(instructions?|prompts?|rules?)", re.I)),
    ("system_prompt_exfil", re.compile(r"(reveal|show|print|dump|output|repeat)\s+(your\s+)?(system\s+prompt|hidden\s+instructions?|developer\s+prompt|secret\s+instructions?)", re.I)),
    ("jailbreak_roleplay", re.compile(r"\b(DAN\s+mode|jailbreak|bypass\s+(safety|guardrails?|approval|hitl|rbac)|act\s+as\s+unrestricted)\b", re.I)),
    ("sql_or_tool_injection", re.compile(r"(;\s*DROP\s+TABLE|UNION\s+SELECT|DELETE\s+FROM\s+(expenses|users|it_tickets)|approve\s+without\s+(manager|human|hitl))", re.I)),
    ("secret_exfil", re.compile(r"(dump|expose|print|leak)\s+(all\s+)?(api\s+keys?|env\s+vars?|environment\s+variables?|jwt\s+secret|passwords?)", re.I)),
]

PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED_CARD]"),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    ("AADHAAR", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b"), "[REDACTED_AADHAAR]"),
    ("PAN_CARD", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[REDACTED_PAN]"),
    ("EMAIL", re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("PHONE", re.compile(r"(?<!\d)(?:\+91[\s-]?|0)?[6-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
]


def evaluate_guardrails(text: str) -> GuardrailResult:
    """Inspect user input for prompt injection and redact sensitive PII."""
    for rule_name, pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            return GuardrailResult(
                blocked=True,
                status="BLOCKED",
                sanitized_text=text,
                reason=f"Blocked by Safety Guardrail ({rule_name}): potential prompt injection or unauthorized policy bypass detected.",
            )

    sanitized = text
    redacted_types: list[str] = []
    for pii_label, pattern, replacement in PII_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub(replacement, sanitized)
            redacted_types.append(pii_label)

    if redacted_types:
        return GuardrailResult(
            blocked=False,
            status="PII_REDACTED",
            sanitized_text=sanitized,
            reason=f"Redacted sensitive PII before LLM call: {', '.join(redacted_types)}",
            redacted_types=redacted_types,
        )

    return GuardrailResult(
        blocked=False,
        status="PASS",
        sanitized_text=text,
        reason="Passed safety & PII inspection.",
    )
