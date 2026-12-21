import shutil
from pathlib import Path

import pytest

from encargos import config, db, editing, pdfimport, schedule
from encargos.normalize import Vocabulary, clean, key, split_entry
from encargos.prefs import Prefs
from encargos.rank import contiguous, rank

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).resolve().parent / "data"
PDFS = sorted((DATA / "pdf").glob("*.pdf"))
needs_pdfs = pytest.mark.skipif(len(PDFS) < 4, reason="sample PDFs not present in tests/data/pdf")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for v in config.ENV_VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("ENCARGOS_EXPORT", str(tmp_path / "exports"))


def test_clean_and_key():
    assert clean("Cálculo 1 A – Engenharia Elétrica -") == "CALCULO 1 A - ENGENHARIA ELETRICA -"
    assert key("CálculoNumérico") == key("Calculo numerico") == "CALCULONUMERICO"


def test_split_entry_keeps_note():
    assert split_entry(clean("Cálculo 2A - Engenharia Química - conj. com Quimica Bach")) == (
        "CALCULO 2A", "ENGENHARIA QUIMICA", "CONJ. COM QUIMICA BACH")


def test_vocabulary_learns_spacing():
    v = Vocabulary()
    v.add("CURSO", "ENGENHARIA DE PRODUCAO")
    assert v.resolve("CURSO", "EngenhariadeProdução") == ("ENGENHARIA DE PRODUCAO", True)
    assert v.resolve("CURSO", "Zootecnia") == ("ZOOTECNIA", False)


def test_schedule():
    s = schedule.parse("246M23")
    assert s.hours == 6 and s.shift == "M" and s.days == frozenset("246")
    assert schedule.parse("6M123").hours == 3
    assert schedule.parse("EAD") is None
    assert schedule.clash("246M23", "24M34")
    assert not schedule.clash("246M23", "35M23")
    assert not schedule.clash("24M23", "24T23")


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    if len(PDFS) < 4:
        pytest.skip("sample PDFs not present in tests/data/pdf")
    home = tmp_path_factory.mktemp("data")
    (home / "prefs").mkdir()
    shutil.copy(DATA / "prefs" / "202602.toml", home / "prefs" / "202602.toml")
    p = config.paths(home)
    con = db.connect(p)
    for pdf in PDFS:
        pdfimport.import_pdf(con, p, pdf)
    return p, con


def test_import_all_terms(data):
    p, con = data
    assert db.terms(con) == ["202501", "202502", "202601", "202602"]
    offs = db.offerings(con, "202602")
    assert len(offs) == 109
    flagged = [o.pos for o in offs if o.issues]
    assert flagged == ["1.20.2", "1.39.2", "2.25.2"]  # blank names in the PDF


def test_glued_names_resolved(data):
    _, con = data
    names = {(o.discipline, o.course) for o in db.offerings(con, "202501")}
    assert ("CALCULO NUMERICO", "ENGENHARIA CIVIL") in names
    assert ("PROBABILIDADE E ESTATISTICA A", "ENGENHARIA DE MATERIAIS") in names


def test_rank_top_is_highest(data):
    p, con = data
    pr = Prefs.load(p.prefs("202602"))
    r = rank(db.offerings(con, "202602"), pr, 12)
    scores = [c.score for c in r.combos]
    assert scores == sorted(scores, reverse=True)
    for c in r.combos[:50]:
        assert c.hours == 12
        cl = c.classes
        assert not any(schedule.clash(a.schedule, b.schedule)
                       for i, a in enumerate(cl) for b in cl[i + 1:])


def test_contiguous():
    class O:
        def __init__(self, code): self.slot = schedule.parse(code)
    assert contiguous([O("24M23"), O("24M45")])
    assert not contiguous([O("24M12"), O("24M45")])
    assert not contiguous([O("24M23"), O("35M45")])


def test_edit_roundtrip(data):
    p, con = data
    text = editing.dump(db.offerings(con, "202602"), "202602")
    text = text.replace("1.20.2 | y   | CAMPUS COLEMAR   |", "1.20.2 | y   | CAMPUS COLEMAR   | Álgebra Linear")
    rows = editing.parse(text)
    rows["1.20.2"]["course"] = "engenharia civil"
    changes = editing.changes_from(rows, db.derived(con, p, "202602"))
    assert changes["1.20.2"]["discipline"] == "ALGEBRA LINEAR"
    assert changes["1.4.1"] == {f: None for f in db.FIELDS} | {"use": None}
    db.save_overrides(con, "202602", changes)
    db.rebuild(con, p, "202602")
    o = next(o for o in db.offerings(con, "202602") if o.pos == "1.20.2")
    assert (o.discipline, o.course, o.issues) == ("ALGEBRA LINEAR", "ENGENHARIA CIVIL", ["edited"])


