"""Combinations you chose, and their CSV export."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from . import db, schedule
from .config import Paths
from .prefs import Prefs
from .rank import Combo, rank

SCHEMA = """
CREATE TABLE IF NOT EXISTS choices (
    term      TEXT NOT NULL,
    load      INTEGER NOT NULL,     -- weekly hours it was chosen for
    combo     TEXT NOT NULL,        -- class positions, e.g. '2.5.1,2.12.2'
    chosen_at TEXT,
    PRIMARY KEY (term, combo)
);
"""


def signature(c: Combo) -> str:
    return ",".join(sorted(o.pos for o in c.classes))


def _ensure(con) -> None:
    con.executescript(SCHEMA)


def chosen(con, term: str) -> dict[str, int]:
    """signature -> load, in the order you chose them."""
    _ensure(con)
    return {r["combo"]: r["load"] for r in con.execute(
        "SELECT combo, load FROM choices WHERE term=? ORDER BY chosen_at", (term,))}


def toggle(con, term: str, load: int, c: Combo) -> bool:
    """Choose or un-choose. Returns True if it is now chosen."""
    _ensure(con)
    sig = signature(c)
    with con:
        if con.execute("DELETE FROM choices WHERE term=? AND combo=?", (term, sig)).rowcount:
            return False
        con.execute("INSERT INTO choices VALUES (?,?,?,?)",
                    (term, load, sig, datetime.now().isoformat(timespec="microseconds")))
    return True


def clear(con, term: str) -> None:
    _ensure(con)
    with con:
        con.execute("DELETE FROM choices WHERE term=?", (term,))


def _index(ranking) -> dict[str, Combo]:
    """signature -> combination; the main ranking wins over the "what if" groups."""
    out: dict[str, Combo] = {}
    for c in ranking.all_combos():
        out.setdefault(signature(c), c)
    return out


def resolve(con, p: Paths, term: str, known: dict | None = None
            ) -> list[tuple[Combo | None, int, str]]:
    """Chosen combinations, scored with the current preferences, in the order you
    marked them.

    Each item is (combo, load, signature); combo is None if the classes no
    longer form a valid combination (e.g. you removed one of them).
    """
    picks = chosen(con, term)
    if not picks:
        return []
    offs = db.offerings(con, term)
    prefs = Prefs.load(p.prefs(term), p.rules)
    by_load = {load: _index(r) for load, r in (known or {}).items()}
    out = []
    for sig, load in picks.items():
        if load not in by_load:
            by_load[load] = _index(rank(offs, prefs, load))
        out.append((by_load[load].get(sig), load, sig))
    return out


COLUMNS = ["choice", "score", "weekly_hours", "campus", "discipline", "course",
           "schedule", "days", "shift", "slots", "hours", "class_score"]


def export_csv(con, p: Paths, term: str, path: Path | None = None) -> tuple[Path, int, int]:
    """Write the chosen combinations, one line per class. Returns (path, combos, skipped)."""
    items = resolve(con, p, term)
    path = path or (p.export_dir / f"choices-{term}.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    n = skipped = 0
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for combo, load, _sig in items:
            if combo is None:
                skipped += 1
                continue
            n += 1
            for o, s in zip(combo.classes, combo.class_scores):
                slot = o.slot
                w.writerow([n, combo.score, load, o.campus, o.discipline, o.course,
                            o.schedule,
                            "/".join(schedule.DAY_NAMES[d] for d in sorted(slot.days)),
                            schedule.SHIFT_NAMES[slot.shift],
                            "".join(map(str, slot.slots)), o.hours, s])
    return path, n, skipped
