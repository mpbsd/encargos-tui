"""Editing things in vim.

Offerings are written to a temporary '|'-separated file, opened in the editor,
and read back. Only fields that differ from what the PDF says are stored as
corrections, so improving fixes.toml later still helps the untouched fields.
"""

from __future__ import annotations

import subprocess
import tempfile
import tomllib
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


SETTINGS_HELP = """\
# Settings. Change a value, save and quit (:wq). Quit with :cq to cancel.
#
# term:     YYYYSS, e.g. 202701. Terms with data: {terms}
# load:     weekly hours, {lo} to {hi}
# distinct: true hides combinations that share a class with a better one
"""


def _settings_text(values: dict, terms, loads) -> str:
    return SETTINGS_HELP.format(terms=", ".join(terms) or "none yet",
                                       lo=loads[0], hi=loads[-1]) + (
        f'\nterm     = "{values["term"]}"\n'
        f'load     = {values["load"]}\n'
        f'distinct = {"true" if values["distinct"] else "false"}\n')


def parse_settings(text: str, loads) -> dict:
    """Validate the settings file; raises ValueError with a readable message."""
    from .config import valid_term
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"not valid TOML ({exc})") from None
    term = str(data.get("term", "")).strip()
    if not valid_term(term):
        raise ValueError(f"term must look like 202701, got {term!r}")
    load = data.get("load")
    if not isinstance(load, int) or isinstance(load, bool) or not loads[0] <= load <= loads[-1]:
        raise ValueError(f"load must be a whole number from {loads[0]} to {loads[-1]}, got {load!r}")
    extra = [k for k in data if k not in ("term", "load", "distinct")]
    if extra:
        where = ("rules go in rules.toml (press R)" if any(
            k.upper() in ("RULE", "REQUIRE", "BONUS") for k in extra)
            else "only term, load and distinct go here")
        raise ValueError(f"unknown setting {', '.join(map(repr, extra))}: {where}")
    distinct = data.get("distinct", True)
    if not isinstance(distinct, bool):
        raise ValueError(f"distinct must be true or false, got {distinct!r}")
    return {"term": term, "load": load, "distinct": distinct}


def edit_settings(values: dict, terms, loads) -> dict | None:
    """Open the settings in vim until they are valid. None if cancelled."""
    text = _settings_text(values, terms, loads)
    while True:
        with tempfile.NamedTemporaryFile("w", suffix="-settings.toml", delete=False,
                                         encoding="utf-8") as f:
            f.write(text)
            tmp = Path(f.name)
        try:
            status = run_editor(tmp)
            new = tmp.read_text(encoding="utf-8")
        finally:
            tmp.unlink(missing_ok=True)
        if status:  # :cq
            return None
        try:
            return parse_settings(new, loads)
        except ValueError as exc:
            error = str(exc)
            body = "\n".join(l for l in new.splitlines() if not l.startswith("# ERROR"))
            text = f"# ERROR: {error}\n" + body + "\n"


def edit_rules(path: Path) -> bool:
    """Edit rules.toml in vim on a copy; save it back only once it's valid.

    Returns True if the file changed, False if cancelled (:cq) or unchanged.
    """
    from .rules import RuleError, load_rules_file
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    text = old
    while True:
        with tempfile.NamedTemporaryFile("w", suffix="-rules.toml", delete=False,
                                         encoding="utf-8") as f:
            f.write(text)
            tmp = Path(f.name)
        try:
            status = run_editor(tmp)
            new = tmp.read_text(encoding="utf-8")
            if status:  # :cq
                return False
            new = "\n".join(l for l in new.splitlines() if not l.startswith("# ERROR")) + "\n"
            tmp.write_text(new, encoding="utf-8")
            try:
                load_rules_file(tmp)
            except RuleError as exc:
                text = f"# ERROR: {exc}\n# Fix it and save (:wq), or :cq to drop your changes.\n" + new
                continue
        finally:
            tmp.unlink(missing_ok=True)
        if new == old:
            return False
        path.write_text(new, encoding="utf-8")
        return True


WEIGHTS_HELP = """\
# Weights for {what}.
# Change the numbers, save and quit (:wq); :cq cancels.
# Names marked '# unrated' count 0 now; saving gives them the weight you leave.
# A line you delete is left as it is in {file}.
"""


def _weights_text(prefs, items, what: str) -> str:
    out = [WEIGHTS_HELP.format(what=what, file=prefs.path.name)]
    for kind in ("CAMPUS", "CURSO", "DISCIPLINA", "HORARIO"):
        names = [n for k, n in items if k == kind]
        if not names:
            continue
        out.append(f"[{kind}]")
        width = max(len(n) for n in names) + 2
        for n in names:
            w = prefs.weight(kind, n)
            line = f'{chr(34) + n + chr(34):<{width}} = {0 if w is None else w:>2}'
            out.append(line + ("  # unrated" if w is None else ""))
        out.append("")
    return "\n".join(out)


def parse_weights(text: str) -> dict[str, dict[str, int]]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"not valid TOML ({exc})") from None
    out = {}
    for kind, items in data.items():
        if kind not in ("CAMPUS", "CURSO", "DISCIPLINA", "HORARIO") or not isinstance(items, dict):
            raise ValueError(f"unknown section [{kind}]")
        for name, w in items.items():
            if not isinstance(w, int) or isinstance(w, bool):
                raise ValueError(f'"{name}" must be a whole number, got {w!r}')
        out[kind] = items
    return out


def edit_weights(prefs, items, what: str) -> int:
    """Edit the weights of `items` [(kind, name)] in vim. Returns how many were saved."""
    from .prefs import update_weights
    seen, uniq = set(), []
    for kind, name in items:
        if name and (kind, name) not in seen:
            seen.add((kind, name))
            uniq.append((kind, name))
    if not uniq:
        return 0
    text = _weights_text(prefs, uniq, what)
    while True:
        with tempfile.NamedTemporaryFile("w", suffix="-weights.toml", delete=False,
                                         encoding="utf-8") as f:
            f.write(text)
            tmp = Path(f.name)
        try:
            status = run_editor(tmp)
            new = tmp.read_text(encoding="utf-8")
        finally:
            tmp.unlink(missing_ok=True)
        if status:
            return 0
        try:
            edited = parse_weights(new)
            break
        except ValueError as exc:
            body = "\n".join(l for l in new.splitlines() if not l.startswith("# ERROR"))
            text = f"# ERROR: {exc}\n" + body + "\n"
    changes: dict[str, dict[str, int]] = {}
    for kind, names in edited.items():
        for name, w in names.items():
            if prefs.weight(kind, name) != w:  # changed, or newly rated
                changes.setdefault(kind, {})[name] = w
    if changes:
        update_weights(prefs.path, changes)
    return sum(len(v) for v in changes.values())
