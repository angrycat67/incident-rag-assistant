"""Temporal sequence matching and domain-specific relevance factors."""

from datetime import date, datetime, timezone
import math
import re

from app.schemas import AlignedEvent, TimelineEvent


def cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise ValueError("Embedding dimensions do not match")
    denominator = math.sqrt(sum(x*x for x in left) * sum(x*x for x in right))
    return sum(x*y for x, y in zip(left, right)) / denominator if denominator else 0.0


def age_days(updated: str | date, today: date | None = None) -> int:
    if isinstance(updated, str):
        updated = date.fromisoformat(updated[:10])
    if isinstance(updated, datetime):
        updated = updated.date()
    return max(0, ((today or datetime.now(timezone.utc).date()) - updated).days)


def _event_matches(a: TimelineEvent, b: TimelineEvent) -> bool:
    if a.service != b.service:
        return False
    split = lambda value: set(re.findall(r"[a-z0-9]+", value.lower())) - {"error", "warn", "info", "the", "is"}
    left, right = split(a.signature), split(b.signature)
    return bool(left and right and len(left & right) / min(len(left), len(right)) >= .6)


def align_timeline(current: list[TimelineEvent], historical: list[TimelineEvent]) -> tuple[float, list[AlignedEvent]]:
    # Bounded matrix while retaining events near the start of an incident.
    current, historical = current[:100], historical[:100]
    n, m = len(current), len(historical)
    matrix = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n):
        for j in range(m):
            if _event_matches(current[i], historical[j]):
                matrix[i + 1][j + 1] = matrix[i][j] + 1
            else:
                matrix[i + 1][j + 1] = max(matrix[i][j + 1], matrix[i + 1][j])
    i, j = n, m
    sequence = []
    while i or j:
        if i and j and _event_matches(current[i-1], historical[j-1]):
            sequence.append(AlignedEvent(current=current[i-1], historical=historical[j-1], matched=True))
            i, j = i - 1, j - 1
        elif i and (not j or matrix[i-1][j] >= matrix[i][j-1]):
            sequence.append(AlignedEvent(current=current[i-1], historical=None, matched=False))
            i -= 1
        else:
            sequence.append(AlignedEvent(current=None, historical=historical[j-1], matched=False))
            j -= 1
    return matrix[n][m] / max(n, m, 1), list(reversed(sequence))


def domain_score(relevance: float, days: int, hop: int, timeline: float, embedding: list[float],
                 rejected: list[list[float]], half_life: float) -> float:
    feedback = math.prod(1 - .8 * min(1, max(0, cosine(embedding, other))) for other in rejected)
    topology = 1.0 if hop == 0 else .85 if hop == 1 else .45
    return relevance * (.5 ** (days / half_life)) * topology * (1 + .35 * timeline) * feedback
