"""SQLite storage.

The database keeps what the PDF said (raw_cells) and what you corrected by
hand (overrides). The cleaned table `offerings` is rebuilt from those two
plus fixes.toml whenever anything changes, so improving a fix never loses
data and re-importing a PDF never loses your corrections.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import schedule
from .config import Paths
from .normalize import KINDS, Vocabulary, campus_name, clean, split_entry

SCHEMA = """
CREATE TABLE IF NOT EXISTS terms (
    term        TEXT PRIMARY KEY,
    source      TEXT,
    imported_at TEXT
);
CREATE TABLE IF NOT EXISTS raw_cells (
    term   TEXT NOT NULL,
    pos    TEXT NOT NULL,          -- page.row.column in the PDF table
    campus TEXT,                   -- campus header text in effect
    shift  TEXT,                   -- shift header text in effect
    text   TEXT,                   -- 'Cálculo 1A – Engenharia Civil -'
    code   TEXT,                   -- '246M12'
    PRIMARY KEY (term, pos)
);
CREATE TABLE IF NOT EXISTS overrides (
    term       TEXT NOT NULL,
    pos        TEXT NOT NULL,
    campus     TEXT,
    discipline TEXT,
    course     TEXT,
    schedule   TEXT,
    note       TEXT,
    use        INTEGER,            -- 0 = leave this class out
    ok         INTEGER,            -- 1 = you accepted the remaining flags
    PRIMARY KEY (term, pos)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS offerings (
    term       TEXT NOT NULL,
    pos        TEXT NOT NULL,
    campus     TEXT,
    discipline TEXT,
    course     TEXT,
    schedule   TEXT,
    hours      INTEGER,
    note       TEXT,
    use        INTEGER,
    issues     TEXT,
    PRIMARY KEY (term, pos)
);
"""

FIELDS = ("campus", "discipline", "course", "schedule", "note")


@dataclass
class Offering:
    term: str
    pos: str
    campus: str
    discipline: str
    course: str
    schedule: str
    note: str = ""
    use: bool = True
    issues: list[str] = field(default_factory=list)
    raw: str = ""
    accepted: bool = False

    @property
    def flagged(self) -> bool:
        # a class you removed is not waiting for anything
        return self.use and any(i not in ("edited", "accepted") for i in self.issues)

    @property
    def acceptable(self) -> bool:
        """Flagged, but with a guess to accept (not a missing name)."""
        return self.flagged and not any(i.startswith("missing") for i in self.issues)

    @property
    def slot(self):
        return schedule.parse(self.schedule)

    @property
    def hours(self) -> int:
        s = self.slot
        return s.hours if s else 0

    @property
    def rankable(self) -> bool:
        return self.use and self.slot is not None and bool(self.discipline)

    def label(self) -> str:
        return f"{self.discipline} - {self.course} - {self.schedule}"


def connect(p: Paths) -> sqlite3.Connection:
    con = sqlite3.connect(p.db)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(overrides)")}
    if "ok" not in cols:  # database from version 0.1.0
        con.execute("ALTER TABLE overrides ADD COLUMN ok INTEGER")
    return con


def terms(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT term FROM terms ORDER BY term")]


def store_raw(con, term: str, source: str, cells: list[dict]) -> None:
    with con:
        con.execute("DELETE FROM raw_cells WHERE term=?", (term,))
        con.executemany(
            "INSERT INTO raw_cells VALUES (:term,:pos,:campus,:shift,:text,:code)",
            [dict(c, term=term) for c in cells],
        )
        con.execute(
            "INSERT OR REPLACE INTO terms VALUES (?,?,?)",
            (term, source, datetime.now().isoformat(timespec="seconds")),
        )


def vocabulary(con, p: Paths) -> Vocabulary:
    seen = []
    for (text,) in con.execute("SELECT text FROM raw_cells"):
        disc, course, _ = split_entry(clean(text))
        seen += [("DISCIPLINA", disc), ("CURSO", course)]
    for (campus,) in con.execute("SELECT DISTINCT campus FROM raw_cells"):
        seen.append(("CAMPUS", campus_name(campus or "")))
    prefs = sorted(p.prefs_dir.glob("*.toml"), reverse=True)  # newest first
    return Vocabulary.load(p.fixes, prefs, seen)


def _derive(row, vocab: Vocabulary) -> Offering:
    issues = []
    text = vocab.fix_text(clean(row["text"]))
    disc, course, note = split_entry(text)
    campus, ok_c = vocab.resolve("CAMPUS", campus_name(row["campus"] or ""))
    disc, ok_d = vocab.resolve("DISCIPLINA", disc)
    course, ok_k = vocab.resolve("CURSO", course)
    code = clean(row["code"]).replace(" ", "")

    if not disc:
        issues.append("missing discipline")
    elif not ok_d:
        issues.append("unrecognized discipline")
    if not course:
        issues.append("missing course")
    elif not ok_k:
        issues.append("unrecognized course")
    if not campus:
        issues.append("missing campus")
    elif not ok_c:
        issues.append("unrecognized campus")
    slot = schedule.parse(code)
    if not code:
        issues.append("missing schedule")
    elif slot is None:
        issues.append(f"non-standard schedule '{code}'")
    else:
        header = schedule.SHIFT_HEADERS.get(clean(row["shift"]).replace(" ", ""))
        if header and header != slot.shift:
            issues.append(f"schedule shift differs from '{clean(row['shift'])}' header")
    return Offering(row["term"], row["pos"], campus, disc, course, code, note,
                    True, issues, row["text"] or "")


_KIND = {"campus": "CAMPUS", "discipline": "DISCIPLINA", "course": "CURSO"}


def _apply_override(o: Offering, ov, vocab: Vocabulary) -> Offering:
    """Apply your corrections, then check them the same way the PDF text is checked."""
    if ov is None:
        return o
    unknown = []
    for f in FIELDS:
        if ov[f] is not None:
            v = ov[f]
            if f in _KIND:
                v, known = vocab.resolve(_KIND[f], v)
                if v and not known:
                    unknown.append(f"unrecognized {f} (edited)")
            setattr(o, f, v)
    if ov["use"] is not None:
        o.use = bool(ov["use"])
    # issues about a field you filled in are replaced by a fresh check below
    o.issues = [i for i in o.issues if not any(
        ov[f] is not None and f in i for f in ("discipline", "course", "campus", "schedule"))]
    o.issues += unknown
    for f in ("discipline", "course", "campus"):
        if ov[f] is not None and not getattr(o, f):
            o.issues.append(f"missing {f}")
    if ov["schedule"] is not None and schedule.parse(o.schedule) is None:
        o.issues.append(f"non-standard schedule '{o.schedule}'")
    if ov["ok"]:
        # you looked and said it's right; a missing value still can't be ranked
        o.accepted = True
        o.issues = [i for i in o.issues if i.startswith("missing")]
    edited = any(ov[f] is not None for f in FIELDS) or ov["use"] is not None
    o.issues.insert(0, "edited" if edited else "accepted")
    return o


def derived(con, p: Paths, term: str, vocab: Vocabulary | None = None) -> list[Offering]:
    """Offerings as cleaned from the PDF, before your manual edits."""
    vocab = vocab or vocabulary(con, p)
    rows = con.execute(
        "SELECT * FROM raw_cells WHERE term=? ORDER BY pos", (term,)).fetchall()
    return [_derive(r, vocab) for r in rows]


def rebuild(con, p: Paths, term: str | None = None) -> None:
    """Recompute the offerings table (one term, or all)."""
    vocab = vocabulary(con, p)
    for t in ([term] if term else terms(con)):
        ovs = {r["pos"]: r for r in con.execute(
            "SELECT * FROM overrides WHERE term=?", (t,))}
        offs = [_apply_override(o, ovs.get(o.pos), vocab) for o in derived(con, p, t, vocab)]
        with con:
            con.execute("DELETE FROM offerings WHERE term=?", (t,))
            con.executemany(
                "INSERT INTO offerings VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(o.term, o.pos, o.campus, o.discipline, o.course, o.schedule,
                  o.hours, o.note, int(o.use), "; ".join(o.issues)) for o in offs],
            )


def _pos_key(pos: str):
    return tuple(int(x) for x in pos.split("."))


def offerings(con, term: str) -> list[Offering]:
    rows = con.execute(
        "SELECT o.*, r.text AS raw FROM offerings o JOIN raw_cells r "
        "USING (term, pos) WHERE term=?", (term,)).fetchall()
    out = [Offering(r["term"], r["pos"], r["campus"], r["discipline"], r["course"],
                    r["schedule"], r["note"] or "", bool(r["use"]),
                    [i for i in (r["issues"] or "").split("; ") if i], r["raw"] or "",
                    "accepted" in (r["issues"] or "").split("; "))
           for r in rows]
    return sorted(out, key=lambda o: _pos_key(o.pos))


def get_override(con, term: str, pos: str) -> dict:
    r = con.execute("SELECT * FROM overrides WHERE term=? AND pos=?", (term, pos)).fetchone()
    return {k: (r[k] if r else None) for k in (*FIELDS, "use", "ok")}


def save_overrides(con, term: str, changes: dict[str, dict]) -> None:
    """changes: pos -> {field: value or None, 'use': 0/None, 'ok': 1/None}. Replaces old."""
    with con:
        for pos, ch in changes.items():
            con.execute("DELETE FROM overrides WHERE term=? AND pos=?", (term, pos))
            if any(v is not None for v in ch.values()):
                con.execute(
                    "INSERT INTO overrides (term, pos, campus, discipline, course, schedule,"
                    " note, use, ok) VALUES (?,?,?,?,?,?,?,?,?)",
                    (term, pos, *(ch.get(f) for f in FIELDS), ch.get("use"), ch.get("ok")),
                )


def get_setting(con, key: str, default: str | None = None) -> str | None:
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_setting(con, key: str, value: str) -> None:
    with con:
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))
