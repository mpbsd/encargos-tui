# encargos

Pick next term's teaching load from the "Disciplinas de Externas" PDF, ranked by
the weights in your preference file. The highest score is on top.

## Install

    pipx install encargos-tui    # or: pip install encargos-tui

The command is still `encargos`.

From a checkout: `pip install -e ".[dev]"`.

## Where things live

Everything can be moved with an environment variable. `encargos paths` shows the
current values. To try themes, press `ctrl+p` and pick **Theme**, then put the
one you like in `ENCARGOS_THEME` (e.g. in `~/.bashrc`).

| variable          | what                                                                    | default                                                                        |
| ----------        | ------                                                                  | ---------                                                                      |
| `ENCARGOS_HOME`   | data folder                                                             | `~/.local/share/encargos` (`$XDG_DATA_HOME/encargos`)                          |
| `ENCARGOS_DB`     | SQLite database                                                         | `$ENCARGOS_HOME/encargos.db`                                                   |
| `ENCARGOS_PREFS`  | preference files `YYYYSS.toml`                                          | `$ENCARGOS_HOME/prefs`                                                         |
| `ENCARGOS_PDF`    | offering PDFs `YYYYSS.pdf`                                              | `$ENCARGOS_HOME/pdf`                                                           |
| `ENCARGOS_FIXES`  | typo fixes                                                              | `$ENCARGOS_HOME/fixes.toml`                                                    |
| `ENCARGOS_RULES`  | your rules (bonuses, penalties)                                         | `$ENCARGOS_HOME/rules.toml`                                                    |
| `ENCARGOS_EXPORT` | where CSV exports go                                                    | your downloads folder: the XDG setting, else `~/downloads`, else `~/Downloads` |
| `ENCARGOS_EDITOR` | editor command                                                          | `vim`                                                                          |
| `ENCARGOS_THEME`  | interface theme, e.g. `gruvbox`, `nord`, `tokyo-night`, `textual-light` | `textual-dark`                                                                 |

`--data DIR` on the command line takes the place of `ENCARGOS_HOME`.
`fixes.toml` is created from the app's built-in list the first time. Imported
PDFs can come from anywhere (a path, a folder or a glob); a copy is kept in the
PDF folder so they can be re-read later.

## Use

    encargos                # opens the interface (python -m encargos also works)

The screen is all data, with one bar at the bottom: the four tabs (`1 Ranking`
`2 Chosen` `3 Offerings` `4 Unrated`; the open one has an accent number and a
bold label, the others are dimmed) and `? Keys` `q Quit` on the right.
Everything in the bar can be clicked. The state (term, weekly hours,
distinct-only, how many combinations you chose and how many offerings are
flagged) sits at the bottom of the details panel on the Ranking tab. Press `S`
to also show it as one line in the bar on the other tabs; `S` again hides it
(the choice is remembered). Press `?` for every key, `?` again to hide the list.

Term, weekly hours and distinct-only are changed in vim: press `s`, edit:

    term     = "202602"
    load     = 12
    distinct = true

and save (`:wq`; `:cq` cancels). A mistake reopens the file with an `# ERROR:`
line on top. The app remembers these settings between runs.

