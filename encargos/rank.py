"""Build and rank teaching-load combinations.

A combination is a set of classes, none clashing, whose weekly hours add up
to the load. Its score is the sum of the class scores plus the bonuses from
the preference file (each added when it holds, subtracted when it doesn't).
Highest score first: that's the one you'll most likely pick.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import schedule
from .db import Offering
from .prefs import Prefs

MAX_COMBOS = 300_000


@dataclass
class Combo:
    classes: tuple[Offering, ...]
    class_scores: tuple[int, ...]
    bonuses: list[tuple[str, int]] = field(default_factory=list)

    @property
    def base(self) -> int:
        return sum(self.class_scores)

    @property
    def score(self) -> int:
        return self.base + sum(v for _, v in self.bonuses)

    @property
    def hours(self) -> int:
        return sum(o.hours for o in self.classes)


@dataclass
class Ranking:
    combos: list[Combo]
    candidates: list[tuple[Offering, int]]
    left_out: list[tuple[Offering, int | None, str]]
    truncated: bool = False


def contiguous(classes) -> bool:
    """Same days and shift for all, and the slots run without gaps or overlap."""
    slots = [o.slot for o in classes]
    if len({(s.days, s.shift) for s in slots}) != 1:
        return False
    used = sorted(x for s in slots for x in s.slots)
    return used == list(range(used[0], used[0] + len(used)))


def _bonuses(classes, prefs: Prefs, fewest: int) -> list[tuple[str, int]]:
    b = prefs.bonus
    checks = {
        "SAME_CAMPUS": len({o.campus for o in classes}) == 1,
        "SAME_DISCIPLINE": len({o.discipline for o in classes}) == 1,
        "CONTIGUOUS": contiguous(classes),
        "FEWEST_CLASSES": len(classes) == fewest,
    }
    return [(name, b.get(name, 0) if ok else -b.get(name, 0))
            for name, ok in checks.items() if b.get(name, 0)]


def rank(offerings: list[Offering], prefs: Prefs, load: int) -> Ranking:
    min_score = prefs.options.get("MIN_CLASS_SCORE", 1)
    cands, left_out = [], []
    for o in offerings:
        if not o.use:
            left_out.append((o, None, "marked not to use"))
        elif not o.rankable:
            left_out.append((o, None, "; ".join(o.issues) or "no schedule"))
        else:
            s, _ = prefs.class_score(o)
            if s < min_score:
                left_out.append((o, s, f"score below {min_score}"))
            elif o.hours > load:
                left_out.append((o, s, f"{o.hours}h is more than the load"))
            else:
                cands.append((o, s))
    cands.sort(key=lambda c: (-c[1], c[0].pos))

    found: list[tuple[int, ...]] = []
    truncated = False

    def walk(start: int, chosen: list[int], hours: int) -> None:
        nonlocal truncated
        if hours == load:
            found.append(tuple(chosen))
            if len(found) >= MAX_COMBOS:
                truncated = True
            return
        for i in range(start, len(cands)):
            if truncated:
                return
            o = cands[i][0]
            if hours + o.hours > load:
                continue
            if any(schedule.clash(o.schedule, cands[j][0].schedule) for j in chosen):
                continue
            chosen.append(i)
            walk(i + 1, chosen, hours + o.hours)
            chosen.pop()

    walk(0, [], 0)
    fewest = min((len(f) for f in found), default=0)
    combos, seen = [], set()
    for idx in found:
        classes = tuple(sorted((cands[i][0] for i in idx),
                               key=lambda o: (o.slot.shift, min(o.slot.days), o.slot.slots)))
        # two sections of the same class with the same schedule are the same choice
        sig = tuple((o.campus, o.discipline, o.course, o.schedule) for o in classes)
        if sig in seen:
            continue
        seen.add(sig)
        scores = tuple(prefs.class_score(o)[0] for o in classes)
        combos.append(Combo(classes, scores, _bonuses(classes, prefs, fewest)))
    combos.sort(key=lambda c: (-c.score, len(c.classes), -c.base))
    return Ranking(combos, cands, left_out, truncated)


def distinct(combos: list[Combo], limit: int | None = None) -> list[Combo]:
    """Best combinations that share no class with a better one (old DRAFT view)."""
    out, used = [], set()
    for c in combos:
        ids = {o.pos for o in c.classes}
        if ids & used:
            continue
        out.append(c)
        used |= ids
        if limit and len(out) >= limit:
            break
    return out
