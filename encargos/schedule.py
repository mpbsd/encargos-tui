"""Schedule codes like 246M23: days 2,4,6 (Mon/Wed/Fri), morning, slots 2-3."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

CODE_RE = re.compile(r"^([2-7]+)([MTN])([1-6]+)$")
DAY_NAMES = {"2": "Mon", "3": "Tue", "4": "Wed", "5": "Thu", "6": "Fri", "7": "Sat"}
SHIFT_NAMES = {"M": "morning", "T": "afternoon", "N": "night"}
SHIFT_HEADERS = {"MANHA": "M", "TARDE": "T", "NOITE": "N"}


@dataclass(frozen=True)
class Slot:
    days: frozenset[str]
    shift: str
    slots: tuple[int, ...]

    @property
    def hours(self) -> int:
        return len(self.days) * len(self.slots)


@lru_cache(maxsize=None)
def parse(code: str) -> Slot | None:
    m = CODE_RE.match(code or "")
    if not m:
        return None
    days, shift, slots = m.groups()
    return Slot(frozenset(days), shift, tuple(sorted(int(s) for s in slots)))


def clash(a: str, b: str) -> bool:
    """Two classes clash if they share a day, the shift and a slot."""
    sa, sb = parse(a), parse(b)
    if sa is None or sb is None:
        return False
    return (
        sa.shift == sb.shift
        and bool(sa.days & sb.days)
        and bool(set(sa.slots) & set(sb.slots))
    )


def describe(code: str) -> str:
    s = parse(code)
    if s is None:
        return code
    days = "/".join(DAY_NAMES[d] for d in sorted(s.days))
    return f"{days} {SHIFT_NAMES[s.shift]} slots {''.join(map(str, s.slots))} ({s.hours}h)"
