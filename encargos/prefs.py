"""Preference files: $ENCARGOS_PREFS/YYYYSS.toml (see config.py).

Sections CAMPUS, CURSO, DISCIPLINA and HORARIO hold integer weights. A name
missing from a section counts 0 and is reported as unrated, so you can add it
when you see it. Optional sections:

    [BONUS]                 # added when true, subtracted when false
    SAME_CAMPUS        = 1  # every class on one campus
    SAME_DISCIPLINE    = 1  # every class is the same discipline
    CONTIGUOUS         = 1  # same days and shift, slots back to back
    FEWEST_CLASSES     = 1  # the fewest classes any combination needs

    [OPTIONS]
    MIN_CLASS_SCORE = 1     # classes scoring less are left out
    LOAD            = 12    # weekly hours the app starts with
    CHOICES         = 8     # how many combinations you mean to choose
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import clean, key

KINDS = ("CAMPUS", "CURSO", "DISCIPLINA", "HORARIO")
DEFAULT_BONUS = {"SAME_CAMPUS": 1, "SAME_DISCIPLINE": 1, "CONTIGUOUS": 1, "FEWEST_CLASSES": 1}
DEFAULT_OPTIONS = {"MIN_CLASS_SCORE": 1, "LOAD": 12, "CHOICES": 8}


@dataclass
class Group:
    """A "what if I had to" group: combinations with at least one matching class.

    A class matches when every field given matches: shift is M/T/N, the others
    match if their text appears in the class's name (accents and case ignored).
    """
    name: str
    shift: str | None = None
    campus: str | None = None
    course: str | None = None
    discipline: str | None = None

    def matches(self, o) -> bool:
        if self.shift and (o.slot is None or o.slot.shift != self.shift.upper()):
            return False
        for field_, have in (("campus", o.campus), ("course", o.course),
                             ("discipline", o.discipline)):
            want = getattr(self, field_)
            if want and key(want) not in key(have or ""):
                return False
        return True


def _group(g: dict) -> Group:
    from .rules import RuleError
    g = {k.lower(): v for k, v in g.items()}
    bad = set(g) - {"name", "shift", "campus", "course", "discipline"}
    if bad or "name" not in g:
        raise RuleError(f"[[REQUIRE]] {g.get('name', '')!r}: needs name, and only shift, "
                        f"campus, course, discipline" + (f" (not {', '.join(sorted(bad))})" if bad else ""))
    return Group(**g)


DEFAULT_GROUPS = [Group("Evening", shift="N"), Group("Aparecida", campus="APARECIDA")]


@dataclass
class Prefs:
    path: Path | None = None
    tables: dict[str, dict[str, tuple[str, int]]] = field(
        default_factory=lambda: {k: {} for k in KINDS})
    bonus: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_BONUS))
    options: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_OPTIONS))
    groups: list[Group] = field(default_factory=lambda: list(DEFAULT_GROUPS))
    rules: list = field(default_factory=list)
    # where things came from, for the "rules in effect" view
    rule_sources: list[str] = field(default_factory=list)
    groups_from: str = "default"
    set_keys: set[str] = field(default_factory=set)  # BONUS.X / OPTIONS.Y given in the file
    rules_file: Path | None = None

    @classmethod
    def load(cls, path: Path, rules_file: Path | None = None) -> "Prefs":
        """A term's preferences, plus the rules in rules_file (rules.toml) if given."""
        from .rules import Rule, check_sections, load_rules_file
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        check_sections(data, (*KINDS, "BONUS", "OPTIONS", "RULE", "REQUIRE"), path.name)
        p = cls(path)
        for kind in KINDS:
            for name, w in data.get(kind, {}).items():
                p.tables[kind][_k(kind, name)] = (name, int(w))
        p.bonus.update({k.upper(): int(v) for k, v in data.get("BONUS", {}).items()})
        p.set_keys = {f"{t}.{k.upper()}" for t in ("BONUS", "OPTIONS") for k in data.get(t, {})}
        p.rules_file = rules_file
        p.options.update({k.upper(): int(v) for k, v in data.get("OPTIONS", {}).items()})
        shared, shared_groups = load_rules_file(rules_file) if rules_file else ([], None)
        own = [Rule.from_toml(d, i) for i, d in enumerate(data.get("RULE", []), len(shared) + 1)]
        p.rules = shared + own
        p.rule_sources = [rules_file.name if rules_file else ""] * len(shared) + [path.name] * len(own)
        # [[REQUIRE]] replaces the default groups (REQUIRE = [] drops them); the
        # term's file wins over rules.toml
        groups = data["REQUIRE"] if "REQUIRE" in data else shared_groups
        if "REQUIRE" in data:
            p.groups_from = path.name
        elif shared_groups is not None:
            p.groups_from = rules_file.name
        if groups is not None:
            p.groups = [_group(g) for g in groups]
        return p

    def weight(self, kind: str, name: str) -> int | None:
        hit = self.tables[kind].get(_k(kind, name))
        return None if hit is None else hit[1]

    def class_score(self, o) -> tuple[int, dict[str, int | None]]:
        parts = {
            "CAMPUS": self.weight("CAMPUS", o.campus),
            "CURSO": self.weight("CURSO", o.course),
            "DISCIPLINA": self.weight("DISCIPLINA", o.discipline),
            "HORARIO": self.weight("HORARIO", o.schedule),
        }
        return sum(v or 0 for v in parts.values()), parts

    def unrated(self, offerings) -> dict[str, list[str]]:
        out = {k: set() for k in KINDS}
        for o in offerings:
            if not o.use:
                continue
            for kind, name in (("CAMPUS", o.campus), ("CURSO", o.course),
                               ("DISCIPLINA", o.discipline), ("HORARIO", o.schedule)):
                if name and self.weight(kind, name) is None:
                    out[kind].add(name)
        return {k: sorted(v) for k, v in out.items()}


