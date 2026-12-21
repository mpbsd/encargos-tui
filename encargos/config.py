"""Paths and small shared settings.

Every location can be changed with an environment variable:

    ENCARGOS_HOME    data folder            ~/.local/share/encargos  ($XDG_DATA_HOME/encargos)
    ENCARGOS_DB      SQLite database        $ENCARGOS_HOME/encargos.db
    ENCARGOS_PREFS   preference files       $ENCARGOS_HOME/prefs
    ENCARGOS_PDF     offering PDFs          $ENCARGOS_HOME/pdf
    ENCARGOS_FIXES   typo fixes             $ENCARGOS_HOME/fixes.toml
    ENCARGOS_RULES   your rules             $ENCARGOS_HOME/rules.toml
    ENCARGOS_EXPORT  where CSVs are saved   your downloads folder
    ENCARGOS_EDITOR  editor command         vim
    ENCARGOS_THEME   interface theme        textual-dark (any Textual theme name)

The --data option of the command line takes the place of ENCARGOS_HOME.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TERM_RE = re.compile(r"^(20[0-9]{2})(0[12])$")
DEFAULT_FIXES = Path(__file__).with_name("fixes_default.toml")
DEFAULT_RULES = Path(__file__).with_name("rules_default.toml")
ENV_VARS = ("ENCARGOS_HOME", "ENCARGOS_DB", "ENCARGOS_PREFS", "ENCARGOS_PDF",
            "ENCARGOS_FIXES", "ENCARGOS_RULES", "ENCARGOS_EXPORT", "ENCARGOS_EDITOR", "ENCARGOS_THEME")


def _env_path(name: str) -> Path | None:
    v = os.environ.get(name, "").strip()
    return Path(v).expanduser().resolve() if v else None


def default_home() -> Path:
    base = os.environ.get("XDG_DATA_HOME", "").strip() or "~/.local/share"
    return Path(base).expanduser() / "encargos"


def downloads_dir() -> Path:
    """The user's downloads folder: XDG setting, then ~/downloads, then ~/Downloads."""
    home = Path.home()
    cfg = Path(os.environ.get("XDG_CONFIG_HOME", "") or home / ".config") / "user-dirs.dirs"
    if cfg.is_file():
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r'\s*XDG_DOWNLOAD_DIR\s*=\s*"?([^"]+)"?', line)
            if m:
                p = Path(m[1].replace("$HOME", str(home))).expanduser()
                if p.is_dir():
                    return p
    for name in ("downloads", "Downloads"):
        if (home / name).is_dir():
            return home / name
    return home


@dataclass(frozen=True)
class Paths:
    home: Path
    db: Path
    prefs_dir: Path
    pdf_dir: Path
    fixes: Path
    export_dir: Path
    rules: Path = None  # type: ignore[assignment]

    def prefs(self, term: str) -> Path:
        return self.prefs_dir / f"{term}.toml"

    def pdf(self, term: str) -> Path:
        return self.pdf_dir / f"{term}.pdf"


def paths(home: str | Path | None = None) -> Paths:
    """Resolve every location (see the module docstring) and create the folders."""
    h = Path(home).expanduser().resolve() if home else (_env_path("ENCARGOS_HOME") or default_home())
    p = Paths(
        home=h,
        db=_env_path("ENCARGOS_DB") or h / "encargos.db",
        prefs_dir=_env_path("ENCARGOS_PREFS") or h / "prefs",
        pdf_dir=_env_path("ENCARGOS_PDF") or h / "pdf",
        fixes=_env_path("ENCARGOS_FIXES") or h / "fixes.toml",
        export_dir=_env_path("ENCARGOS_EXPORT") or downloads_dir(),
        rules=_env_path("ENCARGOS_RULES") or h / "rules.toml",
    )
    for d in (p.home, p.db.parent, p.prefs_dir, p.pdf_dir, p.fixes.parent):
        d.mkdir(parents=True, exist_ok=True)
    if not p.fixes.exists():  # first run: start from the fixes that ship with the app
        shutil.copyfile(DEFAULT_FIXES, p.fixes)
    if not p.rules.exists():  # a commented template: no rule is on until you say so
        p.rules.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DEFAULT_RULES, p.rules)
    return p


def editor() -> list[str]:
    """The editor command. Vim unless $ENCARGOS_EDITOR says otherwise."""
    cmd = os.environ.get("ENCARGOS_EDITOR", "vim")
    return cmd.split()


def theme() -> str | None:
    """Interface theme from $ENCARGOS_THEME, or None for Textual's default."""
    return os.environ.get("ENCARGOS_THEME", "").strip() or None


def current_term(today: date | None = None) -> str:
    today = today or date.today()
    return f"{today.year}{1 if today.month <= 6 else 2:02d}"


def next_term(term: str) -> str:
    y, s = int(term[:4]), int(term[4:])
    return f"{y}02" if s == 1 else f"{y + 1}01"


def prev_term(term: str) -> str:
    y, s = int(term[:4]), int(term[4:])
    return f"{y}01" if s == 2 else f"{y - 1}02"


def valid_term(term: str) -> bool:
    return bool(TERM_RE.match(term))


def describe(p: Paths) -> str:
    rows = [("data", p.home), ("database", p.db), ("preferences", p.prefs_dir),
            ("PDFs", p.pdf_dir), ("fixes", p.fixes), ("rules", p.rules), ("exports", p.export_dir),
            ("editor", " ".join(editor())), ("theme", theme() or "textual-dark (default)")]
    return "\n".join(f"{k:<12} {v}" for k, v in rows)
