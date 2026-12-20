"""Read a 'Disciplinas de Externas' PDF into raw cells.

The PDFs are tables of (text, schedule code) cell pairs, two or three pairs
per row, with campus and shift (MANHÃ/TARDE/NOITE) headers between them.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
from pathlib import Path

import pdfplumber

from . import db, schedule
from .config import Paths, valid_term
from .normalize import clean, key

TITLE_TERM = re.compile(r"(20[0-9]{2})\s*-\s*([12])")


def _is_title(k: str) -> bool:
    return k.startswith("DISCIPLINASDEEXTERNAS")


def read_pdf(path: Path) -> tuple[str | None, list[dict]]:
    """Return (term found in the title, cells)."""
    term = None
    campus = shift = ""
    cells: list[dict] = []
    with pdfplumber.open(path) as pdf:
        for pn, page in enumerate(pdf.pages, 1):
            for table in page.extract_tables():
                for rn, row in enumerate(table, 1):
                    row = [c or "" for c in row]
                    for cn in range(0, len(row), 2):
                        text = row[cn].strip()
                        code = row[cn + 1].strip() if cn + 1 < len(row) else ""
                        k = key(text)
                        if _is_title(k):
                            m = TITLE_TERM.search(clean(text))
                            if m:
                                term = f"{m[1]}0{m[2]}"
                            continue
                        if k.startswith("CAMPUS"):
                            campus, shift = text, ""
                            continue
                        if k in schedule.SHIFT_HEADERS:
                            shift = text
                            continue
                        if not text and not code:
                            continue
                        cells.append(dict(pos=f"{pn}.{rn}.{cn // 2 + 1}",
                                          campus=campus, shift=shift,
                                          text=text, code=code))
    return term, cells


def import_pdf(con, p: Paths, path: Path, term: str | None = None) -> tuple[str, int]:
    found, cells = read_pdf(path)
    term = term or found or path.stem
    if not valid_term(term):
        raise ValueError(f"Can't tell the term of {path.name}; pass it as YYYYSS.")
    keep = p.pdf(term)  # keep a copy, so 'i' in the interface can re-read it
    if path.resolve() != keep.resolve():
        shutil.copyfile(path, keep)
    db.store_raw(con, term, str(keep), cells)
    db.rebuild(con, p)  # names learned from this PDF can fix older terms too
    return term, len(cells)


def expand(patterns, default_dir: Path | None = None,
           suffix: str = ".pdf") -> tuple[list[Path], list[str]]:
    """Turn paths, folders and shell globs into files ending in `suffix`.

    Accepts '~', $VARS, '*', '?', '[..]' and '**' (any depth). A folder means
    every such file in it. Returns (files, patterns that matched nothing).
    """
    found: dict[Path, None] = {}
    missing = []
    for pat in patterns or []:
        pat = os.path.expandvars(os.path.expanduser(str(pat).strip()))
        if not pat:
            continue
        hits = [Path(h) for h in glob.glob(pat, recursive=True)] or (
            [Path(pat)] if Path(pat).exists() else [])
        n = 0
        for h in sorted(hits):
            files = sorted(x for x in h.iterdir() if x.suffix.lower() == suffix) \
                if h.is_dir() else [h]
            for f in files:
                if f.is_file() and f.suffix.lower() == suffix:
                    found[f.resolve()] = None
                    n += 1
        if not n:
            missing.append(pat)
    if not patterns and default_dir is not None:
        for f in sorted(default_dir.glob(f"*{suffix}")):
            found[f.resolve()] = None
    return list(found), missing
