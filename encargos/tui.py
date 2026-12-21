"""Textual interface."""

from __future__ import annotations

from rich.markup import escape
from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.suggester import Suggester
from textual.widgets import (DataTable, Input, Label, Static,
                             ContentSwitcher)

from . import choices, db, editing, pdfimport, schedule
from .config import Paths, current_term, next_term, theme, valid_term
from .prefs import Prefs, seed
from .rank import Combo, distinct, rank

MAX_ROWS = 500
GROUP_ROWS = 100  # per "what if" section when showing all combinations
LOADS = list(range(2, 25))


_SMALL = {"A", "E", "DA", "DE", "DO", "DAS", "DOS", "COM"}


def nice(name: str) -> str:
    """'CIENCIA DA COMPUTACAO' -> 'Ciencia da Computacao'."""
    words = name.split()
    return " ".join(w.lower() if i and w in _SMALL else w.capitalize() if len(w) > 3 or i == 0
                    else w for i, w in enumerate(words))


def _short(o: db.Offering) -> Text:
    t = Text()
    t.append(f"{o.schedule:<7} ", style="cyan")
    t.append(o.discipline, style="bold")
    t.append(f"  {nice(o.course)}", style="dim")
    if o.campus and o.campus != "CAMPUS SAMAMBAIA":
        t.append(f"  [{nice(o.campus.replace('CAMPUS ', ''))}]", style="magenta")
    return t


def _w(v: int | None) -> Text:
    if v is None:
        return Text("?", style="yellow")
    return Text(f"{v:+d}" if v else "0", style="green" if v > 0 else "red" if v < 0 else "dim")


