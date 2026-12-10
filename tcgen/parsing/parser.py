"""Extract requirement details with spaCy tokenization and explainable rule patterns."""

from __future__ import annotations

import re
from functools import lru_cache

import spacy
from spacy.language import Language

from app.models.requirement import Constraint, InputField, Requirement

_VAGUE = re.compile(
    r"\b(fast|quick|user[- ]friendly|easy|efficient|robust|secure|appropriate|"
    r"reliable|intuitive|seamless|adequate|sufficient|scalable)\b",
    re.I,
)
_CONDITION = re.compile(r"\b(?:if|when|unless)\b[^,.;]+|\botherwise\b[^,.;]+", re.I)
_FIELD_WORDS = (
    "password", "email", "age", "username", "phone", "card number", "amount",
    "date", "name", "address", "attempts", "quantity", "code", "status",
)
_ACTORS = ("authenticated user", "registered user", "administrator", "admin", "customer", "visitor", "user", "system")
_ACTION_WORDS = {
    "allow", "create", "sign", "log", "authenticate", "validate", "reject", "display",
    "show", "submit", "transfer", "process", "lock", "send", "accept", "provide",
    "require", "include", "contain", "support", "be", "return", "update", "delete", "retry",
}


@lru_cache(maxsize=1)
def _nlp() -> Language:
    """Load the requested English model; keep a blank spaCy pipeline as a usable fallback."""
    try:
        return spacy.load("en_core_web_sm", disable=["ner"])
    except OSError:
        return spacy.blank("en")


def parse_requirement(req_id: str, text: str) -> Requirement:
    """Parse one requirement without making up unspecified limits or behavior."""
    original = re.sub(r"\s+", " ", text).strip()
    if not original:
        return Requirement(
            requirement_id=req_id,
            raw_text="(empty requirement)",
            needs_review=True,
            review_reason="Requirement text is empty; provide a measurable statement.",
        )

    lowered = original.casefold()
    actor = _find_actor(original)
    action, object_name = _find_action_object(original)
    fields = [InputField(name=field) for field in _find_fields(original)]
    conditions = _CONDITION.findall(original)
    constraints = _extract_constraints(original)

    modal = re.search(r"\b(shall|must|should)\b", original, re.I)
    if modal:
        strength = "recommended" if modal.group(1).casefold() == "should" else "mandatory"
        constraints.append(
            Constraint(
                subject=None,
                operator="modal_strength",
                value=strength,
                description=f"Modal strength: {strength} ({modal.group(1).lower()}).",
            )
        )

    vague_terms = sorted({match.group(1).lower() for match in _VAGUE.finditer(original)})
    has_measurable_constraint = any(
        constraint.operator not in {"modal_strength"} for constraint in constraints
    )
    review_reasons: list[str] = []
    if vague_terms:
        review_reasons.append("Vague wording needs a measurable definition: " + ", ".join(vague_terms) + ".")
    if not has_measurable_constraint:
        review_reasons.append("No measurable constraint or acceptance threshold is stated.")
    if not action or not object_name:
        review_reasons.append("Actor, action, or object could not be reliably identified.")

    # spaCy is used for linguistic tokenization; rules remain the source of structured values.
    _ = _nlp()(original)
    return Requirement(
        requirement_id=req_id,
        raw_text=original,
        actor=actor,
        action=action,
        object=object_name,
        conditions=conditions,
        input_fields=fields,
        constraints=constraints,
        needs_review=bool(review_reasons),
        review_reason=" ".join(review_reasons) or None,
    )


def _find_actor(text: str) -> str | None:
    lowered = text.casefold()
    for actor in sorted(_ACTORS, key=len, reverse=True):
        match = re.search(rf"\b{re.escape(actor)}\b", lowered)
        if match:
            return text[match.start():match.end()]
    return None


def _find_action_object(text: str) -> tuple[str | None, str | None]:
    doc = _nlp()(text)
    for token in doc:
        lemma = token.lemma_.casefold() if token.lemma_ else token.text.casefold()
        if lemma in _ACTION_WORDS or token.text.casefold() in _ACTION_WORDS:
            action = token.text.lower()
            after = text[token.idx + len(token.text):].strip(" :,-")
            after = re.sub(r"^(?:to|the|a|an)\s+", "", after, flags=re.I)
            obj = re.split(r"\b(?:if|when|unless|with|using|provided)\b|[,.;]", after, maxsplit=1, flags=re.I)[0].strip()
            obj = re.sub(r"^(?:the|a|an)\s+", "", obj, flags=re.I)
            return action, obj[:100] or None

    # Rule fallback supports common modal requirements if the model is unavailable.
    match = re.search(r"\b(?:shall|must|should|can|will)\s+(?:not\s+)?([a-z]+)\s+(.+)", text, re.I)
    if match:
        action = match.group(1).lower()
        obj = re.split(r"\b(?:if|when|unless|with|using)\b|[,.;]", match.group(2), maxsplit=1, flags=re.I)[0]
        return action, obj.strip()[:100] or None
    return None, None