| key                 | does                                                                                                                                                                                                     |
| -----               | ------                                                                                                                                                                                                   |
| `j` / `k`           | down / up                                                                                                                                                                                                |
| `g` / `G`           | first / last row                                                                                                                                                                                         |
| `ctrl+d` / `ctrl+u` | page down / up                                                                                                                                                                                           |
| `h` / `l`           | previous / next tab, wrapping around (Unrated ↔ Ranking)                                                                                                                                                 |
| `1` `2` `3` `4`     | Ranking, Chosen, Offerings, Unrated                                                                                                                                                                      |
| `J` / `K`           | scroll the details pane                                                                                                                                                                                  |
| `s`                 | settings in vim: term, weekly hours, distinct-only                                                                                                                                                       |
| `space` (or `m`)    | choose / un-choose the highlighted combination                                                                                                                                                           |
| `x`                 | export your chosen combinations to CSV                                                                                                                                                                   |
| `C`                 | clear all choices for this term                                                                                                                                                                          |
| `n` / `N`           | jump to the next / previous section of Ranking (best overall, Evening, Aparecida)                                                                                                                        |
| `d`                 | "Distinct only" on/off (on by default: hides combinations sharing a class with a better one)                                                                                                             |
| `+` / `-`           | weekly hours up / down                                                                                                                                                                                   |
| `t` / `T`           | next / previous term                                                                                                                                                                                     |
| `w`                 | weights in vim for just what's highlighted: the classes of a combination (Ranking, Chosen), one offering (Offerings) or every unrated name (Unrated). Saved into the term's preference file, layout kept |
| `e`                 | edit this term's preferences in vim (creates the file from last term's if missing, new names at 0 marked `# new`)                                                                                        |
| `o`                 | edit this term's offerings in vim (fix a name, a schedule, or set USE to `n`)                                                                                                                            |
| `O`                 | same, only the rows the importer flagged                                                                                                                                                                 |
| `a`                 | on the Offerings tab: accept the highlighted flagged row as the app read it                                                                                                                              |
| `I`                 | import older preference files: same box, for `.toml` files                                                                                                                                               |
| `f`                 | edit `fixes.toml` in vim; every term is rebuilt after                                                                                                                                                    |
| `R`                 | edit your rules (`rules.toml`: bonuses and penalties for every term) in vim, checked on save                                                                                                             |
| `v`                 | view every rule in effect: minimum score and options, bonuses, your rules, "what if" groups, each with where it comes from (`encargos rules` prints it too)                                              |
| `i`                 | import PDFs: type the full path of a file, folder or shell glob (`~`, `*`, `?`, `[..]`, `**`); the box starts empty, shows what matches as you type, `→` completes paths                                 |
| `r` / `q`           | reload / quit                                                                                                                                                                                            |

## Bringing in older preference files

`I` in the interface, or `encargos import-prefs`, takes files named like
`202501.toml` (the term comes from the name; use `-t 202501` on the command line
for a file named otherwise). A term without preferences gets a copy of the file
as it is. If the term already has one, names it lacks are added and your current
weights are kept; the report says how many differ. On the command line,
`--replace` overwrites instead, keeping the old file as `.toml.bak`. Files that
aren't preference files are skipped with the reason.

## Choosing and exporting

Highlight a combination and press `space`; a check mark appears and the state
counts "chosen N of 8". The target is 8 by default; change it with `CHOICES =
10` under `[OPTIONS]` in the term's preference file (choosing more than the
target is always allowed). The **Chosen** tab lists your choices in the order
you marked them, and the CSV keeps that order; `space` there removes one.

`x` writes `choices-YYYYSS.csv` to your downloads folder (or
`$ENCARGOS_EXPORT`), one line per class:

    choice,score,weekly_hours,campus,discipline,course,schedule,days,shift,slots,hours,class_score

Choices are kept in the database, so they survive restarts. Scores in the export
use your current preferences.

Tabs: **Ranking** (combinations, with the score breakdown of the selected one on
the right), **Chosen**, **Offerings** (every class with its score and flags),
**Unrated** (names in the PDF your preference file doesn't mention yet; they
count 0).

Command line, for scripts or a quick look:

    encargos paths                                  # where data, database and exports live
    encargos import PATH|GLOB ...                   # e.g. encargos import ~/somewhere/*.pdf
                                                    # quote a glob to let encargos expand it (adds ** support)
    encargos import-prefs PATH|GLOB ... [--replace] # older preference files
    encargos issues -t 202602                       # what the importer flagged
    encargos edit -t 202602 [--flagged]             # fix offerings in vim
    encargos accept -t 202602 [POS ...]             # accept flagged rows (default: all acceptable)
    encargos new-term 202701 [--from 202602]
    encargos rank -t 202602 -l 12 -n 5 [--distinct]
    encargos export -t 202602 [-o file.csv]         # chosen combinations to CSV

