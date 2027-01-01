"""Conservative request parsing shared by the local and model-backed agents."""

import re
from datetime import date


def is_instruction(query: str) -> bool:
    return not re.search(
        r"\b(?:never|not|don't|don’t|without|avoid|cancel|how|when|what|why|whether|if|should|can i|could i|do i|may i|would i)\b",
        query,
        re.I,
    )


def ticket_requested(query: str) -> bool:
    return is_instruction(query) and bool(
        re.search(
            r"\b(?:raise|create|open|log|submit|file)\s+(?:(?:a|an|new|my|p[1-4]|it|vpn|support)\s+){0,5}(?:ticket|incident)\b",
            query,
            re.I,
        )
    )


def expense_requested(query: str) -> bool:
    return is_instruction(query) and bool(
        re.search(
            r"\b(?:submit|file|reimburse|expense my|log expense|claim(?=\s+(?:my|₹|rs|inr|\d)))\b",
            query,
            re.I,
        )
    )


def amount_inr(query: str) -> float | None:
    # Require a single explicit currency amount. Never interpret dates or ticket IDs as money.
    amounts = re.findall(r"(?:₹|\b(?:rs\.?|inr)\s*)\s*([\d,.]+)", query, re.I)
    if len(amounts) != 1 or len(re.findall(r"₹|\b(?:rs|inr)\b", query, re.I)) != 1:
        return None
    raw = amounts[0].removesuffix(".")
    if not re.fullmatch(
        r"(?:\d{1,9}|\d{1,3}(?:,\d{3}){1,2}|\d{1,2}(?:,\d{2}){1,2},\d{3})(?:\.\d{1,2})?", raw
    ):
        return None
    if re.search(r"\d(?:[a-z]|\s*(?:k|lakh|crore|million|thousand)\b)", query, re.I):
        return None
    return float(raw.replace(",", "")) or None


def expense_category(query: str) -> str | None:
    categories = {
        "Team Offsite": r"offsite|team lunch|working lunch",
        "Client Meals": r"dinner|lunch|meals?|coffee|hospitality",
        "Travel": r"flights?|cab|uber|ola|travel|hotel|taxi",
        "Software / Learning": r"courses?|certifications?|voucher|aws|software|learning|exam",
        "Home Office": r"chair|desk|monitor|headset|home office|ergonomic",
    }
    for category, pattern in categories.items():
        if re.search(rf"\b(?:{pattern})\b", query, re.I):
            return category
    return None


def leave_details(query: str) -> tuple[str, int, str] | None:
    dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", query)
    days = re.findall(r"\b(\d{1,2})\s*(?:working )?days?\b", query, re.I)
    kinds = re.findall(r"\b(sick|casual|paternity|privilege|annual)\b", query.lower())
    if len(dates) != 1 or len(days) != 1 or len(kinds) != 1 or int(days[0]) < 1:
        return None
    try:
        start = date.fromisoformat(dates[0])
    except ValueError:
        return None
    if start < date.today():
        return None
    kind = "Privilege" if kinds[0] == "annual" else kinds[0].title()
    return kind, int(days[0]), dates[0]
