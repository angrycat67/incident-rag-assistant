"""Read relative event times from copied console output and hand-written timelines."""

import re

from app.schemas import TimelineEvent


_TIME = re.compile(
    r"^\s*(?:[-*]\s+)?\[?(?P<time>\+?(?:\d{1,2}:\d{2}(?::\d{2})?|"
    r"(?=\d+[hms])(?:\d+h)?(?:\d+m)?(?:\d+s)?))\]?(?=[\s|,])"
)
_SERVICE = re.compile(
    r"\b(?:gateway-api|checkout-api|auth-service|redis-session|payment-worker|postgres-orders)\b",
    re.I,
)


def _seconds(value: str) -> int:
    value = value.lstrip("+")
    if ":" in value:
        result = 0
        for part in value.split(":"):
            result = result * 60 + int(part)
        return result
    return sum(int(n) * {"h": 3600, "m": 60, "s": 1}[unit] for n, unit in re.findall(r"(\d+)([hms])", value))


def parse_timeline(text: str, default_service: str) -> list[TimelineEvent]:
    events = []
    for line in text.splitlines():
        time = _TIME.match(line)
        if not time:
            continue
        rest = line[time.end():].strip(" \t[]|,")
        named = _SERVICE.search(rest)
        service = named.group().lower() if named else default_service
        rest = re.sub(r"(?:service=)?\b" + re.escape(service) + r"\b", "", rest, count=1, flags=re.I)
        signature = rest.strip(" \t[]|,:-")
        signature = re.sub(r"^(?:signature|event|message)\s*[:=]\s*", "", signature, flags=re.I)
        if signature:
            events.append(TimelineEvent(delta_t_sec=_seconds(time["time"]), service=service, signature=signature[:500]))
    return sorted(events, key=lambda event: event.delta_t_sec)