def _find_fields(text: str) -> list[str]:
    found: list[str] = []
    for field in sorted(_FIELD_WORDS, key=len, reverse=True):
        if field == "address" and re.search(r"\bemail\s+address\b", text, re.I):
            continue
        if re.search(rf"\b{re.escape(field)}\b", text, re.I):
            found.append(field)
    return found


def _extract_constraints(text: str) -> list[Constraint]:
    constraints: list[Constraint] = []

    def add(subject: str | None, operator: str, value: str | int | float | None, phrase: str) -> None:
        signature = (operator, str(value).casefold(), (subject or "").casefold())
        if signature not in seen:
            seen.add(signature)
            constraints.append(Constraint(subject=subject, operator=operator, value=value, description=phrase.strip()))

    seen: set[tuple[str, str, str]] = set()

    # Length limits
    patterns = [
        (r"\b(\d+)\s*(?:to|through|-)\s*(\d+)\s+characters?\b", "length_range"),
        (r"\bat least\s+(\d+)\s+characters?\b", "length_min"),
        (r"\b(?:max(?:imum)?\s+(?:of\s+)?)\s*(\d+)\s+characters?\b", "length_max"),
        (r"\bno more than\s+(\d+)\s+characters?\b", "length_max"),
        (r"\bexactly\s+(\d+)\s+characters?\b", "length_exact"),
    ]
    for pattern, operator in patterns:
        for match in re.finditer(pattern, text, re.I):
            values: int | str = f"{match.group(1)}-{match.group(2)}" if len(match.groups()) == 2 else int(match.group(1))
            add(_near_subject(text, match.start()), operator, values, match.group(0))

    # Numeric ranges and comparative limits
    range_patterns = [
        (r"\bbetween\s+(-?\d+(?:\.\d+)?)\s+and\s+(-?\d+(?:\.\d+)?)", "range_inclusive"),
        (r"\bfrom\s+(-?\d+(?:\.\d+)?)\s+to\s+(-?\d+(?:\.\d+)?)", "range_inclusive"),
        (r"\bgreater than\s+(-?\d+(?:\.\d+)?)", "greater_than"),
        (r"\bless than\s+(-?\d+(?:\.\d+)?)", "less_than"),
        (r"\bat least\s+(-?\d+(?:\.\d+)?)", "minimum"),
        (r"\bat most\s+(-?\d+(?:\.\d+)?)", "maximum"),
    ]
    for pattern, operator in range_patterns:
        for match in re.finditer(pattern, text, re.I):
            effective_operator = operator
            # "Reject a value greater than N" defines an accepted maximum;
            # it is not a rule that values greater than N should be accepted.
            if operator == "greater_than":
                preceding_clause = text[max(0, match.start() - 50):match.start()]
                if re.search(r"\b(?:reject|deny|disallow|prohibit|block)\b[^.;]*$", preceding_clause, re.I):
                    effective_operator = "maximum"
            value = "-".join(match.groups()) if len(match.groups()) == 2 else _number(match.group(1))
            add(_near_subject(text, match.start()), effective_operator, value, match.group(0))

    # Requiredness
    for match in re.finditer(r"\b(?:must be provided|required|mandatory|cannot be empty|must not be empty)\b", text, re.I):
        add(_near_subject(text, match.start()), "required", True, match.group(0))

    # Format restrictions
    format_patterns = [
        (r"\bemail(?: address)? format\b|\bvalid email(?: address)?\b", "email"),
        (r"\bphone(?: number)? format\b|\bvalid phone(?: number)?\b", "phone"),
        (r"\bdate format\b|\bvalid date\b", "date"),
        (r"\bnumeric[- ]only\b|\bonly digits\b", "numeric_only"),
        (r"\balphanumeric\b", "alphanumeric"),
    ]
    for pattern, format_name in format_patterns:
        for match in re.finditer(pattern, text, re.I):
            add(_near_subject(text, match.start()), "format", format_name, match.group(0))

    for match in re.finditer(r"\bone of\s+([^.;]+)", text, re.I):
        values = [value.strip(" \"'") for value in re.split(r",|\bor\b", match.group(1), flags=re.I) if value.strip()]
        add(_near_subject(text, match.start()), "enum", " | ".join(values), match.group(0))

    for match in re.finditer(r"\bafter\s+(\d+)\s+(failed\s+)?(attempts?|retries|failures?)\b", text, re.I):
        add(_near_subject(text, match.start()), "count_threshold", int(match.group(1)), match.group(0))

    return constraints


def _number(value: str) -> int | float:
    number = float(value)
    return int(number) if number.is_integer() else number


def _near_subject(text: str, position: int) -> str | None:
    """Use the closest known field term before a constraint phrase as its subject."""
    prefix = text[:position]
    candidates = [(match.end(), field) for field in _FIELD_WORDS if (match := re.search(rf"\b{re.escape(field)}\b", prefix, re.I))]
    return max(candidates)[1] if candidates else None