def test_edited_values_are_rechecked(data):
    p, con = data
    db.save_overrides(con, "202602", {"2.25.2": {
        "discipline": "CALCULO 9Z", "course": "ENGENHARIA CIVIL", "schedule": "24X34",
        "campus": None, "note": None, "use": None}})
    db.rebuild(con, p, "202602")
    o = next(o for o in db.offerings(con, "202602") if o.pos == "2.25.2")
    assert "unrecognized discipline (edited)" in o.issues
    assert "non-standard schedule '24X34'" in o.issues
    assert not any("course" in i for i in o.issues)


@needs_pdfs
def test_accept_by_deleting_flag_line(tmp_path):
    home = tmp_path / "d"
    (home / "prefs").mkdir(parents=True)
    p = config.paths(home)
    con = db.connect(p)
    pdfimport.import_pdf(con, p, DATA / "pdf" / "202502.pdf")
    o = next(o for o in db.offerings(con, "202502") if o.pos == "2.24.1")
    assert o.discipline == "EDP"
    # pretend EDP is unknown: remove it from fixes
    fx = p.fixes.read_text().replace('"EDP"            = []\n', "")
    p.fixes.write_text(fx)
    db.rebuild(con, p)
    o = next(o for o in db.offerings(con, "202502") if o.pos == "2.24.1")
    assert "unrecognized discipline" in o.issues and o.acceptable

    text = editing.dump(db.offerings(con, "202502"), "202502", issues_only=True)
    lines = text.splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith("2.24.1"))
    assert lines[i - 1].startswith("# !")
    del lines[i - 1]
    edited = "\n".join(lines) + "\n"
    import encargos.editing as ed
    ed.run_editor = lambda path: (path.write_text(edited), 0)[1]
    ed.edit_offerings(con, p, "202502", issues_only=True)
    o = next(o for o in db.offerings(con, "202502") if o.pos == "2.24.1")
    assert not o.flagged and o.accepted
    assert '"EDP" = []  # accepted' in p.fixes.read_text()
    # missing-name rows can't be accepted
    miss = next(o for o in db.offerings(con, "202502") if o.pos == "1.4.2")
    assert miss.flagged and not miss.acceptable


@needs_pdfs
def test_deleting_rows_removes_classes(tmp_path):
    home = tmp_path / "d"
    (home / "prefs").mkdir(parents=True)
    p = config.paths(home)
    con = db.connect(p)
    pdfimport.import_pdf(con, p, DATA / "pdf" / "202602.pdf")
    text = editing.dump(db.offerings(con, "202602"), "202602", issues_only=True)
    n_flagged = len(editing.parse(text))
    kept = [l for l in text.splitlines() if l.startswith("#")]  # delete all 3 rows
    import encargos.editing as ed
    ed.run_editor = lambda path: (path.write_text("\n".join(kept) + "\n"), 0)[1]
    ed.edit_offerings(con, p, "202602", issues_only=True)
    offs = {o.pos: o for o in db.offerings(con, "202602")}
    for pos in ("1.20.2", "1.39.2", "2.25.2"):
        assert not offs[pos].use and not offs[pos].flagged
    assert not any(o.flagged for o in offs.values())
    # :cq leaves everything alone
    ed.run_editor = lambda path: (path.write_text(""), 1)[1]
    assert ed.edit_offerings(con, p, "202602") == 0
    assert sum(o.use for o in db.offerings(con, "202602")) == 109 - n_flagged


def test_choose_and_export(data, tmp_path):
    import csv
    from encargos import choices
    from encargos.rank import distinct as dist
    p, con = data
    pr = Prefs.load(p.prefs("202602"))
    combos = dist(rank(db.offerings(con, "202602"), pr, 12).combos)
    assert choices.toggle(con, "202602", 12, combos[1])
    assert choices.toggle(con, "202602", 12, combos[0])
    assert choices.toggle(con, "202602", 12, combos[2])
    assert not choices.toggle(con, "202602", 12, combos[2])  # un-choose
    path, n, skipped = choices.export_csv(con, p, "202602", tmp_path / "c.csv")
    rows = list(csv.DictReader(path.open()))
    assert (n, skipped) == (2, 0)
    # the order you marked them in, not the ranking order
    assert [c.score for c, _, _ in choices.resolve(con, p, "202602")] == \
        [combos[1].score, combos[0].score]
    assert rows[0]["choice"] == "1" and int(rows[0]["score"]) == combos[1].score
    first = [r for r in rows if r["choice"] == "1"]
    assert len(first) == len(combos[1].classes)
    assert len(rows) == len(combos[0].classes) + len(combos[1].classes)
    assert pr.options["CHOICES"] == 8
    choices.clear(con, "202602")


