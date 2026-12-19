"""Textual interface."""

from __future__ import annotations

from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.suggester import Suggester
from textual.widgets import (DataTable, Footer, Header, Input, Label, Select, Static, Switch,
                             TabbedContent, TabPane)

from . import choices, db, editing, pdfimport, schedule
from .config import Paths, current_term, next_term, theme
from .prefs import Prefs, seed
from .rank import Combo, distinct, rank

MAX_ROWS = 500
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


class ImportScreen(ModalScreen[str | None]):
    """Ask which PDFs to import: a path, a folder or a shell glob."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    CSS = """
    ImportScreen { align: center middle; }
    #box { width: 90; height: auto; border: thick $primary; padding: 1 2; background: $surface; }
    #box Input { margin: 1 0; }
    #matches { color: $text-muted; height: auto; max-height: 8; }
    """

    def __init__(self, initial: str):
        super().__init__()
        self.initial = initial

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Label("[b]Import PDFs[/b]  a file, folder or shell glob, e.g. ~/downloads/*.pdf")
            yield Input(value=self.initial, id="pattern", suggester=PathSuggester())
            yield Static("", id="matches")
            yield Label("[dim]enter import · → complete path · esc cancel[/]")

    def on_mount(self) -> None:
        self._preview(self.initial)

    @on(Input.Changed, "#pattern")
    def _changed(self, ev: Input.Changed) -> None:
        self._preview(ev.value)

    def _preview(self, value: str) -> None:
        pdfs, _ = pdfimport.expand([value]) if value.strip() else ([], [])
        w = self.query_one("#matches", Static)
        if not pdfs:
            w.update("[yellow]No PDF matches yet.[/]")
            return
        names = ", ".join(p.name for p in pdfs[:12]) + (" …" if len(pdfs) > 12 else "")
        w.update(f"{len(pdfs)} PDF{'s' if len(pdfs) != 1 else ''}: {names}")

    @on(Input.Submitted, "#pattern")
    def _submit(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


TABS = ["tab-rank", "tab-chosen", "tab-offers", "tab-unrated"]


class EncargosApp(App):
    TITLE = "Encargos"
    CSS = """
    #bar { height: 3; padding: 0 1; }
    #bar Label { padding: 1 1 0 2; }
    #bar Select { width: 18; }
    #term { width: 16; }
    #status { width: 1fr; padding: 1 2 0 2; color: $text-muted; }
    TabbedContent { height: 1fr; }
    TabPane { height: 1fr; padding: 0; }
    TabPane > Horizontal { height: 1fr; }
    #combos { width: 3fr; }
    #detail { width: 2fr; border-left: solid $primary; padding: 0 1; }
    #unrated { padding: 1 2; }
    """
    # Only a few keys show in the footer; ^p > Keys lists them all.
    BINDINGS = [
        Binding("space,m", "choose", "Choose"),
        Binding("x", "export", "Export CSV"),
        Binding("q", "quit", "Quit"),
        Binding("question_mark", "toggle_keys", "Show / hide all keys", show=False),
        Binding("l", "tab(1)", "Next tab", show=False),
        Binding("h", "tab(-1)", "Previous tab", show=False),
        Binding("J", "detail(1)", "Scroll details down", show=False),
        Binding("K", "detail(-1)", "Scroll details up", show=False),
        Binding("e", "edit_prefs", "Edit preferences (vim)", show=False),
        Binding("o", "edit_offerings(False)", "Edit offerings (vim)", show=False),
        Binding("O", "edit_offerings(True)", "Fix flagged offerings (vim)", show=False),
        Binding("a", "accept", "Accept flagged row", show=False),
        Binding("f", "edit_fixes", "Edit fixes.toml (vim)", show=False),
        Binding("i", "import_pdfs", "Import PDFs (path or glob)", show=False),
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
        self.term = term or self._default_term()
        self.load_hours = load
        self.combos: list[Combo] = []
        self.shown: list[Combo] = []
        self.prefs: Prefs | None = None

    # ---------- layout ----------
    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="bar"):
            yield Label("Term")
            yield Select([], id="term", allow_blank=True)
            yield Label("Weekly hours")
            yield Select([(f"{h}h", h) for h in LOADS], id="load", allow_blank=False,
                         value=self.load_hours or 12)
            yield Label("Distinct only")
            yield Switch(value=True, id="distinct")
            yield Static("", id="status")
        with TabbedContent(initial="tab-rank"):
            with TabPane("Ranking", id="tab-rank"):
                with Horizontal():
                    yield VimTable(id="combos", cursor_type="row", zebra_stripes=True)
                    with VerticalScroll(id="detail"):
                        yield Static("", id="detail-body")
            with TabPane("Chosen", id="tab-chosen"):
                yield VimTable(id="chosen", cursor_type="row", zebra_stripes=True)
            with TabPane("Offerings", id="tab-offers"):
                yield VimTable(id="offers", cursor_type="row", zebra_stripes=True)
            with TabPane("Unrated", id="tab-unrated"):
                with VerticalScroll():
                    yield Static("", id="unrated")
        yield Footer()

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
        self._fill_terms()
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

    def _fill_terms(self) -> None:
        sel = self.query_one("#term", Select)
        ts = self._known_terms()
        if self.term not in ts:
            ts.append(self.term)
        sel.set_options([(f"{t[:4]}-{int(t[4:])}", t) for t in sorted(ts)])
        sel.value = self.term

    def refresh_all(self) -> None:
        self.prefs = None
        offs = db.offerings(self.con, self.term)
        ppath = self.paths.prefs(self.term)
        msg = []
        if ppath.is_file():
            try:
                self.prefs = Prefs.load(ppath)
            except Exception as exc:  # bad TOML: show it, don't crash
                msg.append(f"[red]Can't read {ppath.name}: {exc}[/]")
        else:
            msg.append(f"No preferences for this term yet: press [b]e[/] to create {ppath.name}")
        if not offs:
            msg.append("No offerings for this term: press [b]i[/] to import its PDF")
        if self.load_hours is None:
            self.load_hours = (self.prefs.options.get("LOAD", 12) if self.prefs else 12)
            self.query_one("#load", Select).value = self.load_hours

        self.combos = []
        if self.prefs and offs:
            r = rank(offs, self.prefs, self.load_hours)
            self.combos = r.combos
            if r.truncated:
                msg.append("[yellow]Too many combinations; showing the first ones found[/]")
        flagged = sum(1 for o in offs if o.flagged)
        if flagged:
            msg.append(f"[yellow]{flagged} flagged offerings[/] (O to fix)")
        self._msgs = msg
        self.sub_title = f"{self.term[:4]}-{int(self.term[4:])} · {self.load_hours}h/week"
        self._fill_combos()
        self._fill_chosen()
        self._fill_offers(offs)
        self._fill_unrated(offs)

    @property
    def target(self) -> int:
        return self.prefs.options.get("CHOICES", 8) if self.prefs else 8

    def _update_status(self) -> None:
        n = len(choices.chosen(self.con, self.term))
        style = "green" if n >= self.target else "cyan"
        parts = [f"[{style}]Chosen {n} of {self.target}[/]", *self._msgs]
        self.query_one("#status", Static).update("   ".join(parts))

    def _fill_chosen(self) -> None:
        t = self.query_one("#chosen", DataTable)
        t.clear()
        self.chosen_items = []
        if self.prefs:
            try:
                self.chosen_items = choices.resolve(self.con, self.paths, self.term)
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
        only_distinct = self.query_one("#distinct", Switch).value
        self.shown = distinct(self.combos) if only_distinct else self.combos[:MAX_ROWS]
        picked = choices.chosen(self.con, self.term)
        for i, c in enumerate(self.shown, 1):
            mark = Text("✓", style="bold green") if choices.signature(c) in picked else ""
            t.add_row(str(i), mark, Text(str(c.score), style="bold"), str(len(c.classes)),
                      str(c.hours), Text("\n").join(_short(o) for o in c.classes),
                      key=str(i), height=len(c.classes))
        if not self.shown:
            self.query_one("#detail-body", Static).update(
                "No combination fits this load." if self.prefs else "")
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
            Group(Text(f"#{idx + 1}  ·  {c.hours}h in {len(c.classes)} classes\n", style="bold"),
                  tab, Text(""), bon))

    # ---------- events ----------
    @on(DataTable.RowHighlighted, "#combos")
    def _row(self, ev: DataTable.RowHighlighted) -> None:
        self._show_detail(ev.cursor_row)

    @on(Select.Changed, "#term")
    def _term(self, ev: Select.Changed) -> None:
        if isinstance(ev.value, str) and ev.value != self.term:
            self.term = ev.value
            self.load_hours = None
            self.refresh_all()

    @on(Select.Changed, "#load")
    def _load(self, ev: Select.Changed) -> None:
        if isinstance(ev.value, int) and ev.value != self.load_hours:
            self.load_hours = ev.value
            self.refresh_all()

    @on(Switch.Changed, "#distinct")
    def _distinct(self, _ev) -> None:
        self._fill_combos()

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

    def action_import_pdfs(self) -> None:
        """Ask for a path or glob, then import the PDFs it matches."""
        last = db.get_setting(self.con, "import_pattern") or str(self.paths.pdf_dir / "*.pdf")
        self.push_screen(ImportScreen(last), self._import_pattern)

    def _import_pattern(self, pattern: str | None) -> None:
        if not pattern:
            return
        pdfs, _ = pdfimport.expand([pattern])
        if not pdfs:
            self.notify(f"No PDF matches {pattern}", severity="warning")
            return
        db.set_setting(self.con, "import_pattern", pattern)
        self._import(pdfs)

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
            self._fill_terms()
            self.refresh_all()

    def action_accept(self) -> None:
        """Accept the highlighted flagged row in the Offerings tab as it is."""
        tabs = self.query_one(TabbedContent)
        if tabs.active != "tab-offers":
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
        tabs = self.query_one(TabbedContent)
        if tabs.active == "tab-rank":
            t = self.query_one("#combos", DataTable)
            if t.row_count and 0 <= t.cursor_row < len(self.shown):
                return self.shown[t.cursor_row], self.load_hours
        elif tabs.active == "tab-chosen":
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
        tabs = self.query_one(TabbedContent)
        if tabs.active == "tab-rank":
            t = self.query_one("#combos", DataTable)
            row = t.cursor_row
            t.update_cell_at((row, 1), Text("✓", style="bold green") if now else "", update_width=True)
            if row + 1 < t.row_count:
                t.move_cursor(row=row + 1)
        if n == self.target and now:
            self.notify(f"{n} combinations chosen. Press x to export them.")
        self._fill_chosen()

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
        tabs = self.query_one(TabbedContent)
        i = (TABS.index(tabs.active) + step) % len(TABS)
        tabs.active = TABS[i]
        target = {"tab-rank": "#combos", "tab-chosen": "#chosen", "tab-offers": "#offers"}.get(TABS[i])
        if target:
            self.query_one(target).focus()

    def action_detail(self, step: int) -> None:
        self.query_one("#detail", VerticalScroll).scroll_relative(y=3 * step, animate=False)

    def action_term(self, step: int) -> None:
        ts = self._known_terms()
        if self.term in ts:
            i = min(max(ts.index(self.term) + step, 0), len(ts) - 1)
            self.query_one("#term", Select).value = ts[i]

    def action_toggle_distinct(self) -> None:
        sw = self.query_one("#distinct", Switch)
        sw.value = not sw.value

    def action_load(self, step: int) -> None:
        sel = self.query_one("#load", Select)
        new = min(max(LOADS[0], (self.load_hours or 12) + step), LOADS[-1])
        sel.value = new

    def action_refresh_all(self) -> None:
        self.refresh_all()

