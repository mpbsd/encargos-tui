"""Command line: python -m encargos [command] ...

With no command, opens the Textual interface.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import choices, db, editing, pdfimport
from .config import paths, valid_term
from .prefs import Prefs, seed
from .rank import distinct, rank


def _term(con, given):
    if given:
        if not valid_term(given):
            sys.exit(f"Term must look like 202701 (got {given!r}).")
        return given
    ts = db.terms(con)
    if not ts:
        sys.exit("No term imported yet. Run: encargos import path/to/YYYYSS.pdf")
    return ts[-1]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="encargos", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="data folder (default: $ENCARGOS_HOME or ~/.local/share/encargos)")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("paths", help="show where data, database and exports live")

    s = sub.add_parser("tui", help="open the interface (default)")
    s.add_argument("-t", "--term")
    s.add_argument("-l", "--load", type=int)

    s = sub.add_parser("import", help="read offering PDFs into the database")
    s.add_argument("pdf", nargs="+",
                   help="full or relative paths: files, folders or shell globs ('~/x/*.pdf', 'x/**/2026*.pdf')")
    s.add_argument("-t", "--term", help="term, if the PDF title doesn't say (one file only)")

    s = sub.add_parser("import-prefs", help="bring in older preference files (TOML)")
    s.add_argument("toml", nargs="+", help="full or relative paths: files, folders or shell globs")
    s.add_argument("-t", "--term", help="term, if the file isn't named like 202501.toml (one file only)")
    s.add_argument("--replace", action="store_true",
                   help="overwrite a term's existing file (kept as .toml.bak) instead of merging")

    s = sub.add_parser("issues", help="list offerings the importer flagged")
    s.add_argument("-t", "--term")

    s = sub.add_parser("edit", help="correct a term's offerings in vim")
    s.add_argument("-t", "--term")
    s.add_argument("--flagged", action="store_true", help="only flagged rows")

    s = sub.add_parser("accept", help="accept flagged rows as the importer read them")
    s.add_argument("pos", nargs="*", help="rows to accept (default: every acceptable one)")
    s.add_argument("-t", "--term")

    s = sub.add_parser("new-term", help="create a term's preference file")
    s.add_argument("term")
    s.add_argument("--from", dest="base", help="term to copy (default: latest before it)")

    s = sub.add_parser("export", help="write your chosen combinations to CSV")
    s.add_argument("-t", "--term")
    s.add_argument("-o", "--output", type=Path,
                   help="default: choices-TERM.csv in your downloads folder ($ENCARGOS_EXPORT)")

    s = sub.add_parser("rules", help="list every rule in effect for a term")
    s.add_argument("-t", "--term")
    s = sub.add_parser("rank", help="print the best combinations")
    s.add_argument("-t", "--term")
    s.add_argument("-l", "--load", type=int)
    s.add_argument("-n", "--top", type=int, default=10)
    s.add_argument("--distinct", action="store_true",
                   help="only combinations that share no class with a better one")

    a = ap.parse_args(argv)
    p = paths(a.data)
    con = db.connect(p)
    if a.cmd not in ("import", "import-prefs", "paths", None, "tui") and not db.terms(con):
        for f in sorted(p.pdf_dir.glob("*.pdf")):  # first run: read what's there
            pdfimport.import_pdf(con, p, f)
    if a.cmd not in ("import", "import-prefs", "paths") and db.terms(con):
        db.rebuild(con, p)  # cheap; picks up names from edited preference files

    if a.cmd == "paths":
        from .config import describe
        print(describe(p))

    elif a.cmd in (None, "tui"):
        from .tui import EncargosApp
        EncargosApp(p, getattr(a, "term", None), getattr(a, "load", None)).run()

    elif a.cmd == "import":
        pdfs, missing = pdfimport.expand(a.pdf)
        for m in missing:
            print(f"No PDF matches {m}", file=sys.stderr)
        if a.term and len(pdfs) > 1:
            sys.exit("-t/--term only works with a single PDF.")
        if not pdfs:
            sys.exit(1)
        for f in pdfs:
            term, n = pdfimport.import_pdf(con, p, f, a.term)
            flagged = [o for o in db.offerings(con, term) if o.issues]
            print(f"{f.name}: {term}, {n} offerings, {len(flagged)} flagged")

    elif a.cmd == "import-prefs":
        from .prefs import describe_import, import_prefs
        files, missing = pdfimport.expand(a.toml, suffix=".toml")
        for m in missing:
            print(f"No TOML file matches {m}", file=sys.stderr)
        if a.term and len(files) > 1:
            sys.exit("-t/--term only works with a single file.")
        results = [import_prefs(f, p.prefs_dir, a.term, a.replace) for f in files]
        for r in results:
            print(describe_import(r))
        if any(r.action != "skipped" for r in results) and db.terms(con):
            db.rebuild(con, p)
        if not files or all(r.action == "skipped" for r in results):
            sys.exit(1)

    elif a.cmd == "issues":
        term = _term(con, a.term)
        for o in db.offerings(con, term):
            if o.flagged:
                print(f"{o.pos:7} {o.label():60} {'; '.join(o.issues)}   PDF: {o.raw!r}")

    elif a.cmd == "edit":
        term = _term(con, a.term)
        n = editing.edit_offerings(con, p, term, a.flagged)
        print(f"{n} offerings have your edits.")

    elif a.cmd == "accept":
        term = _term(con, a.term)
        pos = a.pos or [o.pos for o in db.offerings(con, term) if o.acceptable]
        n = editing.accept(con, p, term, pos)
        print(f"Accepted {n} rows.")

    elif a.cmd == "new-term":
        if not valid_term(a.term):
            sys.exit("Term must look like 202701.")
        base = p.prefs(a.base) if a.base else max(
            (x for x in p.prefs_dir.glob("*.toml") if x.stem < a.term), default=None)
        added = seed(p.prefs(a.term), base, db.offerings(con, a.term))
        print(f"Created {p.prefs(a.term)}" + (f" from {base.name}" if base else ""))
        for kind, names in added.items():
            for n in names:
                print(f"  new {kind}: {n}")

    elif a.cmd == "export":
        term = _term(con, a.term)
        path, n, skipped = choices.export_csv(con, p, term, a.output)
        print(f"{n} combinations written to {path}"
              + (f"; {skipped} no longer valid, left out" if skipped else ""))

    elif a.cmd == "rules":
        from .rules import describe
        term = _term(con, a.term)
        print("\n".join(describe(Prefs.load(p.prefs(term), p.rules))))

    elif a.cmd == "rank":
        term = _term(con, a.term)
        pr = Prefs.load(p.prefs(term), p.rules)
        load = a.load or pr.options.get("LOAD", 12)
        r = rank(db.offerings(con, term), pr, load)
        combos = distinct(r.combos, a.top) if a.distinct else r.combos[: a.top]
        print(f"{term}, {load}h/week: {len(r.combos)} combinations from {len(r.candidates)} classes")
        sections = [("", combos)] + [
            (name, distinct(cs, a.top) if a.distinct else cs[: a.top]) for name, cs in r.groups]
        for name, combos in sections:
            if name:
                print(f"\n=== Best with at least one {name} class ===")
            for i, c in enumerate(combos, 1):
                bon = ", ".join(f"{k.lower()} {v:+d}" for k, v in c.bonuses)
                print(f"\n{name + ' ' if name else ''}#{i}  score {c.score}  (classes {c.base}; {bon})")
                for o, s in zip(c.classes, c.class_scores):
                    print(f"    {s:+d}  {o.label()}  [{o.campus}]")


if __name__ == "__main__":
    main()