The editor is vim; set `ENCARGOS_EDITOR` to use something else.

## Scoring

Class score = CAMPUS + CURSO + DISCIPLINA + HORARIO weights. A name the
preference file lacks counts 0. Classes scoring under `MIN_CLASS_SCORE`
(default 1, i.e. the old "> 0") are left out.

A combination is a set of classes that don't clash (same day, shift and slot)
and whose hours add up to the weekly load. Hours = days x slots, so 246M23 is
6h, 24M45 is 4h, 6M123 is 3h. Any load works, not only 8-16.

Combination score = sum of class scores + bonuses. Each bonus is added when it
holds and subtracted when it doesn't, as in core.py:

    [BONUS]
    SAME_CAMPUS     = 1 # all classes on one campus
    SAME_DISCIPLINE = 1 # all classes the same discipline
    CONTIGUOUS      = 1 # same days and shift, slots back to back (24M23 + 24M45)
    FEWEST_CLASSES  = 1 # uses the fewest classes any combination needs

    [OPTIONS]
    MIN_CLASS_SCORE = 1
    LOAD            = 12 # weekly hours the interface starts with
    CHOICES         = 8  # how many combinations you mean to choose

Both sections are optional; these are the defaults. Set a bonus to 0 to turn it
off.

### Rules: your own bonuses and penalties

Rules live in `rules.toml` in your data folder (`$ENCARGOS_RULES`) and count
for every term. Press `R` to edit it in vim: it starts as a commented template,
so remove the `#` in front of a rule to turn it on. When you save, the file is
checked; a mistake (a misspelled condition, `[[rule]]` in lowercase...) reopens
vim with the error on top, and `:cq` drops your changes. A rule meant for one
term only can also go in that term's preference file (`e`).

`[[RULE]]` tables add `points` to a combination when **all** their conditions
hold (negative points are a penalty), and `otherwise` (default 0) when they
don't. They show in the details panel next to the bonuses.

    [[RULE]]
    name   = "late night, early morning"
    night_then_morning = true   # a night class, then a morning class the next day
    points = -3

    [[RULE]]
    name     = "long day"
    shifts   = ["M", "N"]       # has morning and night classes...
    same_day = true             # ...on the same day
    points   = -2

    [[RULE]]
    name        = "two campuses in a day"
    campus_hops = 1
    points      = -2

| Condition                                                                         | Holds when the combination...                                                                                                                                                                      |
| ---                                                                               | ---                                                                                                                                                                                                |
| `shifts = ["M", "N"]`                                                             | has classes in every listed shift; add `same_day = true` to need them on one day                                                                                                                   |
| `night_then_morning = true`                                                       | has a night class and a morning class the next day; `early_until` (default 2) is the last morning slot that counts as early, `late_from` (default 1, any) the first night slot that counts as late |
| `campus_hops = 1`                                                                 | changes campus within one day at least this many times                                                                                                                                             |
| `days = 4`                                                                        | teaches on at least this many weekdays                                                                                                                                                             |
| `classes = 4`                                                                     | has at least this many classes                                                                                                                                                                     |
| `gap = 1`                                                                         | has at least this many empty slots between classes in one day and shift                                                                                                                            |
| `same_campus`, `same_discipline`, `contiguous`, `fewest_classes` = `true`/`false` | the [BONUS] checks                                                                                                                                                                                 |

`[[REQUIRE]]` groups (the "what if" sections) can go in `rules.toml` too; a
term's preference file overrides them.

`[BONUS]` is a shortcut: `SAME_CAMPUS = 1` is the same as a rule with
`same_campus = true`, `points = 1`, `otherwise = -1`. A misspelled condition is
reported when the file is loaded, and so is any unknown section in a preference
file. New terms (`t` past the last one, `new-term`) copy the previous term's
rules and groups.

