"""Deterministic routing and extractive answers over the same policy and tool data as chat."""

import re

from app.llm.router import LLMCallResult

DOMAINS = {
    "hr": r"leaves?|paternity|maternity|sick|wfh|wfa|remote|hybrid|vacation|holidays?|insurance|referrals?|benefits?|stipend|hr|pto|onboarding|work from home",
    "it": r"vpn|tickets?|p[1-4]|laptop|service status|outage|jira|gitlab|sso|wi-?fi|access|password|incidents?|security|sla|helpdesk|it support",
    "finance": r"expenses?|reimburse\w*|dinner|meals?|receipts?|flight|cab|uber|inr|rs|claims?|finance|budget|payout|offsite|voucher|certification",
}


def routes(query: str) -> list[str]:
    return [
        name
        for name, pattern in DOMAINS.items()
        if re.search(rf"\b(?:{pattern})\b", query, re.I) or (name == "finance" and "₹" in query)
    ] or ["general"]


def result(text: str) -> LLMCallResult:
    return LLMCallResult(text, "local", "extractive", 0, 0, 0.0)


def search_terms(query: str) -> str:
    """Remove conversational filler and redaction labels before lexical retrieval."""
    query = re.sub(r"\[REDACTED_\w+\]", "", query)
    stop = set(
        "how when many which what where why the and my our for are with per from have this that do i is a an to of in on can "
        "check me please policy days employee about submit approval company does your".split()
    )
    words = [word for word in re.findall(r"[a-z0-9]+", query.lower()) if word not in stop]
    if "wfh" in words or "work from home" in query.lower():
        words.extend(["hybrid", "attendance"])
    return " ".join(words)


def excerpts(query: str, docs: list[dict]) -> str:
    """Prefer distinct policy sections and keep short lists with their conditions."""
    terms = {word.rstrip("s") for word in search_terms(query).split()}
    matches = []
    for doc in docs:
        body = doc["content"].partition("\n")[2]
        passages = [body] if len(body) <= 350 else body.splitlines()
        candidates = []
        for line in passages:
            words = {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", line.lower())}
            overlap = len(words & terms)
            if overlap and not line.endswith(":"):
                candidates.append((overlap, line.strip(), doc["citation"]))
        if candidates:
            matches.append(max(candidates, key=lambda item: item[0]))
    best = sorted(matches, key=lambda item: -item[0])[:2]
    return "\n\n".join(f"{line.removeprefix('- ')} {tag}" for _, line, tag in best)


def answer(query, docs, facts):
    wants_policy = re.search(
        r"\b(policy|sla|limit|rules?|wfh|hybrid|stipend|carry|how|why|when|what)\b", query, re.I
    )
    evidence = excerpts(query, docs) if wants_policy or not facts else ""
    sections = [*facts, evidence]
    return result(
        "\n\n".join(filter(None, sections))
        or (
            "I couldn't match this to a policy. Try asking about hybrid work, VPN status or client meal limits."
        )
    )


def leave_facts(query, balance, proposal):
    facts = []
    if balance.get("found") and re.search(r"\b(leaves?|balance|sick|paternity|pto)\b", query, re.I):
        buckets = ("privilege", "sick", "paternity", "casual")
        facts.append(
            "**Your available days**\n"
            + " · ".join(f"{name.title()} **{balance[name + '_leave']}**" for name in buckets)
        )
    if proposal and proposal["action_type"] == "HR_LEAVE_SUBMIT":
        facts.append(proposal["title"] + f" starting {proposal['start_date']} requires manager approval.")
    return facts


def it_facts(services, created, tickets, query):
    facts = []
    if created:
        facts.append(
            f"Opened **{created['ticket_id']}** · {created['priority']} · {created['assigned_team']}"
        )
    elif "ticket" in query.lower():
        facts.append(
            "**Your recent tickets**\n"
            + (
                "\n".join(f"- {t['ticket_id']} · {t['status']} · {t['summary']}" for t in tickets[:3])
                or "None yet."
            )
        )
    for svc in services:
        facts.append(f"**{svc['name']}** · {svc['status']} · {svc['latency_ms']} ms\n{svc['incident_note']}")
    return facts
