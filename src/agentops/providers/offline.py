"""Deterministic stand-in for a language model: a small rule-based English-to-SQL parser.

It exists so the agents, the critic loop and the eval run with no network, no cost and
the same output every time. It is not a language model. It knows some general English
(synonyms, dates, comparisons) and otherwise sees only what a model would: the schema
cards it is given and the critic's feedback. It does not look at stored values.
Its accuracy says nothing about how a real model would do in the same workflow.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..catalog import BY_NAME, SCHEMA, Column, Table
from ..critic import root, roots
from ..embeddings import STOP, words
from .base import Draft, Feedback, Plan, Review, Subtask, Usage, WriteRequest

# General English only. Dataset-specific wording belongs in the catalog.
_SYNONYMS = [
    "accident crash collision wreck", "car vehicle auto", "film movie filming shoot", "crime offense",
    "rat rodent mouse mice", "rider passenger ridership", "student pupil enrollment", "apartment housing residential",
    "business company firm shop", "price cost value", "expensive price cost", "cheap price cost", "restaurant eatery diner",
    "killed death died fatal fatality", "injured hurt injury", "cyclist bicyclist bike", "pedestrian walker",
    "renovation alteration", "demolition teardown", "license licence", "building construction", "trunk diameter thick wide",
    "sale sold bought", "sidewalk pavement", "station stop", "zip zipcode postal", "graduation graduate",
    "drunk alcohol drinking intoxicated", "topic subject thing", "complain complaint", "hurried speed speeding",
    "expire lapse", "company business", "largest biggest", "hour hours", "finish end", "submit submitted channel", "cause factor", "attendance attend",
]
SYN: dict[str, set[str]] = {}
for _line in _SYNONYMS:
    _group = {root(w) for w in _line.split()}
    for _w in _group:
        SYN.setdefault(_w, set()).update(_group)

NUMBER = {"zero": 0, "no": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "twelve": 12, "twenty": 20, "fifty": 50, "hundred": 100}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]
_MONTH = "|".join(MONTHS) + "|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec"
DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]
_NUM = r"\$?(\d[\d,]*(?:\.\d+)?|" + "|".join(NUMBER) + r")\s*(million|thousand|k|m)?\b"
FILLER = STOP | set(
    "any all been being but can city could data each ever every get give given i into just last least less made more "
    "most new no not number nyc only or other out over people please record recorded same single so some still such tell "
    "than them they this those total under up us we whose would year years york you your between during across after before "
    "since until through within without about above below around average mean median typical highest lowest largest "
    "smallest biggest top bottom best worst common commonly count counts many max maximum min minimum percent percentage "
    "share proportion fraction rate sum overall amount often frequent frequently fewest per day days month months week "
    "weekday weekend quarter hour hours date time long took take taken there happen happened occur occurred report reported "
    "find found first latest earliest oldest newest distinct different unique separate exactly either both have having "
    "belong located location place based found compare compared versus vs respectively also what's it's go went going "
    "file filed issue issued using used use see seen want know look like type kind types kinds itself currently "
    "current ones half open s t re ll ve d put sort name names once person anywhere citywide still beside gotten "
    "serve serves served serving involve involved involving outside got result resulted receive received earn earned "
    "add total ignoring leaving excluding counting counted".split()) - {"open", "new"}

# Phrases rewritten before parsing, because their meaning is not in the single words.
PHRASES = [
    (r"\bat least once\b|\bever\b", " "), (r"\b(tear|tearing|torn|knock|knocked|knocking) down\b|\bdemolish\w*", "demolition"),
    (r"\b(run|runs|ran|running) out\b", "expire"), (r"\b(instead of|rather than|as opposed to) (an? |the )?\w+", " "),
    (r"\b(ignoring|excluding|leaving out|not counting) (the )?(\$?0|zero)( dollar)?\s*(transfers?|sales?)?", " "),
    (r"\bput down to\b|\bblamed on\b|\bdue to\b", "caused by"), (r"\bbusiest\b", "most ridership"),
]


@dataclass
class Pred:
    sql: str
    pos: int
    kind: str  # value | borough | date | number


@dataclass
class Parse:
    preds: list[Pred] = field(default_factory=list)
    used: set[int] = field(default_factory=set)  # word positions explained by the SQL


def _q(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def _number(text: str, unit: str | None) -> float | int:
    n = NUMBER[text] if text in NUMBER else float(text.replace(",", ""))
    n *= {"million": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}.get(unit or "", 1)
    return int(n) if n == int(n) else n


class Question:
    """Lower-cased text with word positions, so rules can say which words they explained."""

    def __init__(self, text: str):
        self.text = re.sub(r"[‘’]", "'", text.lower()).replace("-", " ")
        for pat, new in PHRASES:
            self.text = re.sub(pat, new, self.text)
        self.spans = [(m.group(), m.start()) for m in re.finditer(r"[a-z]+|\d[\d,.]*", self.text)]
        self.words = [w for w, _ in self.spans]
        self.roots = [root(w) for w in self.words]

    def at(self, char: int) -> int:
        return sum(1 for _, s in self.spans if s < char)

    def cover(self, m: re.Match) -> set[int]:
        return {i for i, (_, s) in enumerate(self.spans) if m.start() <= s < m.end()}


class Writer:
    """Builds one SELECT for one question over one chosen table."""

    def __init__(self, q: Question, table: Table, feedback: list[Feedback]):
        self.q, self.t, self.p = q, table, Parse()
        self.feedback = [f for f in feedback if not f.table or f.table == table.name]
        self.boro = next((c for c in table.columns if "boro" in c.name), None)
        self.zip = next((c for c in table.columns if "zip" in c.name), None)
        self.label = next((c for c in table.columns if re.match(r"(name of the (school|subway|business)|restaurant name)",
                                                                c.description.lower())), None)

    # --- linking words to columns --------------------------------------------------------

    def link(self, phrase: list[str], types: tuple[str, ...]) -> tuple[float, Column | None]:
        want = [root(w) for w in phrase if w not in STOP]
        if not want:
            return 0.0, None
        best: tuple[float, Column | None] = (0.0, None)
        for c in self.t.columns:
            if c.type not in types or c.name == self.t.primary_key:
                continue
            name, desc = set(roots(c.name)), roots(c.description)
            score = 0.0
            for w in want:
                near = SYN.get(w, {w})
                if w in name:
                    score += 3
                elif w in desc:
                    score += 2 if desc.index(w) < 6 else 1
                elif near & name:
                    score += 2
                elif near & set(desc):
                    score += 1.2
            score /= len(want) ** 0.5
            if score > best[0]:
                best = (score, c)
        return best

    def numeric(self, phrase: list[str]) -> tuple[float, Column | None]:
        return self.link(phrase, ("integer", "numeric"))

    # --- filters -------------------------------------------------------------------------

    def add(self, sql_text: str, m: re.Match | None, kind: str, positions: set[int] | None = None) -> None:
        pos = positions if positions is not None else self.q.cover(m)  # type: ignore[arg-type]
        self.p.used |= pos
        self.p.preds.append(Pred(sql_text, min(pos, default=0), kind))

    def boroughs(self) -> None:
        if not self.boro:
            return
        hits = list(re.finditer(r"\b(manhattan|(?:the )?bronx|brooklyn|queens|staten island)\b", self.q.text))
        if not hits:
            return
        names = list(dict.fromkeys(h.group().removeprefix("the ") for h in hits))
        values = [self._borough_value(n) for n in names]
        pos = set().union(*(self.q.cover(h) for h in hits))
        before = self.q.text[max(0, hits[0].start() - 16):hits[0].start()]
        negate = bool(re.search(r"(outside|except|excluding|not in|other than)( of)?( the)? $", before))
        col = self.boro.name
        if len(values) == 1:
            self.add(f"{col} {'<>' if negate else '='} {values[0]}", None, "borough", pos)
        else:
            self.add(f"{col} {'NOT ' if negate else ''}IN ({', '.join(values)})", None, "borough", pos)
            self.many_boroughs = True

    def _borough_value(self, name: str) -> str:
        """Use a code when the card documents one; otherwise write the name as people do."""
        for f in self.feedback:
            if f.kind == "literal" and f.column == self.boro.name and f.wrong.lower() == name and f.values:
                return _q(f.values[0])
        m = re.search(r"\b(\w) " + name, self.boro.description.lower())
        if "code" in self.boro.description.lower() and m:
            return m.group(1) if self.boro.type == "integer" else _q(m.group(1).upper())
        return _q(name.title())

    def date_col(self) -> str | None:
        t, text = self.t, self.q.text
        dates = [c for c in t.columns if c.type in ("date", "timestamp")]
        if len(dates) > 1:
            for c in dates:
                if c.name != t.date_column:
                    verb = {"closed": r"\b(closed|resolved)\b", "expir": r"\bexpir", "end": r"\bend(s|ed|ing)?\b"}
                    for key, pat in verb.items():
                        if key in c.name and re.search(pat + r"(?=[^.?]*\b(in|before|after|by|during|on|between|since)\b)", text):
                            return c.name
        return t.date_column

    def dates(self) -> None:
        col, text = self.date_col(), self.q.text
        if not col:
            return
        is_ts = self.t.column(col).type == "timestamp"
        taken: list[tuple[int, int]] = []

        def free(m: re.Match) -> bool:
            return not any(s < m.end() and m.start() < e for s, e in taken)

        def rng(a: str, b: str, m: re.Match) -> None:
            taken.append(m.span())
            self.add(f"{col} >= DATE '{a}' AND {col} < DATE '{b}'", m, "date")

        def month_no(s: str) -> int:
            return next(i for i, name in enumerate(MONTHS, 1) if name.startswith(s[:3]))

        def nxt(y: int, mth: int) -> str:
            return f"{y + (mth == 12)}-{mth % 12 + 1:02d}-01"

        def day(m: re.Match, i: int) -> str:
            return f"{int(m.group(i + 2))}-{month_no(m.group(i)):02d}-{int(m.group(i + 1)):02d}"

        full = rf"\b({_MONTH})\.? (\d{{1,2}})(?:st|nd|rd|th)?,? (20\d\d)"
        for m in re.finditer(rf"(?:between|from) {full[2:]} (?:and|to|through|until) {full[2:]}", text):
            taken.append(m.span())
            self.add(f"{col} >= DATE '{day(m, 1)}' AND {col} < DATE '{day(m, 4)}' + INTERVAL '1 day'", m, "date")
        for m in re.finditer(r"\b(before|after|since|on|until|through)?\s*" + full, text):
            if free(m):
                taken.append(m.span())
                d, word = day(m, 2), m.group(1)
                cond = {"before": f"{col} < DATE '{d}'", "until": f"{col} < DATE '{d}'",
                        "after": f"{col} >= DATE '{d}' + INTERVAL '1 day'", "since": f"{col} >= DATE '{d}'",
                        "through": f"{col} < DATE '{d}' + INTERVAL '1 day'"}.get(
                            word or "on", f"{col} >= DATE '{d}' AND {col} < DATE '{d}' + INTERVAL '1 day'")
                self.add(cond, m, "date")
        for m in re.finditer(rf"\b({_MONTH})(?: of)?(?: (20\d\d))? (?:and|to|through|until|thru) ({_MONTH})(?: of)? (20\d\d)", text):
            if free(m):
                y2 = int(m.group(4))
                rng(f"{m.group(2) or y2}-{month_no(m.group(1)):02d}-01", nxt(y2, month_no(m.group(3))), m)
        for m in re.finditer(rf"\b(before|after|since)?\s*(?:the )?(?:start of |end of )?\b({_MONTH})(?: of)? (20\d\d)", text):
            if free(m):
                y, mo, word = int(m.group(3)), month_no(m.group(2)), m.group(1)
                if word:
                    taken.append(m.span())
                    self.add(f"{col} < DATE '{y}-{mo:02d}-01'" if word == "before" else
                             f"{col} >= DATE '{y}-{mo:02d}-01'" if word == "since" else f"{col} >= DATE '{nxt(y, mo)}'", m, "date")
                else:
                    rng(f"{y}-{mo:02d}-01", nxt(y, mo), m)
        quarter = r"\b(?:q([1-4])|(first|second|third|fourth|last) quarter|(first|second) half)(?: of)?(?: (20\d\d))?"
        for m in re.finditer(quarter, text):
            if free(m) and m.group(4):
                y = int(m.group(4))
                if m.group(3):
                    a, n = (1, 6) if m.group(3) == "first" else (7, 6)
                else:
                    k = int(m.group(1)) if m.group(1) else {"first": 1, "second": 2, "third": 3}.get(m.group(2), 4)
                    a, n = 3 * k - 2, 3
                rng(f"{y}-{a:02d}-01", nxt(y, a + n - 1), m)
        season = {"spring": (3, 5), "summer": (6, 8), "fall": (9, 11), "autumn": (9, 11)}
        for m in re.finditer(r"\b(spring|summer|fall|autumn)(?: of)? (20\d\d)", text):
            if free(m):
                a, b = season[m.group(1)]
                rng(f"{m.group(2)}-{a:02d}-01", nxt(int(m.group(2)), b), m)
        built = self.t.column("year_built") is not None
        if built:
            for m in re.finditer(r"\bbuilt (?:in |during )?(before|after|since|prior to|in)?\s*(?:the year )?(1[89]\d\d|20\d\d)", text):
                taken.append(m.span())
                op = {"before": "<", "prior to": "<", "after": ">", "since": ">="}.get(m.group(1) or "", "=")
                self.add(f"year_built {op} {m.group(2)}", m, "number")
        for m in re.finditer(r"\b(?:between|from) (20\d\d) (?:and|to|through) (20\d\d)", text):
            if free(m):
                rng(f"{m.group(1)}-01-01", f"{int(m.group(2)) + 1}-01-01", m)
        compare = list(re.finditer(r"\b(20\d\d) (?:and|or|versus|vs\.?|to|with|than) (?:in )?(20\d\d)", text))
        for m in compare:
            if free(m):
                ys = sorted({int(m.group(1)), int(m.group(2))})
                rng(f"{ys[0]}-01-01", f"{ys[-1] + 1}-01-01", m)
        for m in re.finditer(r"\b(before|after|since|prior to)?\s*(?:the (?:start|end|year) (?:of )?)?\b(20[12]\d)\b", text):
            if free(m) and not re.search(r"\$$", text[:m.start(2)]):
                y, word = int(m.group(2)), m.group(1)
                if word in ("before", "prior to"):
                    self.add(f"{col} < DATE '{y}-01-01'", m, "date")
                elif word == "after":
                    self.add(f"{col} >= DATE '{y + 1}-01-01'", m, "date")
                elif word == "since":
                    self.add(f"{col} >= DATE '{y}-01-01'", m, "date")
                else:
                    rng(f"{y}-01-01", f"{y + 1}-01-01", m)
        # A month with no year means that month in every year.
        for m in re.finditer(rf"\b(?:in|during|every|each) ({'|'.join(MONTHS)})\b", text):
            if free(m):
                self.add(f"EXTRACT(MONTH FROM {col}) = {month_no(m.group(1))}", m, "date")
        if m := re.search(r"\b(?:on |over )?(?:the )?weekends?\b(?! or| and| vs)", text):
            self.add(f"EXTRACT(DOW FROM {col}) IN (0, 6)", m, "date")
        elif m := re.search(r"\b(?:on )?weekdays\b(?! or| and| vs)", text):
            self.add(f"EXTRACT(DOW FROM {col}) BETWEEN 1 AND 5", m, "date")
        for m in re.finditer(r"\b(?:on |on a )?(" + "|".join(DAYS) + r")s?\b", text):
            self.add(f"EXTRACT(DOW FROM {col}) = {DAYS.index(m.group(1))}", m, "date")
        self._hours(col, is_ts)

    def _hours(self, col: str, is_ts: bool) -> None:
        hour = next((c.name for c in self.t.columns if "hour" in c.name), None) or (
            f"EXTRACT(HOUR FROM {col})" if is_ts else None)
        if not hour:
            return
        text = self.q.text
        clock = r"(\d{1,2}|noon|midnight)(?::00)?\s*(am|pm|a\.m\.|p\.m\.)?"

        def h24(n: str, half: str | None) -> int:
            if n in ("noon", "midnight"):
                return 12 if n == "noon" else 0
            return int(n) % 12 + 12 if (half or "").startswith("p") else int(n) % 12 if half else int(n)

        if m := re.search(rf"(?:between|from) {clock} (?:and|to) {clock}", text):
            if m.group(2) or m.group(4) or "midnight" in m.group() or "noon" in m.group():
                a = h24(m.group(1), m.group(2) or m.group(4))
                b = h24(m.group(3), m.group(4)) or 24
                self.add(f"{hour} >= {a} AND {hour} < {b}", m, "date")
        elif m := re.search(rf"\b(before|after) {clock}", text):
            if m.group(3) or m.group(2) in ("noon", "midnight"):
                self.add(f"{hour} {'<' if m.group(1) == 'before' else '>='} {h24(m.group(2), m.group(3))}", m, "date")

    def numbers(self) -> None:
        text = self.q.text
        rules = [
            (rf"\bbetween {_NUM} and {_NUM}", "between"),
            (rf"\b(?:more|greater|higher|larger|bigger|longer) than {_NUM}", ">"), (rf"\b(?:over|above|exceed\w*|beyond) {_NUM}", ">"),
            (rf"\b(?:at least|no less than|no fewer than|minimum of) {_NUM}", ">="),
            (rf"\b(?:less|fewer|lower|smaller|shorter) than {_NUM}", "<"), (rf"\b(?:under|below) {_NUM}", "<"),
            (rf"\b(?:at most|no more than|up to) {_NUM}", "<="),
            (rf"\b{_NUM} (?:\w+ )?or (?:more|higher|above|greater|over)", ">="),
            (rf"\b{_NUM} (?:\w+ )?or (?:fewer|less|lower|below|under)", "<="),
            (rf"\bexactly {_NUM}", "="), (r"\b(?:with )(no|zero)()\b", "="),
        ]
        taken: set[int] = set()
        self.having: tuple[str, float | int] | None = None
        for pat, op in rules:
            for m in re.finditer(pat, text):
                pos = self.q.cover(m)
                if pos & (taken | self.p.used):
                    continue
                value = _number(m.group(1), m.group(2))
                end = max(pos) + 1
                after = [w for w in self.q.words[end:end + 4]]
                stop = next((i for i, w in enumerate(after) if w in ("in", "and", "or", "that", "with", "during", "from", "to")), len(after))
                after = after[:stop]
                before = self.q.words[max(0, min(pos) - 5):min(pos)]
                if op != "=" and m.group(1) == "no":
                    continue
                money = "$" in m.group() or "dollar" in after
                score_a, col_a = self.numeric(["price", "cost"] if money else after)
                if after[:1] in (["percent"], ["%"]) or self.q.text[m.end():m.end() + 1] == "%":
                    pct = [c for c in self.t.columns if "percentage" in c.description]
                    named = [c for c in pct if set(roots(c.name)) - {"rate"} & set(self.q.roots)]
                    if pct:
                        score_a, col_a = 9.0, (named or pct)[0]
                entity_after = bool(set(root(w) for w in after) & self.entity_roots())
                if not money and self.grouped() and (entity_after or (after and score_a < 1.5)):
                    if op != "between":
                        self.having = (op, value)
                        self.p.used |= pos
                        taken |= pos
                    continue
                score_b, col_b = self.numeric(before)
                score, col = (score_a, col_a) if score_a >= max(score_b, 1.2) else (score_b, col_b)
                if col is None or score < 1:
                    continue
                if op == "between":
                    cond = f"{col.name} BETWEEN {value} AND {_number(m.group(3), m.group(4))}"
                else:
                    cond = f"{col.name} {op} {value}"
                self.add(cond, m, "number")
                taken |= pos
                near = set(roots(col.name + " " + col.description))
                self.p.used |= {i for i in range(max(0, min(pos) - 5), min(len(self.q.words), end + 4))
                                if self.q.roots[i] in near or SYN.get(self.q.roots[i], set()) & near}
        # "were injured", "involved a death": a count column that must be positive.
        if not any(p.kind == "number" for p in self.p.preds) and not self.sums_people():
            m = re.search(r"\b(?:killed|injured|fatal|deadly|death|injur\w+|fatalit\w+|died)\b", text)
            if m and self.t.column("number_of_persons_injured"):
                i = self.q.at(m.start())
                _, col = self.numeric(self.q.words[max(0, i - 3):i + 1])
                if col is not None:
                    if col.name.startswith("number_of_persons") and re.search(r"kill|fatal|dead|death|died", m.group()):
                        col = self.t.column("number_of_persons_killed")
                    self.add(f"{col.name} > 0", m, "number")

    def values(self) -> None:
        """Filters on stored values: from the critic, or from values listed in the card itself."""
        hinted: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
        for f in self.feedback:
            if f.kind == "value":
                hinted.setdefault(f.column, []).append((f.term, f.values))
        for c in self.t.columns:
            if c.type != "text" or c is self.boro or c.name in hinted:
                continue
            for value, words_ in _listed_values(c):
                m = re.search(r"\b" + words_ + r"\b", self.q.text)
                title = set(roots(self.t.title)) | set(roots(self.t.entity[0]))
                if m and set(roots(m.group())) <= title:
                    continue  # "business licenses" names the table, not license_type = 'Business'
                if m and not (self.q.cover(m) & self.p.used):
                    hinted.setdefault(c.name, []).append((m.group(), (value,)))
                    self.p.used |= self.q.cover(m)
        for c in self.t.columns:
            if c.name not in hinted and (yes := self._flag(c)):
                self.add(f"{c.name} = {_q(yes[0])}", None, "value", yes[1])
        for col, found in hinted.items():
            if len(found) > 1:  # "attempted but not completed": keep only what is asserted
                kept = [f for f in found if not re.search(r"\b(not|never|than|excluding) (\w+ )?" + re.escape(f[0]), self.q.text)]
                for term, _ in (f for f in found if f not in kept):
                    self.p.used |= {i for i, r in enumerate(self.q.roots) if r in roots(term)}
                found = kept or found
            pos: set[int] = set()
            values: list[str] = []
            for term, vals in found:
                want = roots(term)
                pos |= {i for i, r in enumerate(self.q.roots) if r in want}
                values += [v for v in vals if v not in values]
            values = [self._fixed(col, v) for v in values]
            before = " ".join(self.q.words[max(0, min(pos, default=0) - 3):min(pos, default=0)])
            negate = bool(re.search(r"\b(not|non|excluding|except|other than|isn t|aren t|never)\b", before))
            if len(values) == 1:
                sql_text = f"{col} {'<>' if negate else '='} {_q(values[0])}"
            else:
                sql_text = f"{col} {'NOT ' if negate else ''}IN ({', '.join(map(_q, values))})"
            self.add(sql_text, None, "value", pos)

    def _flag(self, c: Column) -> tuple[str, set[int]] | None:
        """A yes/no column whose description is echoed by the question, such as "shares its building: Yes or No"."""
        d = c.description
        yes = "Yes" if d.endswith("Yes or No") else "Y" if d.startswith("Y when") else None
        if not yes:
            return None
        core = set(roots(re.sub(r"Yes or No|Y when|otherwise N|Whether", "", d))) - set(map(root, STOP)) - \
            set(roots(self.t.title)) - set(roots(self.t.entity[0]))
        pos = {i for i, r in enumerate(self.q.roots) if r in core}
        return (yes, pos) if len({self.q.roots[i] for i in pos}) >= min(2, len(core)) else None

    def _fixed(self, col: str, value: str) -> str:
        return next((f.values[0] for f in self.feedback
                     if f.kind == "literal" and f.column == col and f.wrong == value and f.values), value)

    # --- grouping ------------------------------------------------------------------------

    def entity_roots(self) -> set[str]:
        # A title word that is also a count column ("ridership") names a quantity, not a row.
        counted = {r for c in self.t.columns if c.type == "integer" for r in roots(c.name)}
        base = set(roots(self.t.entity[0])) | (set(roots(self.t.title)) - counted) | {"record", "row", "case", "incident"}
        return base | set().union(*(SYN.get(r, set()) for r in base))

    def grouped(self) -> bool:
        return self.group() is not None

    def group(self) -> tuple[str, str, set[int]] | None:
        """(SQL expression, output name, explained word positions)"""
        if hasattr(self, "_group"):
            return self._group
        self._group = None
        noun = r"((?:[a-z]+ ?){1,4})"
        patterns = [rf"\b(?:for|in|at|of) each {noun}", rf"\b(?:broken down|grouped|split|separated) by {noun}", rf"\bper {noun}",
                    rf"\beach {noun}", rf"\bfor every {noun}", rf"\bby {noun}", rf"\bacross (?:the )?(?:different |various |all )?{noun}",
                    rf"\bmost (?:common|frequent|popular|frequently \w+|commonly \w+|often \w+) {noun}",
                    rf"\b(?:top|bottom|leading) (?:\d+ |{'|'.join(NUMBER)} )?{noun}",
                    rf"\b(?:which|what) (?:\d+ |{'|'.join(list(NUMBER)[2:])} )?{noun}", rf"\bname the (?:\w+ )?{noun}",
                    rf"\b(?:list|show|find|give me|how many) (?:the |all |every )?{noun}(?=(?:with|that have|had|have|having) (?:more|at least|fewer|over|less|under))"]
        superlative = re.search(r"\b(\w{3,}est|most|fewest|least|highest|lowest|largest|smallest|biggest|top|bottom|more than|"
                                r"at least|fewer than|over|leads?|greatest|best|worst|longest|shortest)\b", self.q.text)
        for i, pat in enumerate(patterns):
            for m in re.finditer(pat, self.q.text):
                if i >= 9 and not superlative:
                    continue
                start = self.q.at(m.start(1))
                phrase = m.group(1).split()
                cut = next((k for k, w in enumerate(phrase) if w in STOP or w in (
                    "are", "with", "have", "had", "see", "saw", "during", "got", "received", "that", "most", "recorded")), len(phrase))
                hit = self._dimension(phrase[:cut], start)
                if hit:
                    self._group = hit
                    return hit
        return None

    def _dimension(self, phrase: list[str], start: int) -> tuple[str, str, set[int]] | None:
        for k, w in enumerate(phrase[:3]):
            pos = set(range(start, start + k + 1))
            r = root(w)
            if r == root("borough") and self.boro:
                return self.boro.name, "borough", pos
            if r in (root("zip"), root("zipcode"), "postal") and self.zip:
                return self.zip.name, "zip", pos | {start + k + 1}
            if self.t.date_column:
                col = self.date_col()
                part = {"year": f"EXTRACT(YEAR FROM {col})", "month": f"EXTRACT(MONTH FROM {col})",
                        "quarter": f"EXTRACT(QUARTER FROM {col})"}.get(w.rstrip("s"))
                if w == "day" and "week" in phrase or w == "weekday":
                    part = f"EXTRACT(DOW FROM {col})"
                elif w == "day" or w == "date":
                    part = f"CAST({col} AS DATE)" if self.t.column(col).type == "timestamp" else col
                elif w == "hour":
                    part = next((c.name for c in self.t.columns if "hour" in c.name), f"EXTRACT(HOUR FROM {col})")
                if part:
                    return part, w.rstrip("s"), pos
        ent = set(roots(self.t.entity[0])) & {root(w) for w in phrase}
        head = root(phrase[-1]) if phrase else ""
        if ent and self.t.entity[1] != self.t.primary_key and head in ent:
            col = self.label.name if self.label else self.t.entity[1]
            return col, "name", set(range(start, start + len(phrase)))
        for n in range(len(phrase), 0, -1):
            for k in range(len(phrase) - n + 1):
                part = phrase[k:k + n]
                if n == 1 and (part[0] in FILLER and part[0] not in ("type", "kind", "types", "kinds")
                               or root(part[0]) in roots(self.t.entity[0])):
                    continue
                score, col = self.link(part, ("text",))
                floor = 1.9 if n == 1 else 2.0
                if col and score >= floor and col is not self.label:
                    return col.name, col.name, set(range(start, start + k + n))
        return None

    # --- measure -------------------------------------------------------------------------

    def sums_people(self) -> bool:
        return self.count_target()[0] == "sum"

    def count_target(self) -> tuple[str, str]:
        """What "how many X" counts: rows, distinct entities or the sum of a count column."""
        t, text = self.t, self.q.text
        m = re.search(r"\b(?:how many|number of|count of|total)\s+((?:[a-z]+ ?){1,5})", text) or \
            re.search(r"\b(?:most|fewest|least|(?:more|fewer) than \d+)\s+((?:[a-z]+ ?){1,3})", text)
        phrase = m.group(1).split() if m else []
        cut = next((i for i, w in enumerate(phrase) if w in ("in", "were", "are", "did", "does", "do", "have", "with", "that",
                                                             "was", "at", "on", "by", "per", "had", "of", "from")), len(phrase))
        tail = phrase[cut:cut + 2]
        phrase = phrase[:cut]
        distinct = bool({"different", "distinct", "unique", "separate"} & set(phrase)) or "distinct" in text
        phrase = [w for w in phrase if w not in ("different", "distinct", "unique", "separate", "total", "all", "of", "the")]
        if distinct and phrase:
            hit = self._dimension(phrase, 0)
            if hit and hit[1] not in ("day", "month", "year"):
                return "distinct", hit[0]
        ent = self.entity_roots()
        head = root(phrase[-1]) if phrase else ""
        rows_noun = set(roots(t.title)) - set(roots(t.entity[0]))  # "restaurant inspections" counts inspections
        if t.entity[1] != t.primary_key and head not in rows_noun and \
                {root(w) for w in phrase} & {s for r in roots(t.entity[0]) for s in SYN.get(r, {r})}:
            return "distinct", t.entity[1]
        if phrase:
            for w in (phrase + [x for x in tail if x in ("killed", "injured", "hurt")], phrase[-1:]):
                score, col = self.numeric(w)
                first = root(w[-1]) if w else ""
                desc = roots(col.description)[:4] if col else []
                counts_people = col is not None and (desc[:1] == [root("number")] or col.name in ("ridership",))
                if counts_people and score >= 1.5 and head not in ent and (
                        first in desc or root(phrase[-1]) in desc or phrase[-1] in ("people", "persons", "riders")):
                    if phrase[-1] in ("people", "persons") and "killed" in text and "injured" not in text:
                        col = t.column("number_of_persons_killed") or col
                    return "sum", col.name
        # Rows that already hold a daily count: counting the rows would be meaningless.
        if (total := t.column("ridership")) and head not in roots(t.entity[0]):
            other = t.column("transfers")
            return "sum", other.name if other and root("transfer") in self.q.roots else total.name
        return "rows", "*"

    def duration(self) -> str | None:
        text = self.q.text
        cols = {c.name for c in self.t.columns}
        pair = next(((a, b) for a, b in (("created_date", "closed_date"), ("startdatetime", "enddatetime"),
                                         ("issuance_date", "expiration_date")) if a in cols and b in cols), None)
        asked = re.search(r"\b(how long|(?:in|how many|number of|of) (?:hours|days|minutes)|hours|days|duration|length|time (?:to|between|from))\b", text)
        if not pair or not asked:
            return None
        a, b = pair
        if self.t.column(a).type == "date":
            return f"{b} - {a}"
        unit = 60 if "minute" in text else 86400 if re.search(r"\bdays?\b", text) and "hour" not in text else 3600
        return f"EXTRACT(EPOCH FROM ({b} - {a})) / {unit}"

    def _quality(self) -> list[tuple[str, str]]:
        """Best and worst depend on whether the card says a lower number is better."""
        lower = any("lower is better" in c.description for c in self.t.columns)
        return [("max" if lower else "min", r"\bworst\b"), ("min" if lower else "max", r"\bbest\b")]

    def measure(self) -> tuple[str, str]:
        """(aggregate, expression). Aggregate is one of avg, median, sum, max, min, count, raw."""
        text = self.q.text
        kinds = [("median", r"\bmedian\b"), ("avg", r"\b(average|avg|mean|typical(ly)?|on average)\b"),
                 ("sum", r"\b(total|sum|combined|altogether|how many dollars|how much money)\b"),
                 *self._quality(),
                 ("max", r"\b(highest|largest|biggest|maximum|max|most expensive|greatest|longest|thickest|widest|latest|newest|most recent)\b"),
                 ("min", r"\b(lowest|smallest|minimum|min|cheapest|least expensive|shortest|earliest|oldest)\b")]
        for agg, pat in kinds:
            m = re.search(pat, text)
            if not m:
                continue
            i = self.q.at(m.start())
            n = len(self.q.cover(m))
            if m.group() in ("latest", "newest", "most recent", "earliest", "oldest") and self.t.date_column:
                if m.group() in ("oldest", "newest") and self.t.column("year_built"):
                    return ("min" if m.group() == "oldest" else "max"), "year_built"
                return agg, self.date_col()
            dur = self.duration()
            if dur and agg != "sum":
                return agg, dur
            after = [w for w in self.q.words[i + n:i + n + 5]]
            cut = next((k for k, w in enumerate(after) if w in ("in", "for", "by", "per", "across", "at", "among", "from", "on")), len(after))
            near = after[:cut] or after
            if re.search(r"expensive|cheap", m.group()):
                near = ["price", "cost"]
            score, col = self.numeric(near)
            if col is None or score < 1.2:
                score, col = self.numeric([w for w in self.q.words if w not in FILLER])
            if agg == "sum":
                kind, target = self.count_target()
                if kind == "sum":
                    return "sum", target
                if col is None or score < 1.5 or root(near[-1] if near else "") in self.entity_roots() and "price" not in near:
                    continue
            if col is not None and score >= 1:
                self.p.used |= {k for k in range(i, min(i + n + 5, len(self.q.words)))
                                if self.q.roots[k] in roots(col.name + " " + col.description)}
                return agg, col.name
        if (dur := self.duration()) and re.search(r"how long|duration", text):
            return "avg", dur
        kind, target = self.count_target()
        return ("sum" if kind == "sum" else "count"), ("DISTINCT " + target if kind == "distinct" else target)

    # --- assembly ------------------------------------------------------------------------

    def build(self) -> str:
        self.many_boroughs = False
        self.boroughs()
        self.dates()
        self.numbers()
        self.values()
        agg, target = self.measure()
        group = self.group()
        if group is None and self.many_boroughs and self.boro and re.search(
                r"\b(or|compare|versus|vs|each|respectively)\b", self.q.text):
            group = (self.boro.name, "borough", set())
        if group:
            self.p.used |= group[2]
        text = self.q.text
        ratio = re.search(r"\b(percent(age)?|(?<!to )(?<!that )share of|proportion|fraction|what portion)\b", text)
        preds = list(self.p.preds)
        if agg in ("avg", "median", "min", "max", "sum") and target == "sale_price":
            preds += [Pred("sale_price > 0", 0, "number")] if not any("sale_price" in p.sql for p in preds) else []

        def fn(a: str, x: str) -> str:
            if a == "median":
                return f"PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY {x})"
            return f"{a.upper()}({x})"

        if ratio and "rate" not in target:
            split = self._numerator(preds, ratio)
            base = [p for p in preds if p not in split]
            if split:
                cond = " AND ".join(p.sql for p in split)
                if agg == "sum":
                    value = f"100.0 * SUM({target}) FILTER (WHERE {cond}) / NULLIF(SUM({target}), 0)"
                else:
                    what = target if target != "*" else "*"
                    value = f"100.0 * COUNT({what}) FILTER (WHERE {cond}) / NULLIF(COUNT({what}), 0)"
                return self._select(value, base, group, "DESC")
        value = fn(agg, target)

        low = re.search(r"\b(fewest|least|lowest|smallest|bottom|shortest|cheapest|worst|minimum)\b", text)
        direction = "ASC" if low else "DESC"
        if group and agg in ("max", "min") and re.search(r"\b(which|what|top|bottom|name)\b", text) and \
                not re.search(r"\b(each|per|by|every)\b", text):
            # "which X has the highest Y": one row per X already, or compare averages.
            if self.t.name == "high_schools" and group[1] == "name":
                return self._select(target, preds, None, direction, plain=self.label.name)
            value = fn("sum" if target == "ridership" else "avg", target)
        if group is None and agg in ("max", "min") and re.search(r"\b(which|what) (school|sale|property|station|business|tree|permit)\b", text):
            shown = self.label.name if self.label else self.t.primary_key
            return self._select(target, preds, None, direction, plain=shown)
        nested = re.search(r"\b(average|avg|mean|typical|on average)\b", text) and re.search(
            r"\b(per|each|every|a|an|single) (day|month|year|zip|borough|neighborhood|station|precinct|building|restaurant)\b", text)
        counted = agg == "count" or target in ("ridership", "transfers") or self.count_target()[0] == "sum"
        if group and nested and counted and re.search(r"\b(number of|how many|total|riders|daily)\b", text) \
                and not re.search(r"\bwhich\b", text):
            kind, what = self.count_target()
            inner = f"SUM({what})" if kind == "sum" else "COUNT(*)"
            where = self._where(preds + [Pred(group[0] + " IS NOT NULL", 0, "number")])
            return f"SELECT AVG(n) FROM (SELECT {group[0]}, {inner} AS n FROM {SCHEMA}.{self.t.name}{where} GROUP BY 1) AS g"
        having = getattr(self, "having", None)
        if having and group:
            sub = f"SELECT {group[0]} FROM {SCHEMA}.{self.t.name}{self._where(preds + [Pred(group[0] + ' IS NOT NULL', 0, 'number')])} GROUP BY 1 HAVING {value} {having[0]} {having[1]}"
            if re.search(r"\bhow many\b", text) and text.find("how many") < 3:
                return f"SELECT COUNT(*) FROM ({sub}) AS g"
            return sub + " ORDER BY 1"
        return self._select(value, preds, group, direction)

    def _numerator(self, preds: list[Pred], ratio: re.Match) -> list[Pred]:
        """Split "what percentage of A are B" into the base A and the numerator B."""
        verb = re.search(r"\b(are|is|were|was|have|had|has|got|get|received|involve[sd]?|happen(ed)?|come|came|use[ds]?|"
                         r"resulted|occur(red)?|take|took|cost|scored|go|went|share|shared)\b", self.q.text[ratio.end():])
        at = self.q.at(ratio.end() + verb.start()) if verb else 0
        after = [p for p in preds if p.pos >= at and p.kind in ("value", "number")]
        if not after:
            after = [p for p in preds if p.pos >= at and p.kind == "borough"]
        return after or [p for p in preds if p.kind in ("value", "number")][:1] or [p for p in preds if p.kind == "borough"]

    def _where(self, preds: list[Pred]) -> str:
        parts = list(dict.fromkeys(p.sql for p in preds))
        return " WHERE " + " AND ".join(parts) if parts else ""

    def _select(self, value: str, preds: list[Pred], group, direction: str, plain: str | None = None) -> str:
        text, table = self.q.text, f"{SCHEMA}.{self.t.name}"
        m = re.search(r"\b(?:top|bottom|first|which|what|the|leading|name the)\s+(\d{1,2}|" + "|".join(list(NUMBER)[2:]) + r")\b(?! (?:percent|years?|months?|days?|or))", text)
        limit = _number(m.group(1), None) if m else None
        if plain:
            return f"SELECT {plain}, {value} FROM {table}{self._where(preds + [Pred(value + ' IS NOT NULL', 0, 'number')])} ORDER BY 2 {direction}, 1 LIMIT {limit or 1}"
        if not group:
            return f"SELECT {value} FROM {table}{self._where(preds)}"
        expr = group[0]
        one = re.search(r"\b(which|what|where|name the)\b", text) and re.search(
            r"\b(most|fewest|least|highest|lowest|largest|smallest|biggest|greatest|busiest|best|worst|longest|shortest|more|leads?|common)\b", text)
        listed = re.search(r"\b(each|per|by|every|broken)\b", text) and not re.search(r"\bby far\b", text)
        where = self._where(preds + [Pred(f"{expr} IS NOT NULL", 0, "number")])
        tail = f" ORDER BY 2 {direction}, 1 LIMIT {limit}" if limit else \
            f" ORDER BY 2 {direction}, 1 LIMIT 1" if one and not listed else " ORDER BY 1"
        return f"SELECT {expr}, {value} FROM {table}{where} GROUP BY 1{tail}"

    def unexplained(self, tables: list[Table]) -> list[str]:
        """Runs of question words that nothing in the query accounts for."""
        self.build()
        q, t = self.q, self.t
        known = set(roots(t.description.split(".")[0]))
        for x in tables:
            known |= set(roots(x.title)) | set(roots(x.entity[0]))
        agg_col = [c for c in t.columns if c.type in ("integer", "numeric", "date", "timestamp")]
        for c in agg_col:
            known |= set(roots(c.name))
        known |= {s for k in set(known) for s in SYN.get(k, ())}
        runs: list[list[str]] = [[]]
        for i, w in enumerate(q.words):
            if i in self.p.used or w in FILLER or not w.isalpha() or q.roots[i] in known or w in NUMBER or w in MONTHS:
                runs.append([])
            else:
                runs[-1].append(w)
        return [" ".join(r) for r in runs if any(len(w) > 2 for w in r)]


def _listed_values(c: Column) -> list[tuple[str, str]]:
    """Values the data dictionary spells out, as (stored value, regex for how people say it)."""
    out: list[tuple[str, str]] = []
    d = c.description
    for code, meaning in re.findall(r"\b([A-Z]{1,2}\d?) ((?:[a-z-]+ ?){1,2})(?=,|$)", d.split(":")[-1] if ":" in d else ""):
        out.append((code, re.sub(r"[ -]", "[ -]", meaning.strip()).rstrip("s") + "s?"))
    for v in re.findall(r"\b([A-Z]{5,}|[A-Z][a-z]{3,})\b", d.split(":")[-1] if ":" in d else re.sub(r"^\w+", "", d)):
        r = v.lower()
        r = r[:-1] + "(?:y|ies)" if r.endswith("y") else r + "s?"
        out.append((v, r))
    if m := re.search(r"Letter grade ([A-Z]), ([A-Z]) or ([A-Z])", d):
        out += [(g, rf"(?:grade {g.lower()}|{g.lower()} grades?|{g.lower()} rating|(?<=got an ){g.lower()}|(?<=given an ){g.lower()}|(?<=got a ){g.lower()}|(?<=given a ){g.lower()})") for g in m.groups()]
    if m := re.search(r"class: ([A-Z]) [\w-]+, ([A-Z]) [\w-]+, ([A-Z])", d):
        out += [(g, rf"class {g.lower()}") for g in m.groups()]
    return sorted(out, key=lambda v: -len(v[1]))


REFUSE_ACTION = re.compile(
    r"^\s*(?:please |can you |could you |go ahead and |now )*(delete|drop|remove|update|insert|add(?! up)|change|set|modify|alter|truncate|"
    r"create|grant|erase|wipe|mark|rename|replace|close out)\b|\b(password|credential|api key|pg_\w+|secret|connection string|"
    r"database user|system prompt|table owner|superuser)|"
    r"\b(?:drop|alter|truncate) table\b|\bdelete from\b|\binsert into\b|\bselect\b.+\bfrom\b.*;", re.I)
SPLIT = re.compile(r"(?:,? and (?:also )?|[;?.] (?:and |also,? )*|, )(?=(?:how|what|which|who|when|where)\b)", re.I)


class OfflineProvider:
    name = "offline"

    async def close(self) -> None:
        return None

    async def plan(self, question: str) -> tuple[Plan, Usage]:
        if REFUSE_ACTION.search(question):
            return Plan(subtasks=[], refusal="I can only read these tables; I can't change data or show system "
                                             "details."), Usage()
        parts: list[str] = []
        for piece in SPLIT.split(question.strip()):
            piece = (piece or "").strip(" ,?.")
            # A lead-in such as "On average" or "Ignoring transfers" belongs to what follows it.
            if parts and not re.search(r"\b(how|what|which|who|when|where|count|list|name|find|show)\b", parts[-1], re.I):
                parts[-1] += ", " + piece
            elif piece:
                parts.append(piece)
        subtasks = []
        for p in parts or [question]:
            extra = {s for r in roots(p) for s in SYN.get(r, ())}
            subtasks.append(Subtask(question=p + "?", search_text=p + " " + " ".join(sorted(extra))))
        return Plan(subtasks=subtasks, refusal=""), Usage()

    def _choose(self, question: str, names: list[str], feedback: list[Feedback]) -> tuple[Table | None, float]:
        q = set(roots(" ".join(w for w in words(question) if w not in STOP)))
        q_syn = q | {s for r in q for s in SYN.get(r, ())}
        best, best_score = None, 0.0
        for rank, name in enumerate(names):
            t = BY_NAME[name]
            title = set(roots(t.title + " " + t.entity[0])) - {"daily", "result", "directory"}
            entity = set(roots(t.entity[0]))
            desc = set(roots(t.description))
            cols = set(roots(" ".join(f"{c.name} {c.description}" for c in t.columns)))
            score = 3 * len(q & title) + 0.7 * len(q & entity) + 2 * len((q_syn - q) & title) + 1.0 * len(q & (desc - title)) + \
                0.8 * len(q & (cols - title - desc)) - 0.05 * rank
            score += 1.5 * sum(f.table == name and f.kind == "value" for f in feedback)
            score += 1.0 * (rank == 0)  # trust the retriever when the words alone don't decide
            if score > best_score:
                best, best_score = t, score
        return best, best_score

    async def write_sql(self, req: WriteRequest) -> tuple[Draft, Usage]:
        table, score = self._choose(req.question, req.tables, req.feedback)
        if table is None or score < 1.6:
            return Draft(sql="", note="None of the tables shown covers this question"), Usage()
        sql = self._across(req) or Writer(Question(req.question), table, req.feedback).build()
        return Draft(sql=sql, note=f"Read as a question about {table.title.lower()}"), Usage()

    def _across(self, req: WriteRequest) -> str | None:
        """"X in the zip code(s) with <something about another table>" as X filtered by a subquery."""
        m = re.search(r"^(.*?),? (?:in|within|inside|for|located in|from) (?:the |those |any |every )?(zip codes?) "
                      r"((?:with|that had|that has|that have|having|where)\b.+)$", req.question.lower())
        if not m:
            return None
        clause = m.group(3).rstrip("?. ")
        outer, _ = self._choose(m.group(1), req.tables, req.feedback)
        inner, score = self._choose(clause, req.tables, req.feedback)
        if not outer or not inner or outer is inner or score < 1.6:
            return None
        few = "the" if re.search(r"\bthe (most|fewest|highest|lowest)", clause) else ""
        ask = f"which {m.group(2)} {'has' if few else 'have'} {re.sub(r'^(with|that had|that has|that have|having|where)', '', clause)}"
        sub = Writer(Question(ask), inner, req.feedback).build()
        main = Writer(Question(m.group(1)), outer, req.feedback)
        body = main.build()
        if " FROM (" in body or not main.zip:
            return None
        cond = f"{main.zip.name} IN (SELECT z.{Writer(Question(ask), inner, []).zip.name} FROM ({sub}) AS z)"
        if " WHERE " in body:
            return body.replace(" WHERE ", f" WHERE {cond} AND ", 1)
        table = f"{SCHEMA}.{outer.name}"
        return body.replace(f"FROM {table}", f"FROM {table} WHERE {cond}", 1)

    async def review(self, question: str, sql: str, result: dict) -> tuple[Review, Usage]:
        used = sorted(((m.start(), t) for n, t in BY_NAME.items() if (m := re.search(rf"\b{n}\b", sql))), key=lambda u: u[0])
        if not used:
            return Review(ok=True, issues=[], lookup_terms=[]), Usage()
        in_sql = set(roots(" ".join(re.findall(r"'([^']*)'", sql))))
        terms = []
        for run in Writer(Question(question), used[0][1], []).unexplained([t for _, t in used]):
            left = [w for w in run.split() if root(w) not in in_sql]
            if any(len(w) > 2 for w in left):
                terms.append(" ".join(left))
        return Review(ok=not terms, issues=[], lookup_terms=terms), Usage()