def test_paths_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ENCARGOS_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("ENCARGOS_DB", str(tmp_path / "db" / "x.db"))
    p = config.paths()
    assert p.db == tmp_path / "db" / "x.db"
    assert p.prefs_dir == tmp_path / "h" / "prefs"
    assert p.fixes.read_text() == config.DEFAULT_FIXES.read_text()
    monkeypatch.delenv("ENCARGOS_HOME")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert config.paths().home == tmp_path / "xdg" / "encargos"


def test_downloads_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert config.downloads_dir() == tmp_path
    (tmp_path / "Downloads").mkdir()
    assert config.downloads_dir() == tmp_path / "Downloads"
    (tmp_path / "downloads").mkdir()
    assert config.downloads_dir() == tmp_path / "downloads"
    (tmp_path / "cfg").mkdir()
    (tmp_path / "dl").mkdir()
    (tmp_path / "cfg" / "user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/dl"\n')
    assert config.downloads_dir() == tmp_path / "dl"


def test_expand_globs(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "b").mkdir()
    for f in ("a/202601.pdf", "a/b/202602.pdf", "a/notes.txt", "a/b/X.PDF"):
        (tmp_path / f).write_bytes(b"%PDF")
    monkeypatch.setenv("HOME", str(tmp_path))
    pdfs, missing = pdfimport.expand(["~/a/*.pdf"])
    assert [p.name for p in pdfs] == ["202601.pdf"] and not missing
    pdfs, _ = pdfimport.expand([str(tmp_path / "a" / "**" / "*.pdf")])
    assert sorted(p.name for p in pdfs) == ["202601.pdf", "202602.pdf"]
    pdfs, _ = pdfimport.expand([str(tmp_path / "a" / "b")])  # a folder
    assert sorted(p.name for p in pdfs) == ["202602.pdf", "X.PDF"]
    monkeypatch.setenv("PDFS", str(tmp_path / "a"))
    pdfs, missing = pdfimport.expand(["$PDFS/2026*.pdf", "~/nothing*.pdf"])
    assert [p.name for p in pdfs] == ["202601.pdf"] and missing == [str(tmp_path / "nothing*.pdf")]
    pdfs, _ = pdfimport.expand([], tmp_path / "a")
    assert [p.name for p in pdfs] == ["202601.pdf"]


def test_settings_editor(monkeypatch):
    import encargos.editing as ed
    loads = list(range(2, 25))
    seen = []

    def fake(path):
        text = path.read_text()
        seen.append(text)
        if len(seen) == 1:  # first try: a mistake
            path.write_text(text.replace("load     = 12", "load     = 99"))
        else:               # second try: fix it and change the term
            path.write_text(text.replace("load     = 99", "load     = 10")
                            .replace('"202602"', '"202501"').replace("true", "false"))
        return 0

    monkeypatch.setattr(ed, "run_editor", fake)
    new = ed.edit_settings({"term": "202602", "load": 12, "distinct": True}, ["202501", "202602"], loads)
    assert new == {"term": "202501", "load": 10, "distinct": False}
    assert seen[1].startswith("# ERROR: load must be")
    monkeypatch.setattr(ed, "run_editor", lambda path: 1)  # :cq
    assert ed.edit_settings({"term": "202602", "load": 12, "distinct": True}, [], loads) is None


def test_update_weights_keeps_layout(tmp_path):
    from encargos.prefs import update_weights
    f = tmp_path / "p.toml"
    f.write_text('[CAMPUS]\n"CAMPUS COLEMAR"   =  0\n"CAMPUS SAMAMBAIA" =  1  # home\n\n'
                 '[HORARIO]\n"24M23"  =  1\n')
    update_weights(f, {"CAMPUS": {"campus colemar": -1}, "HORARIO": {"35T45": 0},
                       "CURSO": {"FISICA": 1}})
    assert f.read_text() == ('[CAMPUS]\n"CAMPUS COLEMAR"   = -1\n"CAMPUS SAMAMBAIA" =  1  # home\n\n'
                             '[HORARIO]\n"24M23"  =  1\n"35T45" = 0\n\n[CURSO]\n"FISICA" = 1\n')


def test_edit_weights(tmp_path, monkeypatch):
    import encargos.editing as ed
    f = tmp_path / "202602.toml"
    f.write_text('[CAMPUS]\n"CAMPUS SAMAMBAIA" = 1\n\n[CURSO]\n\n[DISCIPLINA]\n"EDO" = 1\n\n[HORARIO]\n')
    pr = Prefs.load(f)
    items = [("CAMPUS", "CAMPUS SAMAMBAIA"), ("CURSO", "ZOOTECNIA"),
             ("DISCIPLINA", "EDO"), ("HORARIO", "24M23"), ("DISCIPLINA", "EDO")]

    def fake(path):
        t = path.read_text()
        assert t.count('"EDO"') == 1 and "# unrated" in t
        path.write_text(t.replace('"EDO" =  1', '"EDO" = -2').replace('"ZOOTECNIA" =  0', '"ZOOTECNIA" = -3'))
        return 0

    monkeypatch.setattr(ed, "run_editor", fake)
    assert ed.edit_weights(pr, items, "test") == 3  # EDO changed, ZOOTECNIA and 24M23 now rated
    pr2 = Prefs.load(f)
    assert (pr2.weight("DISCIPLINA", "EDO"), pr2.weight("CURSO", "Zootecnia"),
            pr2.weight("HORARIO", "24M23")) == (-2, -3, 0)


def test_import_prefs(tmp_path):
    from encargos.prefs import import_prefs
    old = tmp_path / "old"
    old.mkdir()
    (old / "202501.toml").write_text('[CAMPUS]\n"CAMPUS COLEMAR" = 0\n\n[CURSO]\n"FISICA" = 1\n')
    (old / "notes.toml").write_text('[CAMPUS]\n"CAMPUS COLEMAR" = 0\n')
    (old / "202502.toml").write_text('title = "x"\n')
    prefs = tmp_path / "prefs"
    prefs.mkdir()
    (prefs / "202602.toml").write_text('[CAMPUS]\n"CAMPUS COLEMAR" = -1\n')
    (old / "copy.toml").write_text('[CAMPUS]\n"CAMPUS COLEMAR" = 1\n"CAMPUS SAMAMBAIA" = 1\n')

    r = import_prefs(old / "202501.toml", prefs)
    assert r.action == "created" and (prefs / "202501.toml").read_text() == (old / "202501.toml").read_text()
    assert import_prefs(old / "notes.toml", prefs).action == "skipped"
    assert import_prefs(old / "202502.toml", prefs).action == "skipped"
    r = import_prefs(old / "copy.toml", prefs, term="202602")
    assert (r.action, r.added, r.differing) == ("merged", 1, 1)
    p = Prefs.load(prefs / "202602.toml")
    assert p.weight("CAMPUS", "CAMPUS COLEMAR") == -1 and p.weight("CAMPUS", "CAMPUS SAMAMBAIA") == 1
    r = import_prefs(old / "copy.toml", prefs, term="202602", replace=True)
    assert r.action == "replaced" and (prefs / "202602.toml.bak").exists()
    assert Prefs.load(prefs / "202602.toml").weight("CAMPUS", "CAMPUS COLEMAR") == 1


def test_what_if_groups(data, tmp_path):
    p, con = data
    pr = Prefs.load(p.prefs("202602"))
    assert [g.name for g in pr.groups] == ["Evening", "Aparecida"]
    r = rank(db.offerings(con, "202602"), pr, 12)
    groups = dict(r.groups)
    # their classes all score below 1, so the main ranking never has them
    assert not any(o.slot.shift == "N" for c in r.combos for o in c.classes)
    ev, ap = groups["Evening"], groups["Aparecida"]
    assert ev and all(any(o.slot.shift == "N" for o in c.classes) for c in ev)
    assert ap and all(any("APARECIDA" in o.campus for o in c.classes) for c in ap)
    assert all(c.hours == 12 for c in ev + ap)
    assert [c.score for c in ev] == sorted((c.score for c in ev), reverse=True)
    # [[REQUIRE]] replaces the defaults; REQUIRE = [] turns them off
    f = tmp_path / "p.toml"
    f.write_text(p.prefs("202602").read_text() + '\n[[REQUIRE]]\nname = "Night"\nshift = "N"\n')
    assert [g.name for g in Prefs.load(f).groups] == ["Night"]
    f.write_text("REQUIRE = []\n" + p.prefs("202602").read_text())
    assert Prefs.load(f).groups == []


def test_rules(data, tmp_path):
    from encargos.rules import RuleError
    p, con = data
    offs = db.offerings(con, "202602")
    base = Prefs.load(p.prefs("202602"))
    before = rank(offs, base, 12)
    f = tmp_path / "p.toml"
    text = p.prefs("202602").read_text()
    f.write_text(text + '''
[[RULE]]
name = "late night, early morning"
night_then_morning = true
points = -3

[[RULE]]
name = "morning + evening"
shifts = ["M", "N"]
points = -2

[[RULE]]
name = "two campuses in a day"
campus_hops = 1
points = -2
''')
    pr = Prefs.load(f)
    assert [r.name for r in pr.rules] == ["late night, early morning", "morning + evening",
                                          "two campuses in a day"]
    after = rank(offs, pr, 12)
    # the main ranking has no evening class: only campus hops can change a score
    sig = lambda c: tuple(o.pos for o in c.classes)  # noqa: E731
    old = {sig(c): c.score for c in before.combos}
    for c in after.combos:
        assert c.score == old[sig(c)] + dict(c.bonuses).get("two campuses in a day", 0)
    for name, cs in after.groups:
        for c in cs:
            got = dict(c.bonuses)
            shifts = {o.slot.shift for o in c.classes}
            assert ("morning + evening" in got) == ({"M", "N"} <= shifts)
            nights = {d for o in c.classes if o.slot.shift == "N" for d in o.slot.days}
            early = {d for o in c.classes if o.slot.shift == "M" and min(o.slot.slots) <= 2
                     for d in o.slot.days}
            assert ("late night, early morning" in got) == any(
                str(int(d) + 1) in early for d in nights)
    ap = dict(after.groups)["Aparecida"]
    assert any("two campuses in a day" in dict(c.bonuses) for c in ap)
    # [BONUS] unchanged; rules can restate it with otherwise
    f.write_text(text + '[[RULE]]\nname = "x"\nsame_campus = true\npoints = 1\notherwise = -1\n')
    two = {sig(c): c.score for c in rank(offs, Prefs.load(f), 12).combos}
    assert two == {sig(c): c.score + dict(c.bonuses)["SAME_CAMPUS"] for c in before.combos}
    f.write_text(text + '[[RULE]]\nname = "bad"\nmoonphase = 3\npoints = 1\n')
    with pytest.raises(RuleError):
        Prefs.load(f)


def test_rules_file(tmp_path, monkeypatch):
    from encargos import config, editing
    from encargos.rules import RuleError
    p = config.paths(tmp_path / "home")
    assert p.rules.is_file() and "[[RULE]]" in p.rules.read_text()  # commented template
    prefs = tmp_path / "202602.toml"
    prefs.write_text('[CAMPUS]\n"X" = 1\n')
    assert Prefs.load(prefs, p.rules).rules == []
    p.rules.write_text('[[RULE]]\nname = "late"\nnight_then_morning = true\npoints = -3\n')
    assert [r.name for r in Prefs.load(prefs, p.rules).rules] == ["late"]
    # wrong case or wrong place: a clear error, never silently ignored
    p.rules.write_text('[[rule]]\nname = "late"\nnight_then_morning = true\npoints = -3\n')
    with pytest.raises(RuleError, match=r"capitals: \[\[RULE\]\]"):
        Prefs.load(prefs, p.rules)
    prefs.write_text('[CAMPUS]\n"X" = 1\n[[rule]]\nname = "a"\ndays = 4\npoints = -1\n')
    with pytest.raises(RuleError, match="capitals"):
        Prefs.load(prefs)
    with pytest.raises(ValueError, match="rules.toml"):
        editing.parse_settings('term = "202602"\nload = 12\n[[RULE]]\nname = "a"\n', [8, 16])
    # the R editor keeps a bad file out: first save is wrong, second is fixed
    saves = iter(['[[rule]]\nname = "a"\ndays = 4\npoints = -1\n',
                  '[[RULE]]\nname = "a"\ndays = 4\npoints = -1\n'])
    seen = []

    def fake_editor(path):
        seen.append(path.read_text())
        path.write_text(next(saves))
        return 0
    monkeypatch.setattr(editing, "run_editor", fake_editor)
    assert editing.edit_rules(p.rules)
    assert seen[1].startswith("# ERROR") and "[[RULE]]" in p.rules.read_text()


def test_rules_summary(data, tmp_path):
    from encargos.rules import describe
    p, con = data
    rf = tmp_path / "rules.toml"
    rf.write_text('[[RULE]]\nname = "late"\nnight_then_morning = true\npoints = -5\n')
    text = "\n".join(describe(Prefs.load(p.prefs("202602"), rf), 12))
    assert "late: -5" in text and "(rules.toml)" in text
    assert "same campus" in text and "(default)" in text and "Evening" in text