### "What if I had to" sections

Below the best combinations overall, Ranking has one section per group: the best
combinations with at least one evening class, then with at least one class at
Aparecida. Classes of the group count even when their score is below
`MIN_CLASS_SCORE`; every other class still needs it. Same weights and bonuses,
best first. `n` / `N` jump between sections, and you can choose from any of
them. To change the groups, add `[[REQUIRE]]` tables (they replace the defaults;
`REQUIRE = []` at the top of the file turns them off):

    [[REQUIRE]]
    name   = "Evening"
    shift  = "N"            # M, T or N

    [[REQUIRE]]
    name   = "Aparecida"
    campus = "APARECIDA"    # also course = "...", discipline = "..."; part of the name is enough

## How the PDF is cleaned

The importer reads the PDF tables cell by cell, keeping campus and shift
headers. Text is uppercased and accents removed; names are then matched ignoring
spaces and punctuation against `fixes.toml`, your preference files and any
well-spaced spelling seen in another PDF. So "CálculoNumérico" in the 2025 PDFs
becomes CALCULO NUMERICO without a fix. What can't be matched is flagged
(unrecognized name, missing name, odd schedule like EaD, schedule shift
different from the MANHÃ/TARDE/NOITE header) and stays visible for you to fix
with `O` or with a line in `fixes.toml`.

The database keeps the PDF text and your corrections separately, so re-importing
a PDF or changing `fixes.toml` never loses your corrections. Browse it with
`sqlite3 ~/.local/share/encargos/encargos.db 'select * from offerings'`.

## Checking what you fix

When vim closes, every value you typed goes through the same checks as the PDF
text: names are matched against `fixes.toml`, your preference files and the
other PDFs, and the schedule must be a valid code. A row that still fails
stays flagged, marked `(edited)`, and shows in the yellow count and in `O`.

To check a value against the PDF itself, use the row's POS: `2.25.1` is page 2,
table row 25, first column pair (left to right). Each flagged row in vim also
shows the PDF's own text on the `# !` line above it.

To accept what the app guessed, without typing anything:

- in the interface, go to the Offerings tab, highlight the row and press `a`;
- in vim (`O`), delete the row's `# !` line (`dd`) and save;
- from the shell, `encargos accept -t 202602 2.25.1` (or no POS for all).

To remove a class (a row that shouldn't be there, like the three 2026-2 cells
with a schedule but no name), delete its line in vim (`dd`) and save. The class
gets USE `n`, leaves the ranking and stops being flagged. To bring it back,
press `o` and set its USE to `y`. Quit vim with `:cq` to cancel all changes.

An accepted row is marked `accepted` instead of flagged, and any new name in it
is added to `fixes.toml` with an `# accepted` comment, so other terms know it
too. Rows with a *missing* name can't be accepted: there's nothing to accept,
so fill the name in.

If the name you typed is right but new (a course the department never served
before), add it to `fixes.toml` with `f` and the flag goes away.

## Tests

    pip install -e ".[dev]" && python -m pytest

The import tests use the department's PDFs in `tests/data/pdf`. `.gitignore`
keeps them out of git so they aren't published, and those tests are skipped
when the PDFs are missing.

## Publishing to PyPI

`.github/workflows/publish.yml` (the folder must be `workflows`, plural) tests,
builds and uploads `encargos-tui` when a `v*` tag is pushed. It uses PyPI
trusted publishing, so no token is stored. The pending publisher on pypi.org
must match exactly: project `encargos-tui`, your GitHub user and repository,
workflow `publish.yml`, environment `pypi`.

For each release:

    # bump version in pyproject.toml, then
    git commit -am "Release 0.4.2"
    git tag v0.4.2
    git push origin main v0.4.2

Creating a GitHub release with a new `v0.4.2` tag works too, and so does
"Run workflow" in the Actions tab. The workflow refuses a tag that doesn't
match the version in `pyproject.toml`.
