"""Editing things in vim.

Offerings are written to a temporary '|'-separated file, opened in the editor,
and read back. Only fields that differ from what the PDF says are stored as
corrections, so improving fixes.toml later still helps the untouched fields.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from . import db
from .config import Paths, editor
from .normalize import clean

COLS = ("pos", "use", "campus", "discipline", "course", "schedule", "note")
HEADS = ("# POS", "USE", "CAMPUS", "DISCIPLINA", "CURSO", "HORARIO", "NOTE")

HELP = """\
# Offerings for {term}. Edit fields, save and quit; changes apply when vim closes.
# Columns are separated by '|'. Set USE to n to leave a class out of the ranking.
# Lines starting with '#' are ignored; '# !' lines show what the importer flagged.
# To ACCEPT a flagged row as it is (or as you corrected it), delete its '# !' line (dd).
# To REMOVE a class, delete its row; it gets USE n (set it back to y with 'o' to restore).
# To cancel everything, quit with :cq
# Accepted new names are added to fixes.toml, so they are known from then on.
# Names are matched ignoring accents, case and spacing.
"""


def run_editor(path: Path) -> int:
    return subprocess.call([*editor(), str(path)])


def dump(offerings: list[db.Offering], term: str, issues_only=False) -> str:
    rows = [o for o in offerings if o.flagged or not issues_only]
    table = [HEADS] + [
        (o.pos, "y" if o.use else "n", o.campus, o.discipline, o.course,
         o.schedule, o.note) for o in rows]
    widths = [max(len(r[i]) for r in table) for i in range(len(COLS))]
    out = [HELP.format(term=term)]

    def fmt(r):
        return " | ".join(f"{v:<{w}}" for v, w in zip(r, widths)).rstrip()

    out.append(fmt(table[0]))
    for o, r in zip(rows, table[1:]):
        if o.flagged:
            out.append(f"# ! {'; '.join(o.issues)}   (PDF text: {o.raw!r})")
        out.append(fmt(r))
    return "\n".join(out) + "\n"


def parse(text: str) -> dict[str, dict[str, str]]:
    rows = {}
    flag_line = False
    for line in text.splitlines():
        if line.lstrip().startswith("# !"):
            flag_line = True
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = [x.strip() for x in line.split("|")]
        if len(parts) < len(COLS):
            parts += [""] * (len(COLS) - len(parts))
        rec = dict(zip(COLS, parts[: len(COLS) - 1] + [" | ".join(parts[len(COLS) - 1:])]))
        rec["_flag"] = flag_line
        flag_line = False
        rows[rec.pop("pos")] = rec
    return rows


def changes_from(edited: dict[str, dict[str, str]], derived: list[db.Offering]) -> dict:
    base = {o.pos: o for o in derived}
    changes = {}
    for pos, rec in edited.items():
        o = base.get(pos)
        if o is None:
            continue
        ch = {}
        for f in db.FIELDS:
            v = rec.get(f, "")
            if f == "schedule":
                v = clean(v).replace(" ", "")
            elif f != "note":
                v = clean(v)
            ch[f] = None if v == getattr(o, f) else v
        ch["use"] = 0 if rec.get("use", "y").lower().startswith("n") else None
        changes[pos] = ch
    return changes


def edit_offerings(con, p: Paths, term: str, issues_only=False) -> int:
    """Open the term's offerings in vim. Returns how many rows have edits."""
    text = dump(db.offerings(con, term), term, issues_only)
    with tempfile.NamedTemporaryFile("w", suffix=f"-{term}.txt", delete=False,
                                     encoding="utf-8") as f:
        f.write(text)
        tmp = Path(f.name)
    try:
        status = run_editor(tmp)
        new = tmp.read_text(encoding="utf-8")
    finally:
        tmp.unlink(missing_ok=True)
    if status or new == text:  # :cq, or nothing changed
        return 0
    rows = parse(new)
    current = {o.pos: o for o in db.offerings(con, term)}
    changes = changes_from(rows, db.derived(con, p, term))
    accepted = []
    for pos, ch in changes.items():
        cur = current.get(pos)
        if cur is None:
            continue
        if cur.flagged and not rows[pos]["_flag"]:
            accepted.append(pos)
            ch["ok"] = 1
        elif cur.accepted:
            ch["ok"] = 1
    for pos in set(parse(text)) - set(rows):  # rows you deleted: remove the class
        ov = db.get_override(con, term, pos)
        ov["use"], ov["ok"] = 0, 1
        changes[pos] = ov
    db.save_overrides(con, term, changes)
    db.rebuild(con, p, term)
    if accepted:
        accept(con, p, term, accepted)
    return sum(1 for c in changes.values() if any(v is not None for v in c.values()))


def add_known_names(fixes: Path, names: dict[str, set[str]]) -> None:
    """Add names to fixes.toml under their section, keeping the file's comments."""
    if not any(names.values()):
        return
    lines = fixes.read_text(encoding="utf-8").splitlines() if fixes.is_file() else []
    for kind, ns in names.items():
        if not ns:
            continue
        new = [f'"{n}" = []  # accepted' for n in sorted(ns)]
        try:
            i = lines.index(f"[{kind}]") + 1
            lines[i:i] = new
        except ValueError:
            lines += ["", f"[{kind}]", *new]
    fixes.write_text("\n".join(lines) + "\n", encoding="utf-8")


def accept(con, p: Paths, term: str, positions) -> int:
    """Accept flagged rows as they are now. Returns how many were accepted."""
    vocab = db.vocabulary(con, p)
    current = {o.pos: o for o in db.offerings(con, term)}
    names = {k: set() for k in ("CAMPUS", "CURSO", "DISCIPLINA")}
    n = 0
    for pos in positions:
        o = current.get(pos)
        if o is None or not (o.acceptable or o.accepted):
            continue
        for kind, v in (("CAMPUS", o.campus), ("CURSO", o.course), ("DISCIPLINA", o.discipline)):
            if v and not vocab.resolve(kind, v)[1]:
                names[kind].add(v)
        ov = db.get_override(con, term, pos)
        ov["ok"] = 1
        db.save_overrides(con, term, {pos: ov})
        n += 1
    add_known_names(p.fixes, names)
    db.rebuild(con, p)
    return n