def _k(kind: str, name: str) -> str:
    return clean(name).replace(" ", "") if kind == "HORARIO" else key(name)


def render(tables: dict[str, dict[str, int]], new: dict[str, set[str]] | None = None,
           bonus: dict | None = None, options: dict | None = None,
           arrays: dict[str, list[dict]] | None = None) -> str:
    """Write a preference file in the aligned style of the hand-made ones.

    arrays holds [[RULE]] and [[REQUIRE]] tables to copy over.
    """
    new = new or {}
    arrays = arrays or {}
    out = []
    for title, items in arrays.items():
        if not items:  # e.g. REQUIRE = [] turns the default groups off
            out += [f"{title} = []", ""]
    for kind in KINDS:
        items = tables.get(kind, {})
        out.append(f"[{kind}]")
        width = max((len(n) for n in items), default=0) + 2
        for name in sorted(items):
            w = items[name]
            line = f'{f"{chr(34)}{name}{chr(34)}":<{width}} = {w:>2}'
            if name in new.get(kind, ()):
                line += "  # new"
            out.append(line)
        out.append("")
    for title, d in (("BONUS", bonus), ("OPTIONS", options)):
        if d:
            out.append(f"[{title}]")
            width = max(len(k) for k in d)
            out += [f"{k:<{width}} = {v}" for k, v in d.items()]
            out.append("")
    for title, items in arrays.items():
        for d in items:
            out.append(f"[[{title}]]")
            width = max(len(k) for k in d)
            out += [f"{k:<{width}} = {_toml_value(v)}" for k, v in d.items()]
            out.append("")
    return "\n".join(out)


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return str(v)


def seed(path_out: Path, base: Path | None, offerings) -> dict[str, list[str]]:
    """Create a preference file for a new term.

    Starts from `base` (normally the previous term's file) and adds every
    campus, course, discipline and schedule in `offerings` that it lacks, with
    weight 0 and a '# new' mark. Returns the names added.
    """
    if path_out.exists():
        raise FileExistsError(path_out)
    tables: dict[str, dict[str, int]] = {k: {} for k in KINDS}
    bonus, options = dict(DEFAULT_BONUS), dict(DEFAULT_OPTIONS)
    arrays: dict[str, list[dict]] = {}
    if base and base.is_file():
        data = tomllib.loads(base.read_text(encoding="utf-8"))
        arrays = {t: data[t] for t in ("RULE", "REQUIRE") if t in data}
        for kind in KINDS:
            tables[kind] = {n: int(w) for n, w in data.get(kind, {}).items()}
        bonus.update(data.get("BONUS", {}))
        options.update(data.get("OPTIONS", {}))
    current = Prefs()
    for kind in KINDS:
        for n, w in tables[kind].items():
            current.tables[kind][_k(kind, n)] = (n, w)
    added = current.unrated(offerings)
    for kind, names in added.items():
        for n in names:
            tables[kind][n] = 0
    path_out.parent.mkdir(parents=True, exist_ok=True)
    path_out.write_text(render(tables, {k: set(v) for k, v in added.items()},
                               bonus, options, arrays), encoding="utf-8")
    return added


