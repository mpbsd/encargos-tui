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
from .rules import Context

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
    # "what if I had to": (group name, best combinations with at least one matching class)
    groups: list[tuple[str, list[Combo]]] = field(default_factory=list)

    def all_combos(self):
        yield from self.combos
        for _, cs in self.groups:
            yield from cs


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
    out = [(name, b.get(name, 0) if ok else -b.get(name, 0))
           for name, ok in checks.items() if b.get(name, 0)]
    if prefs.rules:
        ctx = Context(classes, {k.lower(): v for k, v in checks.items()})
        for rule in prefs.rules:
            v = rule.value(ctx)
            if v:
                out.append((rule.name, v))
    return out


def _enumerate(cands: list[tuple[Offering, int]], load: int, first: int | None = None):
    """Index tuples of non-clashing classes adding up to load. With first, the lowest
    index must be below it (used to force at least one class of a group)."""
    found: list[tuple[int, ...]] = []
    truncated = False

    def walk(start: int, chosen: list[int], hours: int) -> None:
        nonlocal truncated
        if hours == load:
            found.append(tuple(chosen))
            if len(found) >= MAX_COMBOS:
                truncated = True
            return
        stop = first if (first is not None and not chosen) else len(cands)
        for i in range(start, stop):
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
    return found, truncated


def _combos(cands, found, prefs: Prefs) -> list[Combo]:
    fewest = min((len(f) for f in found), default=0)
    combos, seen = [], set()
    for idx in found:
        picked = sorted((cands[i] for i in idx),
                        key=lambda c: (c[0].slot.shift, min(c[0].slot.days), c[0].slot.slots))
        classes = tuple(c[0] for c in picked)
        # two sections of the same class with the same schedule are the same choice
        sig = tuple((o.campus, o.discipline, o.course, o.schedule) for o in classes)
        if sig in seen:
            continue
        seen.add(sig)
        scores = tuple(c[1] for c in picked)
        combos.append(Combo(classes, scores, _bonuses(classes, prefs, fewest)))
    combos.sort(key=lambda c: (-c.score, len(c.classes), -c.base))
    return combos


def rank(offerings: list[Offering], prefs: Prefs, load: int, groups: bool = True) -> Ranking:
    min_score = prefs.options.get("MIN_CLASS_SCORE", 1)
    cands, left_out, usable = [], [], []
    for o in offerings:
        if not o.use:
            left_out.append((o, None, "marked not to use"))
        elif not o.rankable:
            left_out.append((o, None, "; ".join(o.issues) or "no schedule"))
        else:
            s, _ = prefs.class_score(o)
            if o.hours > load:
                left_out.append((o, s, f"{o.hours}h is more than the load"))
                continue
            usable.append((o, s))
            if s < min_score:
                left_out.append((o, s, f"score below {min_score}"))
            else:
                cands.append((o, s))
    order = lambda c: (-c[1], c[0].pos)  # noqa: E731
    cands.sort(key=order)
    found, truncated = _enumerate(cands, load)
    out = Ranking(_combos(cands, found, prefs), cands, left_out, truncated)

    if groups:
        for g in prefs.groups:
            # "If I had to teach one of these": every matching class may enter, whatever
            # its score; the rest still need the minimum. Matching classes go first and
            # the first class of a combination must be one of them.
            match = sorted((c for c in usable if g.matches(c[0])), key=order)
            if not match:
                out.groups.append((g.name, []))
                continue
            ids = {c[0].pos for c in match}
            gc = match + [c for c in cands if c[0].pos not in ids]
            gfound, gtrunc = _enumerate(gc, load, first=len(match))
            out.truncated |= gtrunc
            out.groups.append((g.name, _combos(gc, gfound, prefs)))
    return out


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
