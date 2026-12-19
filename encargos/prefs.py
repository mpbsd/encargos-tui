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

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import clean, key

KINDS = ("CAMPUS", "CURSO", "DISCIPLINA", "HORARIO")
DEFAULT_BONUS = {"SAME_CAMPUS": 1, "SAME_DISCIPLINE": 1, "CONTIGUOUS": 1, "FEWEST_CLASSES": 1}
DEFAULT_OPTIONS = {"MIN_CLASS_SCORE": 1, "LOAD": 12, "CHOICES": 8}


@dataclass
class Prefs:
    path: Path | None = None
    tables: dict[str, dict[str, tuple[str, int]]] = field(
        default_factory=lambda: {k: {} for k in KINDS})
    bonus: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_BONUS))
    options: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_OPTIONS))

    @classmethod
    def load(cls, path: Path) -> "Prefs":
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        p = cls(path)
        for kind in KINDS:
            for name, w in data.get(kind, {}).items():
                p.tables[kind][_k(kind, name)] = (name, int(w))
        p.bonus.update({k.upper(): int(v) for k, v in data.get("BONUS", {}).items()})
        p.options.update({k.upper(): int(v) for k, v in data.get("OPTIONS", {}).items()})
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
           bonus: dict | None = None, options: dict | None = None) -> str:
    """Write a preference file in the aligned style of the hand-made ones."""
    new = new or {}
    out = []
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
    return "\n".join(out)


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
    if base and base.is_file():
        data = tomllib.loads(base.read_text(encoding="utf-8"))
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
                               bonus, options), encoding="utf-8")
    return added
