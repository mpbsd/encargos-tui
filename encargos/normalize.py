"""Text cleanup and name resolution.

People type the PDFs by hand, so the same name shows up as "Cálculo 1 A",
"Cálculo1A" or "CALCULO 1A". Names are compared by their *key*: uppercase,
no accents, no spaces or punctuation. A vocabulary maps each key to the
canonical spelling (fixes.toml first, then the preference files, then any
well-spaced spelling seen in some PDF).
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from unidecode import unidecode

KINDS = ("CAMPUS", "CURSO", "DISCIPLINA")

_DASHES = re.compile(r"[\u2010-\u2015\u2212]")
_SPACES = re.compile(r"\s+")
_NONKEY = re.compile(r"[^A-Z0-9]")
_SPLIT = re.compile(r"\s*-\s*")


def clean(text: str | None) -> str:
    """Uppercase, strip accents, unify dashes and spaces."""
    if not text:
        return ""
    text = _DASHES.sub("-", text)
    text = unidecode(text).upper()
    return _SPACES.sub(" ", text).strip()


def key(text: str) -> str:
    return _NONKEY.sub("", clean(text))


def split_entry(text: str) -> tuple[str, str, str]:
    """'CALCULO 2A - ENG. QUIMICA - CONJ. COM X -' -> (disc, course, note)."""
    parts = [p.strip() for p in _SPLIT.split(text) if p.strip()]
    disc = parts[0] if parts else ""
    course = parts[1] if len(parts) > 1 else ""
    note = " - ".join(parts[2:])
    return disc, course, note


@dataclass
class Vocabulary:
    text_fixes: list[tuple[re.Pattern, str]] = field(default_factory=list)
    names: dict[str, dict[str, str]] = field(
        default_factory=lambda: {k: {} for k in KINDS}
    )
    # names that came from fixes.toml or preference files (trusted spellings)
    trusted: dict[str, set[str]] = field(default_factory=lambda: {k: set() for k in KINDS})

    def add(self, kind: str, canonical: str, aliases=(), trusted=False) -> None:
        canonical = clean(canonical)
        table = self.names[kind]
        for name in (canonical, *aliases):
            k = key(name)
            if k and k not in table:
                table[k] = canonical
        if trusted:
            self.trusted[kind].add(key(canonical))

    def fix_text(self, text: str) -> str:
        for pat, repl in self.text_fixes:
            text = pat.sub(repl, text)
        return text

    def resolve(self, kind: str, name: str) -> tuple[str, bool]:
        """Return (canonical name, known?)."""
        if not name:
            return "", False
        canon = self.names[kind].get(key(name))
        if canon is not None:
            return canon, True
        return clean(name), False

    @classmethod
    def load(cls, fixes_path: Path, prefs_paths=(), seen_names=()) -> "Vocabulary":
        """seen_names: iterable of (kind, spelling) observed in PDFs."""
        v = cls()
        if fixes_path.is_file():
            data = tomllib.loads(fixes_path.read_text(encoding="utf-8"))
            for pat, repl in data.get("TEXTO", {}).items():
                v.text_fixes.append((re.compile(pat), repl))
            for kind in KINDS:
                for canon, aliases in data.get(kind, {}).items():
                    v.add(kind, canon, aliases or (), trusted=True)
        for p in prefs_paths:
            try:
                data = tomllib.loads(Path(p).read_text(encoding="utf-8"))
            except (OSError, tomllib.TOMLDecodeError):
                continue
            for kind in KINDS:
                for canon in data.get(kind, {}):
                    v.add(kind, canon, trusted=True)
        # Only spellings with spaces teach the vocabulary: a glued-together
        # "CALCULONUMERICO" must not become the canonical spelling.
        for kind, spelling in seen_names:
            if " " in clean(spelling):
                v.add(kind, spelling)
        return v


def campus_name(text: str) -> str:
    """'CAMPUS COLEMAR - PRACA' -> 'CAMPUS COLEMAR'."""
    return split_entry(clean(text))[0]