class VimTable(DataTable):
    """A DataTable that moves like vim."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("g", "scroll_top", "First row", show=False),
        Binding("G", "scroll_bottom", "Last row", show=False),
        Binding("ctrl+d,ctrl+f", "page_down", "Page down", show=False),
        Binding("ctrl+u,ctrl+b", "page_up", "Page up", show=False),
    ]


class PathSuggester(Suggester):
    """Completes file and folder names as you type (accept with the right arrow)."""

    def __init__(self):
        super().__init__(use_cache=False, case_sensitive=True)

    async def get_suggestion(self, value: str) -> str | None:
        import glob
        import os
        if not value or any(c in value for c in "*?["):
            return None
        expanded = os.path.expanduser(value)
        hits = sorted(glob.glob(glob.escape(expanded) + "*"))
        if not hits:
            return None
        hit = hits[0] + ("/" if os.path.isdir(hits[0]) else "")
        return value + hit[len(expanded):]


class RulesScreen(ModalScreen[None]):
    """Read-only list of every rule in effect: options, bonuses, rules, groups."""

    BINDINGS = [Binding("escape,q,v", "dismiss", "Close"),
                Binding("j", "scroll(1)", "Down", show=False),
                Binding("k", "scroll(-1)", "Up", show=False)]
    CSS = """
    RulesScreen { align: center middle; }
    #rules-box { width: 90%; height: auto; max-height: 90%; border: thick $primary; padding: 0 2;
                 background: $surface; }
    """

    def __init__(self, lines: list[str]):
        super().__init__()
        self.lines = lines

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="rules-box"):
            yield Static(Text("\n".join(self.lines)))
            yield Label("[dim]R edits rules.toml · e edits this term's file · esc closes[/]")

    def action_scroll(self, step: int) -> None:
        self.query_one("#rules-box", VerticalScroll).scroll_relative(y=step, animate=False)


class ImportScreen(ModalScreen[str | None]):
    """Ask which files to import: a path, a folder or a shell glob."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    CSS = """
    ImportScreen { align: center middle; }
    #box { width: 90; height: auto; border: thick $primary; padding: 1 2; background: $surface; }
    #box Input { margin: 1 0; }
    #matches { color: $text-muted; height: auto; max-height: 8; }
    """

    def __init__(self, title: str = "Import PDFs", suffix: str = ".pdf"):
        super().__init__()
        self.title_text, self.suffix = title, suffix

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Label(f"[b]{self.title_text}[/b]  type the path: a file, a folder or a shell glob")
            yield Input(placeholder=f"path; ~, *, ?, [..] and ** work (e.g. ~/somewhere/*{self.suffix})",
                        id="pattern", suggester=PathSuggester())
            yield Static("", id="matches")
            yield Label("[dim]enter import · → complete path · esc cancel[/]")

    def on_mount(self) -> None:
        self._preview("")

    @on(Input.Changed, "#pattern")
    def _changed(self, ev: Input.Changed) -> None:
        self._preview(ev.value)

    def _preview(self, value: str) -> None:
        files, _ = pdfimport.expand([value], suffix=self.suffix) if value.strip() else ([], [])
        w = self.query_one("#matches", Static)
        kind = self.suffix.lstrip(".").upper()
        if not files:
            w.update(f"[yellow]No {kind} file matches yet.[/]" if value.strip() else "")
            return
        names = ", ".join(p.name for p in files[:12]) + (" …" if len(files) > 12 else "")
        w.update(f"{len(files)} {kind} file{'s' if len(files) != 1 else ''}: {names}")

    @on(Input.Submitted, "#pattern")
    def _submit(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


TABS = ["tab-rank", "tab-chosen", "tab-offers", "tab-unrated"]
PANE = {"tab-rank": "tab-rank", "tab-chosen": "chosen", "tab-offers": "offers",
        "tab-unrated": "unrated-scroll"}  # tab -> id of the widget the switcher shows
TAB_NAMES = ["Ranking", "Chosen", "Offerings", "Unrated"]


class TabLabel(Static):
    """'1 Ranking' in the bar: the open tab has an accent number and a bold label,
    the others are dimmed. Clicking one opens it."""

    def __init__(self, index: int, name: str, **kw):
        super().__init__("", **kw)
        self.index, self.label = index, name

    def on_mount(self) -> None:
        self.refresh_label(0)

    def refresh_label(self, active: int) -> None:
        n = self.index + 1
        if self.index == active:
            self.update(f"[b $accent]{n}[/] [b]{self.label}[/]")
        else:
            self.update(f"[dim]{n} {self.label}[/]")

    def on_click(self) -> None:
        self.app.action_goto_tab(self.index)


class Hint(Static):
    """'q Quit' / '? Keys' in the bar; clicking one is the same as the key."""

    def __init__(self, key: str, label: str, action: str, **kw):
        super().__init__(f"[b $accent]{key}[/] {label}", **kw)
        self.action_name = action

    def on_click(self) -> None:
        getattr(self.app, f"action_{self.action_name}")()


class EncargosApp(App):
    TITLE = "Encargos"
    CSS = """
    /* The only bar: tabs, then "? Keys  q Quit" on the right. The state sits at the
       bottom of the details panel on the Ranking tab; S also shows it in the bar. */
    #statusbar { dock: bottom; height: 1; background: $panel; }
    .tab-label { width: auto; padding: 0 1; }
    .tab-label:hover, .hint:hover { background: $boost; }
    #bar-status { width: 1fr; padding: 0 1 0 2; color: $text-muted; }
    .hint { width: auto; padding: 0 1; }
    ContentSwitcher { height: 1fr; }
    ContentSwitcher > * { height: 1fr; }
    #combos { width: 3fr; }
    #detail { width: 2fr; border-left: solid $primary; padding: 0 1; }
    #detail-scroll { height: 1fr; }
    #status { height: auto; border-top: solid $panel-lighten-2; color: $text-muted; }
    #unrated { padding: 1 2; }
    """
    # The footer shows only "?"; ? lists every key.
    BINDINGS = [
        Binding("question_mark", "toggle_keys", "Show / hide all keys", show=False),
        Binding("space,m", "choose", "Choose", show=False),
        Binding("x", "export", "Export CSV", show=False),
        Binding("q", "quit", "Quit", show=False),
        Binding("s", "edit_settings", "Settings: term, weekly hours, distinct (vim)", show=False),
        Binding("S", "toggle_state", "Show / hide the state line in the bar on every tab",
                show=False),
        Binding("l", "tab(1)", "Next tab (wraps around)", show=False),
        Binding("h", "tab(-1)", "Previous tab (wraps around)", show=False),
        Binding("1", "goto_tab(0)", "Ranking tab", show=False),
        Binding("2", "goto_tab(1)", "Chosen tab", show=False),
        Binding("3", "goto_tab(2)", "Offerings tab", show=False),
        Binding("4", "goto_tab(3)", "Unrated tab", show=False),
        Binding("n", "section(1)", "Next section of Ranking (Evening, Aparecida...)", show=False),
        Binding("N", "section(-1)", "Previous section of Ranking", show=False),
        Binding("J", "detail(1)", "Scroll details down", show=False),
        Binding("K", "detail(-1)", "Scroll details up", show=False),
        Binding("w", "edit_weights", "Weights of what's highlighted (vim)", show=False),
        Binding("e", "edit_prefs", "Edit preferences (vim)", show=False),
        Binding("o", "edit_offerings(False)", "Edit offerings (vim)", show=False),
        Binding("O", "edit_offerings(True)", "Fix flagged offerings (vim)", show=False),
        Binding("a", "accept", "Accept flagged row", show=False),
        Binding("f", "edit_fixes", "Edit fixes.toml (vim)", show=False),
        Binding("v", "view_rules", "View every rule in effect (bonuses, penalties, options)",
                show=False),
        Binding("R", "edit_rules", "Edit your rules: bonuses and penalties, every term (vim)",
                show=False),
        Binding("i", "import_pdfs", "Import PDFs (path or glob)", show=False),
        Binding("I", "import_prefs", "Import older preference files (path or glob)", show=False),
        Binding("d", "toggle_distinct", "Toggle distinct only", show=False),
        Binding("C", "clear_choices", "Clear all choices for this term", show=False),
        Binding("plus,equals_sign", "load(1)", "Weekly hours +1", show=False),
        Binding("minus", "load(-1)", "Weekly hours -1", show=False),
        Binding("t", "term(1)", "Next term", show=False),
        Binding("T", "term(-1)", "Previous term", show=False),
        Binding("r", "refresh_all", "Reload", show=False),
    ]

    def __init__(self, paths: Paths, term: str | None = None, load: int | None = None):
        super().__init__()
        self.paths = paths
        self.con = db.connect(paths)
        saved_term = db.get_setting(self.con, "term")
        self.term = term or (saved_term if saved_term and valid_term(saved_term) else None) \
            or self._default_term()
        saved_load = db.get_setting(self.con, "load")
        self.load_hours = load or (int(saved_load) if saved_load and not term else None)
        self.distinct = db.get_setting(self.con, "distinct", "1") == "1"
        self.state_in_bar = db.get_setting(self.con, "state_in_bar", "0") == "1"
        self._msgs: list[str] = []
        self.combos: list[Combo] = []
        self.ranking = None
        self.shown: list[Combo | None] = []  # one per Ranking row; None = section title
        self.labels: list[str] = []
        self.prefs: Prefs | None = None

    @property
    def active_tab(self) -> str:
        current = self.query_one(ContentSwitcher).current
        return next(t for t, pane in PANE.items() if pane == current)

    # ---------- layout ----------
    def compose(self) -> ComposeResult:
        with ContentSwitcher(initial="tab-rank"):
            with Horizontal(id="tab-rank"):
                yield VimTable(id="combos", cursor_type="row", zebra_stripes=True)
                with Vertical(id="detail"):
                    with VerticalScroll(id="detail-scroll"):
                        yield Static("", id="detail-body")
                    yield Static("", id="status")
            yield VimTable(id="chosen", cursor_type="row", zebra_stripes=True)
            yield VimTable(id="offers", cursor_type="row", zebra_stripes=True)
            with VerticalScroll(id="unrated-scroll"):
                yield Static("", id="unrated")
        with Horizontal(id="statusbar"):
            for i, name in enumerate(TAB_NAMES):
                yield TabLabel(i, name, classes="tab-label")
            yield Static("", id="bar-status")
            yield Hint("?", "Keys", "toggle_keys", id="keys-hint", classes="hint")
            yield Hint("q", "Quit", "quit", classes="hint")

    def on_mount(self) -> None:
        wanted = theme()
        if wanted:
            if wanted in self.available_themes:
                self.theme = wanted
            else:
                names = ", ".join(sorted(self.available_themes))
                self.notify(f"ENCARGOS_THEME={wanted!r} is not a theme. Try one of: {names}",
                            severity="warning", timeout=12)
        self.query_one("#combos", DataTable).add_columns("#", "✓", "Score", "Classes", "Hours", "Combination")
        self.query_one("#chosen", DataTable).add_columns("#", "Score", "Hours", "Combination")
        self.query_one("#offers", DataTable).add_columns(
            "Pos", "Use", "Campus", "Discipline", "Course", "Schedule", "h", "Score", "Flags")
        if not db.terms(self.con) and any(self.paths.pdf_dir.glob("*.pdf")):
            self._import(sorted(self.paths.pdf_dir.glob("*.pdf")))
        else:
            db.rebuild(self.con, self.paths)
        self.refresh_all()
        self.query_one("#combos", DataTable).focus()

    # ---------- data ----------
    def _known_terms(self) -> list[str]:
        ts = set(db.terms(self.con)) | {p.stem for p in self.paths.prefs_dir.glob("*.toml")}
        return sorted(ts)

    def _default_term(self) -> str:
        ts = db.terms(self.con)
        nxt = next_term(current_term())
        if nxt in ts:
            return nxt
        return ts[-1] if ts else current_term()

    def refresh_all(self) -> None:
        self.prefs = None
        offs = db.offerings(self.con, self.term)
        ppath = self.paths.prefs(self.term)
        msg = []
        if ppath.is_file():
            try:
                self.prefs = Prefs.load(ppath, self.paths.rules)
            except Exception as exc:  # bad TOML or rule: show it, don't crash
                msg.append(f"[red]Can't read {ppath.name}: {escape(str(exc))}[/]")
                self.notify(str(exc), severity="error", timeout=10)
        else:
            msg.append(f"No preferences for this term yet: press [b]e[/] to create {ppath.name}")
        if not offs:
            msg.append("No offerings for this term: press [b]i[/] to import its PDF")
        if self.load_hours is None:
            self.load_hours = (self.prefs.options.get("LOAD", 12) if self.prefs else 12)
        self._save_session()

        self.combos = []
        self.ranking = None
        if self.prefs and offs:
            r = rank(offs, self.prefs, self.load_hours)
            self.ranking = r
            self.combos = r.combos
            if r.truncated:
                msg.append("[yellow]Too many combinations; showing the first ones found[/]")
        self.flagged = sum(1 for o in offs if o.flagged)
        self._msgs = msg
        self._fill_combos()
        self._fill_chosen()
        self._fill_offers(offs)
        self._fill_unrated(offs)

    @property
    def target(self) -> int:
        return self.prefs.options.get("CHOICES", 8) if self.prefs else 8

    def _save_session(self) -> None:
        db.set_setting(self.con, "term", self.term)
        db.set_setting(self.con, "load", str(self.load_hours))
        db.set_setting(self.con, "distinct", "1" if self.distinct else "0")

    def _update_status(self) -> None:
        """The state: a small table at the bottom of the Ranking details panel, and,
        after S, one line in the bar on the other tabs too."""
        n = len(choices.chosen(self.con, self.term))
        flagged = getattr(self, "flagged", 0)
        term = f"{self.term[:4]}-{int(self.term[4:])}"
        view = "distinct" if self.distinct else "all combinations"
        rows = [("Term", term), ("Weekly hours", str(self.load_hours)), ("Showing", view),
                ("Chosen", f"{n} of {self.target}")]
        if flagged:
            rows.append(("Flagged", Text(str(flagged), style="yellow")))
        tab = Table(box=None, show_header=False, pad_edge=False)
        tab.add_column(style="dim")
        tab.add_column()
        for k, v in rows:
            tab.add_row(k, v)
        self.query_one("#status", Static).update(tab)
        line = ""
        if self.state_in_bar and self.query_one(ContentSwitcher).current != PANE["tab-rank"]:
            parts = [term, f"{self.load_hours}h/week", view, f"chosen {n}/{self.target}"]
            if flagged:
                parts.append(f"{flagged} flagged")
            line = " · ".join(parts)
        self.query_one("#bar-status", Static).update(line)


    def _fill_chosen(self) -> None:
        t = self.query_one("#chosen", DataTable)
        t.clear()
        self.chosen_items = []
        if self.prefs:
            try:
                known = {self.load_hours: self.ranking} if self.ranking else None
                self.chosen_items = choices.resolve(self.con, self.paths, self.term, known)
            except FileNotFoundError:
                pass
        for i, (c, load, sig) in enumerate(self.chosen_items, 1):
            if c is None:
                t.add_row(str(i), "", f"{load}", Text(f"no longer valid ({sig})", style="red"),
                          key=sig)
            else:
                t.add_row(str(i), Text(str(c.score), style="bold"), str(c.hours),
                          Text("\n").join(_short(o) for o in c.classes),
                          key=sig, height=len(c.classes))
        self._update_status()

    def _fill_combos(self) -> None:
        t = self.query_one("#combos", DataTable)
        t.clear()
        pick = (lambda cs, cap: distinct(cs)) if self.distinct else (lambda cs, cap: cs[:cap])
        sections = [("", pick(self.combos, MAX_ROWS))]
        if self.ranking:
            # "If I had to teach one of these": best combinations with at least one class
            # of each group (evening, Aparecida...), ranked with the same weights.
            sections += [(name, pick(cs, GROUP_ROWS)) for name, cs in self.ranking.groups]
        picked = choices.chosen(self.con, self.term)
        self.shown, self.labels = [], []
        for name, combos in sections:
            if name:
                self.shown.append(None)
                self.labels.append(name)
                t.add_row("", "", "", "", "", Text(
                    f"── Best with at least one {name} class"
                    + ("" if combos else ": none fits this load") + " ──",
                    style="bold yellow"), key=f"section-{name}")
            for i, c in enumerate(combos, 1):
                mark = Text("✓", style="bold green") if choices.signature(c) in picked else ""
                t.add_row(str(i), mark, Text(str(c.score), style="bold"), str(len(c.classes)),
                          str(c.hours), Text("\n").join(_short(o) for o in c.classes),
                          key=f"{name}-{i}", height=len(c.classes))
                self.shown.append(c)
                self.labels.append(f"{name} #{i}" if name else f"#{i}")
        if not any(self.shown):
            self.query_one("#detail-body", Static).update(
                "\n\n".join(self._msgs) or "No combination fits this load.")
        else:
            t.move_cursor(row=0)
            self._show_detail(0)

    def _fill_offers(self, offs) -> None:
        t = self.query_one("#offers", DataTable)
        t.clear()
        for o in offs:
            score = self.prefs.class_score(o)[0] if self.prefs and o.rankable else None
            flags = "; ".join(o.issues)
            t.add_row(o.pos, "y" if o.use else Text("n", style="red"), o.campus,
                      o.discipline or Text("?", style="red"), o.course or Text("?", style="red"),
                      o.schedule, str(o.hours or ""), "" if score is None else _w(score),
                      Text(flags, style="yellow" if o.flagged else "dim"), key=o.pos)

    def _fill_unrated(self, offs) -> None:
        w = self.query_one("#unrated", Static)
        if not self.prefs:
            w.update("No preference file for this term.")
            return
        un = self.prefs.unrated(offs)
        if not any(un.values()):
            w.update("Every campus, course, discipline and schedule in this term has a weight.")
            return
        lines = ["These count as 0. Press [b]e[/] to give them a weight.\n"]
        for kind, names in un.items():
            if names:
                lines.append(f"[b][{kind}][/b]")
                lines += [f'  "{n}"' for n in names]
                lines.append("")
        w.update("\n".join(lines))

    def _show_detail(self, idx: int) -> None:
        if not (0 <= idx < len(self.shown)):
            return
        c = self.shown[idx]
        if c is None:
            name = self.labels[idx]
            n = len(next((cs for g, cs in self.ranking.groups if g == name), []))
            self.query_one("#detail-body", Static).update(
                f"[b]If you had to teach one {name} class[/b]\n\n"
                f"The best combinations with at least one {name} class, ranked with your "
                f"weights. Those classes count even when their score is below the minimum.\n\n"
                f"{n} combinations found. Groups are set by [b]\\[\\[REQUIRE]][/b] in the "
                f"preference file (default: Evening and Aparecida).")
            return
        tab = Table(box=None, pad_edge=False, show_header=True, header_style="bold")
        for col in ("Class", "Campus", "Course", "Disc.", "Sched.", "Total"):
            tab.add_column(col)
        for o in c.classes:
            total, parts = self.prefs.class_score(o)
            tab.add_row(
                Text(f"{o.discipline}\n{nice(o.course)}\n{nice(o.campus)}\n"
                     f"{schedule.describe(o.schedule)}"),
                _w(parts["CAMPUS"]), _w(parts["CURSO"]), _w(parts["DISCIPLINA"]),
                _w(parts["HORARIO"]), Text(str(total), style="bold"))
        bon = Table(box=None, show_header=False, pad_edge=False)
        bon.add_column()
        bon.add_column(justify="right")
        bon.add_row("Classes", str(c.base))
        for name, v in c.bonuses:
            bon.add_row(name.replace("_", " ").lower(), _w(v))
        bon.add_row(Text("Score", style="bold"), Text(str(c.score), style="bold"))
        from rich.console import Group
        self.query_one("#detail-body", Static).update(
            Group(Text(f"{self.labels[idx]}  ·  {c.hours}h in {len(c.classes)} classes\n", style="bold"),
                  tab, Text(""), bon))

    # ---------- events ----------
    @on(DataTable.RowHighlighted, "#combos")
    def _row(self, ev: DataTable.RowHighlighted) -> None:
        self._show_detail(ev.cursor_row)

    # ---------- actions ----------
    def _vim(self, fn):
        """Hand the terminal to vim, then come back."""
        try:
            try:
                with self.suspend():
                    return fn()
            except SuspendNotSupported:  # e.g. headless or web driver
                return fn()
        except Exception as exc:
            self.notify(str(exc), severity="error", timeout=8)

    def action_edit_prefs(self) -> None:
        path = self.paths.prefs(self.term)
        if not path.is_file():
            base = self._previous_prefs()
            added = seed(path, base, db.offerings(self.con, self.term))
            n = sum(len(v) for v in added.values())
            self.notify(f"Created {path.name}" + (f" from {base.name}" if base else "")
                        + (f", {n} new names at 0" if n else ""))
        self._vim(lambda: editing.run_editor(path))
        db.rebuild(self.con, self.paths)  # names in the preferences count as known
        self.refresh_all()

    def _ensure_prefs(self) -> bool:
        path = self.paths.prefs(self.term)
        if path.is_file():
            return True
        base = self._previous_prefs()
        seed(path, base, db.offerings(self.con, self.term))
        self.notify(f"Created {path.name}" + (f" from {base.name}" if base else ""))
        return True

    def _highlighted_items(self):
        """(kind, name) pairs for what the cursor is on, and a short description."""
        def of(o):
            return [("CAMPUS", o.campus), ("CURSO", o.course),
                    ("DISCIPLINA", o.discipline), ("HORARIO", o.schedule)]
        tab = self.active_tab
        if tab in ("tab-rank", "tab-chosen"):
            c, _ = self._combo_under_cursor()
            if c is None:
                return [], ""
            return [i for o in c.classes for i in of(o)], "the highlighted combination"
        if tab == "tab-offers":
            t = self.query_one("#offers", DataTable)
            if not t.row_count:
                return [], ""
            pos = t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value
            o = next((x for x in db.offerings(self.con, self.term) if x.pos == pos), None)
            return (of(o), f"{o.label()} ({o.pos})") if o else ([], "")
        un = self.prefs.unrated(db.offerings(self.con, self.term)) if self.prefs else {}
        return [(k, n) for k, ns in un.items() for n in ns], "every unrated name this term"

    def action_edit_weights(self) -> None:
        """Edit just the weights behind the highlighted row, in vim."""
        self._ensure_prefs()
        self.prefs = Prefs.load(self.paths.prefs(self.term), self.paths.rules)
        items, what = self._highlighted_items()
        if not items:
            self.notify("Nothing to weigh here: highlight a combination or an offering.")
            return
        n = self._vim(lambda: editing.edit_weights(self.prefs, items, what))
        if n:
            self.notify(f"Saved {n} weight{'s' if n != 1 else ''} to {self.paths.prefs(self.term).name}")
            db.rebuild(self.con, self.paths)
            self.refresh_all()

    def _previous_prefs(self):
        older = sorted(p for p in self.paths.prefs_dir.glob("*.toml") if p.stem < self.term)
        return older[-1] if older else None

    def action_edit_offerings(self, issues_only: bool) -> None:
        n = self._vim(lambda: editing.edit_offerings(self.con, self.paths, self.term, issues_only))
        if n:
            self.notify(f"{n} offerings have your edits")
        self.refresh_all()

    def action_edit_fixes(self) -> None:
        self._vim(lambda: editing.run_editor(self.paths.fixes))
        try:
            db.rebuild(self.con, self.paths)
        except Exception as exc:
            self.notify(f"fixes.toml: {exc}", severity="error", timeout=8)
        self.refresh_all()

    def action_view_rules(self) -> None:
        if not self.prefs:
            self.notify("No preference file for this term yet: press e to create it.")
            return
        from .rules import describe
        self.push_screen(RulesScreen(describe(self.prefs, self.load_hours)))

    def action_edit_rules(self) -> None:
        if self._vim(lambda: editing.edit_rules(self.paths.rules)):
            self.refresh_all()
            n = len(self.prefs.rules) if self.prefs else 0
            self.notify(f"Rules saved: {n} on" if self.prefs else "Rules saved")

    def action_import_pdfs(self) -> None:
        """Ask for a path or glob, then import the PDFs it matches."""
        self.push_screen(ImportScreen(), self._import_pattern)

    def _import_pattern(self, pattern: str | None) -> None:
        if not pattern:
            return
        pdfs, _ = pdfimport.expand([pattern])
        if not pdfs:
            self.notify(f"No PDF matches {pattern}", severity="warning")
            return
        self._import(pdfs)

    def action_import_prefs(self) -> None:
        """Bring in older <term>.toml preference files."""
        self.push_screen(ImportScreen("Import preference files", ".toml"),
                         self._import_prefs_pattern)

    def _import_prefs_pattern(self, pattern: str | None) -> None:
        from .prefs import describe_import, import_prefs
        if not pattern:
            return
        files, _ = pdfimport.expand([pattern], suffix=".toml")
        if not files:
            self.notify(f"No TOML file matches {pattern}", severity="warning")
            return
        results = [import_prefs(f, self.paths.prefs_dir) for f in files]
        bad = any(r.action == "skipped" for r in results)
        self.notify("\n".join(describe_import(r) for r in results),
                    title="Preferences", severity="warning" if bad else "information",
                    timeout=15)
        if any(r.action != "skipped" for r in results):
            db.rebuild(self.con, self.paths)
            self.refresh_all()

    def _import(self, pdfs) -> None:
        done = []
        for pdf in pdfs:
            try:
                term, n = pdfimport.import_pdf(self.con, self.paths, pdf)
                done.append(f"{term} ({n})")
            except Exception as exc:
                self.notify(f"{pdf.name}: {exc}", severity="error", timeout=8)
        if done:
            self.notify("Imported " + ", ".join(done))
        if self.is_mounted:
            self.refresh_all()

    def action_accept(self) -> None:
        """Accept the highlighted flagged row in the Offerings tab as it is."""
        if self.active_tab != "tab-offers":
            self.notify("Go to the Offerings tab and highlight a flagged row first.")
            return
        t = self.query_one("#offers", DataTable)
        if not t.row_count:
            return
        pos = t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value
        o = next((x for x in db.offerings(self.con, self.term) if x.pos == pos), None)
        if o is None or not o.flagged:
            self.notify(f"{pos} has no flags to accept.")
            return
        if not o.acceptable:
            self.notify(f"{pos} is missing a name; fill it in with o or O.", severity="warning")
            return
        editing.accept(self.con, self.paths, self.term, [pos])
        self.notify(f"Accepted {pos}: {o.discipline} / {o.course}")
        row = t.cursor_row
        self.refresh_all()
        t.move_cursor(row=min(row + 1, t.row_count - 1))

    def _combo_under_cursor(self):
        if self.active_tab == "tab-rank":
            t = self.query_one("#combos", DataTable)
            if t.row_count and 0 <= t.cursor_row < len(self.shown) \
                    and self.shown[t.cursor_row] is not None:
                return self.shown[t.cursor_row], self.load_hours
        elif self.active_tab == "tab-chosen":
            t = self.query_one("#chosen", DataTable)
            if t.row_count and 0 <= t.cursor_row < len(self.chosen_items):
                c, load, sig = self.chosen_items[t.cursor_row]
                return c, load
        return None, None

    def action_toggle_keys(self) -> None:
        """? shows the keys panel; ? again hides it."""
        if self.screen.query("HelpPanel"):
            self.action_hide_help_panel()
        else:
            self.action_show_help_panel()

    def action_choose(self) -> None:
        """Mark the highlighted combination as chosen, or unmark it."""
        c, load = self._combo_under_cursor()
        if c is None:
            self.notify("Highlight a combination in Ranking or Chosen first.")
            return
        now = choices.toggle(self.con, self.term, load, c)
        n = len(choices.chosen(self.con, self.term))
        # the same combination can sit in several Ranking sections: mark them all,
        # whichever tab you chose or un-chose it from
        if load == self.load_hours:
            self._set_mark(choices.signature(c), now)
        if self.active_tab == "tab-rank":
            t = self.query_one("#combos", DataTable)
            if t.cursor_row + 1 < t.row_count:
                t.move_cursor(row=t.cursor_row + 1)
        if n == self.target and now:
            self.notify(f"{n} combinations chosen. Press x to export them.")
        self._fill_chosen()

    def _set_mark(self, sig: str, on: bool) -> None:
        t = self.query_one("#combos", DataTable)
        for row, c in enumerate(self.shown):
            if c is not None and choices.signature(c) == sig:
                t.update_cell_at((row, 1), Text("✓", style="bold green") if on else "",
                                 update_width=True)

    def action_clear_choices(self) -> None:
        choices.clear(self.con, self.term)
        self.notify("Cleared this term's choices.")
        self._fill_combos()
        self._fill_chosen()

    def action_export(self) -> None:
        if not choices.chosen(self.con, self.term):
            self.notify("Nothing chosen yet: highlight a combination and press space.")
            return
        try:
            path, n, skipped = choices.export_csv(self.con, self.paths, self.term)
        except Exception as exc:
            self.notify(f"Export failed: {exc}", severity="error", timeout=8)
            return
        msg = f"Exported {n} combinations to {path}"
        if skipped:
            msg += f" ({skipped} no longer valid, left out)"
        if n < self.target:
            msg += f". You chose {n} of {self.target}."
        self.notify(msg, timeout=8)

    def action_tab(self, step: int) -> None:
        """h / l: previous / next tab, wrapping from Unrated to Ranking and back."""
        i = (TABS.index(self.active_tab) + step) % len(TABS)
        self.action_goto_tab(i)

    def action_goto_tab(self, i: int) -> None:
        self.query_one(ContentSwitcher).current = PANE[TABS[i]]
        for lbl in self.query(TabLabel):
            lbl.refresh_label(i)
        target = {"tab-rank": "#combos", "tab-chosen": "#chosen",
                  "tab-offers": "#offers", "tab-unrated": "#unrated-scroll"}[TABS[i]]
        self.query_one(target).focus()
        self._update_status()

    def action_section(self, step: int) -> None:
        """n / N: jump to the next / previous section of Ranking, wrapping around."""
        if self.active_tab != "tab-rank" or not self.shown:
            return
        starts = [0] + [i for i, c in enumerate(self.shown) if c is None]
        t = self.query_one("#combos", DataTable)
        row = t.cursor_row
        if step > 0:
            nxt = next((s for s in starts if s > row), starts[0])
        else:
            cur = max(s for s in starts if s <= row)
            nxt = max((s for s in starts if s < cur), default=starts[-1])
        t.move_cursor(row=nxt)

    def action_toggle_state(self) -> None:
        self.state_in_bar = not self.state_in_bar
        db.set_setting(self.con, "state_in_bar", "1" if self.state_in_bar else "0")
        self._update_status()

    def action_detail(self, step: int) -> None:
        self.query_one("#detail-scroll", VerticalScroll).scroll_relative(y=3 * step, animate=False)

    def action_term(self, step: int) -> None:
        ts = self._known_terms()
        if self.term in ts:
            i = min(max(ts.index(self.term) + step, 0), len(ts) - 1)
            if ts[i] != self.term:
                self.term, self.load_hours = ts[i], None
                self.refresh_all()

    def action_toggle_distinct(self) -> None:
        self.distinct = not self.distinct
        self._save_session()
        self._fill_combos()
        self._update_status()

    def action_load(self, step: int) -> None:
        new = min(max(LOADS[0], (self.load_hours or 12) + step), LOADS[-1])
        if new != self.load_hours:
            self.load_hours = new
            self.refresh_all()

    def action_edit_settings(self) -> None:
        """Term, weekly hours and distinct-only, edited in vim."""
        current = {"term": self.term, "load": self.load_hours, "distinct": self.distinct}
        new = self._vim(lambda: editing.edit_settings(current, self._known_terms(), LOADS))
        if not new or new == current:
            return
        term_changed = new["term"] != self.term
        self.term, self.load_hours, self.distinct = new["term"], new["load"], new["distinct"]
        if term_changed and new["load"] == current["load"]:
            self.load_hours = None  # take the new term's LOAD option
        self.refresh_all()

    def action_refresh_all(self) -> None:
        self.refresh_all()