_LINE = re.compile(r'^(\s*"([^"]*)"\s*=)(\s*-?\d+)(.*)$')


def update_weights(path: Path, changes: dict[str, dict[str, int]]) -> None:
    """Set weights in a preference file, keeping its layout and comments.

    Existing keys get the new value in place; new keys are added at the end of
    their section (the section is created if missing).
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    for kind, items in changes.items():
        if not items:
            continue
        todo = {_k(kind, n): (n, w) for n, w in items.items()}
        start = next((i for i, l in enumerate(lines) if l.strip() == f"[{kind}]"), None)
        if start is None:
            lines += ["", f"[{kind}]"]
            start = len(lines) - 1
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")),
                   len(lines))
        for i in range(start + 1, end):
            m = _LINE.match(lines[i])
            if m and _k(kind, m[2]) in todo:
                _, w = todo.pop(_k(kind, m[2]))
                lines[i] = f"{m[1]}{' ' + str(w):>{len(m[3])}}{m[4]}"
        if todo:
            at = end
            while at > start + 1 and not lines[at - 1].strip():
                at -= 1
            lines[at:at] = [f'"{n}" = {w}' for n, w in todo.values()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@dataclass
class PrefsImport:
    source: Path
    term: str | None
    action: str              # "created", "merged", "replaced", "skipped"
    added: int = 0           # names added to an existing file
    differing: int = 0       # names whose weight differs and was kept
    error: str = ""


def import_prefs(src: Path, prefs_dir: Path, term: str | None = None,
                 replace: bool = False) -> PrefsImport:
    """Bring an older preference file in as <term>.toml.

    The term comes from the file name (202501.toml) unless given. A new term
    gets a copy of the file as it is. If the term already has a file, names it
    lacks are added and its own weights are kept, unless replace=True (the old
    file is then saved as <term>.toml.bak).
    """
    import shutil
    from .config import valid_term
    term = term or src.stem
    if not valid_term(term):
        return PrefsImport(src, None, "skipped", error=f"can't tell the term from '{src.name}'"
                           " (name it like 202501.toml)")
    try:
        data = tomllib.loads(src.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return PrefsImport(src, term, "skipped", error=f"not a readable TOML file ({exc})")
    tables = {k: v for k, v in data.items() if k in KINDS and isinstance(v, dict)}
    if not tables:
        return PrefsImport(src, term, "skipped",
                           error="no [CAMPUS], [CURSO], [DISCIPLINA] or [HORARIO] section")
    bad = [f"{k}.{n}" for k, v in tables.items() for n, w in v.items()
           if not isinstance(w, int) or isinstance(w, bool)]
    if bad:
        return PrefsImport(src, term, "skipped", error=f"weights must be whole numbers: {bad[0]}")
    dest = prefs_dir / f"{term}.toml"
    if dest.exists() and src.resolve() == dest.resolve():
        return PrefsImport(src, term, "skipped", error="already the term's preference file")
    if not dest.exists():
        shutil.copyfile(src, dest)
        return PrefsImport(src, term, "created")
    if replace:
        shutil.copyfile(dest, dest.with_suffix(".toml.bak"))
        shutil.copyfile(src, dest)
        return PrefsImport(src, term, "replaced")
    have = Prefs.load(dest)
    missing: dict[str, dict[str, int]] = {}
    differing = 0
    for kind, items in tables.items():
        for name, w in items.items():
            cur = have.weight(kind, name)
            if cur is None:
                missing.setdefault(kind, {})[name] = w
            elif cur != w:
                differing += 1
    if missing:
        update_weights(dest, missing)
    return PrefsImport(src, term, "merged", sum(len(v) for v in missing.values()), differing)


def describe_import(r: PrefsImport) -> str:
    if r.action == "skipped":
        return f"{r.source.name}: skipped, {r.error}"
    if r.action == "merged":
        txt = f"{r.source.name} -> {r.term}.toml: added {r.added} names"
        if r.differing:
            txt += f", kept your current weight for {r.differing} that differ"
        return txt
    return f"{r.source.name} -> {r.term}.toml: {r.action}"
