"""[[RULE]] tables: points added when a combination meets every condition given.

They live in rules.toml (every term; R in the app) and, for one term only,
in that term's preference file.

    [[RULE]]
    name   = "late night, early morning"
    night_then_morning = true
    points = -3

A rule applies when all its conditions hold; then `points` is added (negative
for a penalty). `otherwise` (default 0) is added when they don't. [BONUS] is a
shortcut for four rules with points = value and otherwise = -value.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SHIFT_ORDER = {"M": 0, "T": 1, "N": 2}

# condition -> (type, help); the help text also goes into error messages
CONDITIONS: dict[str, tuple[type, str]] = {
    "shifts": (list, 'has classes in every listed shift, e.g. ["M", "N"]'),
    "same_day": (bool, "with shifts: those shifts fall on one same day"),
    "night_then_morning": (bool, "a night class, then a morning class the next day"),
    "late_from": (int, "with night_then_morning: night slot counted as late (default 1, any)"),
    "early_until": (int, "with night_then_morning: morning slot counted as early (default 2)"),
    "campus_hops": (int, "changes campus within one day at least this many times"),
    "days": (int, "teaches on at least this many weekdays"),
    "classes": (int, "has at least this many classes"),
    "gap": (int, "at least this many empty slots between classes in one day and shift"),
    "same_campus": (bool, "all classes on one campus (false: more than one)"),
    "same_discipline": (bool, "all classes the same discipline (false: more than one)"),
    "contiguous": (bool, "same days and shift, slots back to back (false: not)"),
    "fewest_classes": (bool, "uses the fewest classes any combination needs (false: not)"),
}
VALUE_KEYS = {"name", "points", "otherwise"}


class RuleError(ValueError):
    pass


@dataclass
class Rule:
    name: str
    points: int
    otherwise: int = 0
    when: dict = field(default_factory=dict)

    @classmethod
    def from_toml(cls, d: dict, n: int) -> "Rule":
        d = {k.lower(): v for k, v in d.items()}
        name = str(d.get("name") or f"rule {n}")
        if "points" not in d:
            raise RuleError(f'[[RULE]] "{name}": needs points = <number>')
        when = {}
        for k, v in d.items():
            if k in VALUE_KEYS:
                continue
            if k not in CONDITIONS:
                raise RuleError(f'[[RULE]] "{name}": unknown condition {k!r}. Known: '
                                + ", ".join(CONDITIONS))
            typ = CONDITIONS[k][0]
            if typ is int and (isinstance(v, bool) or not isinstance(v, int)) \
                    or typ is not int and not isinstance(v, typ):
                raise RuleError(f'[[RULE]] "{name}": {k} must be a {typ.__name__}')
            when[k] = [str(s).upper() for s in v] if k == "shifts" else v
        if not when:
            raise RuleError(f'[[RULE]] "{name}": no condition given')
        return cls(name, int(d["points"]), int(d.get("otherwise", 0)), when)

    def value(self, ctx: "Context") -> int:
        return self.points if all(_check(k, v, self.when, ctx) for k, v in self.when.items()) \
            else self.otherwise


@dataclass
class Context:
    """What a rule needs to know about one combination."""
    classes: tuple
    builtins: dict  # same_campus, same_discipline, contiguous, fewest_classes -> bool

    def by_day(self) -> dict[str, list]:
        out: dict[str, list] = {}
        for o in self.classes:
            for d in o.slot.days:
                out.setdefault(d, []).append(o)
        for d in out:
            out[d].sort(key=lambda o: (SHIFT_ORDER[o.slot.shift], o.slot.slots))
        return out


def _check(k: str, v, when: dict, ctx: Context) -> bool:
    if k in ("same_day", "late_from", "early_until"):
        return True  # modifiers, read by their main condition
    if k in ctx.builtins:
        return ctx.builtins[k] == v
    if k == "shifts":
        want = set(v)
        if when.get("same_day"):
            return any(want <= {o.slot.shift for o in os} for os in ctx.by_day().values())
        return want <= {o.slot.shift for o in ctx.classes}
    if k == "night_then_morning":
        late, early = when.get("late_from", 1), when.get("early_until", 2)
        nights = {d for o in ctx.classes if o.slot.shift == "N" and max(o.slot.slots) >= late
                  for d in o.slot.days}
        mornings = {d for o in ctx.classes if o.slot.shift == "M" and min(o.slot.slots) <= early
                    for d in o.slot.days}
        return v == any(str(int(d) + 1) in mornings for d in nights)
    if k == "campus_hops":
        hops = max((sum(a.campus != b.campus for a, b in zip(os, os[1:]))
                    for os in ctx.by_day().values()), default=0)
        return hops >= v
    if k == "days":
        return len({d for o in ctx.classes for d in o.slot.days}) >= v
    if k == "classes":
        return len(ctx.classes) >= v
    if k == "gap":
        worst = 0
        for os in ctx.by_day().values():
            for sh in {o.slot.shift for o in os}:
                used = sorted({s for o in os if o.slot.shift == sh for s in o.slot.slots})
                worst = max(worst, used[-1] - used[0] + 1 - len(used))
        return worst >= v
    raise RuleError(k)


def check_sections(data: dict, allowed: tuple[str, ...], where: str) -> None:
    """Unknown or wrongly-cased sections are an error, never silently ignored."""
    for k in data:
        if k in allowed:
            continue
        hint = next((a for a in allowed if a.lower() == k.lower()), None)
        if hint:
            raise RuleError(f"{where}: write [{k}] in capitals: "
                            + (f"[[{hint}]]" if hint in ("RULE", "REQUIRE") else f"[{hint}]"))
        raise RuleError(f"{where}: unknown section or key {k!r}; this file takes "
                        + ", ".join(allowed))


def load_rules_file(path) -> tuple[list[Rule], list[dict] | None]:
    """rules.toml -> (rules, raw [[REQUIRE]] tables or None if absent)."""
    import tomllib
    from pathlib import Path
    path = Path(path)
    if not path.is_file():
        return [], None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise RuleError(f"{path.name}: not valid TOML ({exc})") from None
    check_sections(data, ("RULE", "REQUIRE"), path.name)
    rules = [Rule.from_toml(d, i) for i, d in enumerate(data.get("RULE", []), 1)]
    return rules, data.get("REQUIRE")


def _conds(when: dict) -> str:
    out = []
    for k, v in when.items():
        if k in ("late_from", "early_until"):
            continue
        if k == "night_then_morning":
            late, early = when.get("late_from", 1), when.get("early_until", 2)
            txt = (f"night class (slot {late}+), then a morning class in slots 1-{early} "
                   "the next day")
            out.append(txt if v else f"no {txt}")
        elif isinstance(v, bool):
            out.append(k.replace("_", " ") if v else f"not {k.replace('_', ' ')}")
        elif k == "shifts":
            out.append("classes in " + " and ".join(v))
        else:
            out.append(f"{k.replace('_', ' ')} >= {v}")
    return ", ".join(out)


def describe(prefs, load: int | None = None) -> list[str]:
    """Every rule in effect for a term, with where each comes from (plain text).

    `same_day` with shifts reads "classes in M and N, same day"."""
    from .prefs import DEFAULT_BONUS, DEFAULT_OPTIONS
    src = lambda t, k: (prefs.path.name if f"{t}.{k}" in prefs.set_keys  # noqa: E731
                        else "default")
    out = [f"Rules in effect for {prefs.path.stem if prefs.path else '?'}", ""]
    out.append("Class filter  [OPTIONS]")
    ms = prefs.options.get("MIN_CLASS_SCORE", 1)
    out.append(f"  a class needs a score of at least {ms} "
               f"(campus + course + discipline + schedule weights)   ({src('OPTIONS', 'MIN_CLASS_SCORE')})")
    for k in DEFAULT_OPTIONS:
        if k != "MIN_CLASS_SCORE":
            out.append(f"  {k} = {prefs.options.get(k)}   ({src('OPTIONS', k)})")
    if load is not None:
        out.append(f"  weekly hours now: {load}")
    out += ["", "Bonuses  [BONUS]: +value when true, -value when false"]
    for k in DEFAULT_BONUS:
        v = prefs.bonus.get(k, 0)
        what = CONDITIONS[k.lower()][1].split(" (false")[0]
        state = f"±{v}" if v else "off"
        out.append(f"  {k.lower().replace('_', ' '):<16} {state:<4} {what}   ({src('BONUS', k)})")
    out += ["", "Rules  [[RULE]]: points when every condition holds"]
    if not prefs.rules:
        out.append("  none (press R to add some to rules.toml)")
    for rule, where in zip(prefs.rules, prefs.rule_sources or [""] * len(prefs.rules)):
        conds = _conds(rule.when)
        pts = f"{rule.points:+d}" + (f", otherwise {rule.otherwise:+d}" if rule.otherwise else "")
        out.append(f"  {rule.name}: {pts}   when {conds}   ({where})")
    out += ["", f'"What if I had to" sections  [[REQUIRE]]   ({prefs.groups_from})']
    if not prefs.groups:
        out.append("  none")
    for g in prefs.groups:
        conds = ", ".join(f"{k} = {getattr(g, k)}" for k in ("shift", "campus", "course", "discipline")
                          if getattr(g, k))
        out.append(f"  {g.name}: at least one class with {conds}; its classes skip the minimum score")
    return out
