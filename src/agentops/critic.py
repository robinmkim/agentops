"""The critic's evidence: facts from the database that a language model can't know.

`check_literals` finds text filters that match nothing because the value is stored
differently. `locate_terms` finds which column holds a word from the question.
"""
from __future__ import annotations

import asyncio
import difflib
import re

import sqlglot
from sqlglot import exp

from .catalog import BY_NAME
from .embeddings import STOP, stem, words
from .providers.base import Feedback
from .tools import Tools

# Borough spellings and codes used across the public NYC datasets.
BOROUGHS = {
    "manhattan": ("manhattan", "m", "mn", "1", "new york"), "bronx": ("bronx", "x", "bx", "2", "the bronx"),
    "brooklyn": ("brooklyn", "k", "bk", "3", "kings"), "queens": ("queens", "q", "qn", "4"),
    "staten island": ("staten island", "r", "si", "5", "richmond"),
}


def root(w: str) -> str:
    """Crude stem, so that 'closed'/'close' and 'injured'/'injuries' meet. Applied to both sides."""
    w = stem(w)
    for suffix in ("ations", "ation", "est", "ings", "ing", "ied", "ed", "ion", "ial", "y", "e"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 4:
            w = w[: -len(suffix)]
            if suffix in ("ed", "ing", "ings") and len(w) > 4 and w[-1] == w[-2] and w[-1] not in "ls":
                w = w[:-1]  # transferred -> transfer
            return w
    return w


def roots(text: str) -> list[str]:
    return [root(w) for w in words(text)]


def _borough(value: str) -> str | None:
    v = value.strip().lower()
    return next((b for b, forms in BOROUGHS.items() if v in forms), None)


def nearest_value(wanted: str, stored: list[str]) -> str | None:
    """The stored value a person most likely meant, or None."""
    low = {str(s).lower(): s for s in stored}
    if wanted.lower() in low:
        return low[wanted.lower()]
    b = _borough(wanted)
    if b:
        hit = next((s for s in stored if _borough(str(s)) == b), None)
        if hit is not None:
            return hit
    want = set(roots(wanted))
    overlap = [s for s in stored if want and (want <= set(roots(str(s))) or set(roots(str(s))) <= want)]
    if len(overlap) == 1:
        return overlap[0]
    close = difflib.get_close_matches(wanted.lower(), low, n=1, cutoff=0.82)
    return low[close[0]] if close else None


def _text_equalities(sql_text: str) -> list[tuple[str, str, str]]:
    """(table, column, literal) for each `column = 'text'` or `column IN ('text', ...)`."""
    tree = sqlglot.parse_one(sql_text, read="postgres")
    alias = {t.alias_or_name.lower(): t.name.lower() for t in tree.find_all(exp.Table)}
    names = [n for n in alias.values() if n in BY_NAME]
    out = []
    for node in tree.find_all(exp.EQ, exp.NEQ, exp.In):
        col = node.this
        if not isinstance(col, exp.Column):
            continue
        table = alias.get(col.table.lower()) if col.table else next(
            (n for n in names if BY_NAME[n].column(col.name.lower())), None)
        meta = BY_NAME[table].column(col.name.lower()) if table in BY_NAME else None
        if meta is None or meta.type != "text":
            continue
        literals = node.expressions if isinstance(node, exp.In) else [node.expression]
        out += [(table, meta.name, x.this) for x in literals if isinstance(x, exp.Literal) and x.is_string]
    return out


async def check_literals(tools: Tools, sql_text: str) -> list[Feedback]:
    found = _text_equalities(sql_text)
    profiles = await asyncio.gather(*(tools.profile_column(t, c) for t, c, _ in found))
    out = []
    for (table, column, literal), prof in zip(found, profiles, strict=True):
        if literal in prof["values"] or not prof["complete"]:
            continue
        near = nearest_value(literal, prof["values"])
        shown = ", ".join(repr(v) for v in prof["values"][:12])
        hint = f"Use {near!r}." if near else f"Stored values include {shown}."
        out.append(Feedback("literal", f"{table}.{column} never equals {literal!r}. {hint}", table, column,
                            literal, (near,) if near else ()))
    return out


def _match(term: list[str], value: str) -> float:
    """How well a phrase names a stored value, from 0 to 1."""
    have = roots(value)
    if not term or not have:
        return 0.0
    hit = sum(any(t == h or (len(t) >= 5 and h.startswith(t)) for h in have) for t in term)
    return hit / len(term) if hit == len(term) else 0.0


async def locate_terms(tools: Tools, tables: list[str], terms: list[str]) -> list[Feedback]:
    """Find stored values named by `terms`, looking in text columns of `tables`."""
    skip = re.compile(r"boro|zip|unique", re.I)
    cols = [(t, c.name) for t in tables for c in BY_NAME[t].columns
            if c.type == "text" and not skip.search(c.name + " " + c.description)]
    if not terms or not cols:
        return []
    profiles = await asyncio.gather(*(tools.profile_column(t, c) for t, c in cols))
    out: list[Feedback] = []
    for phrase in terms:
        ws = [w for w in words(phrase) if w not in STOP]
        # Longest part of the phrase first, then whatever is left on either side of it.
        spans = [(i, i + n) for n in range(len(ws), 0, -1) for i in range(len(ws) - n + 1)]
        used: set[int] = set()
        for i, j in spans:
            if not used & set(range(i, j)):
                hit = _locate(" ".join(ws[i:j]), cols, profiles)
                rival = next((f for f in out if hit and (f.table, f.column) == (hit.table, hit.column)
                              and set(f.values) < set(hit.values)), None)
                if hit and not rival:  # "St" adds nothing once "Grand Central" picked one station
                    out.append(hit)
                    used |= set(range(i, j))
        if not used and ws:
            near = [h for h in await tools.search_values(ws, tables) if h["score"] >= FUZZY]
            if near:
                h = max(near, key=lambda h: h["score"])
                out.append(_value_feedback(h["term"], h["table"], h["column"], (h["value"],)))
    return out


# Similarity above which a differently spelled value counts as a match. Chosen on the dev split.
FUZZY = 0.34


def _value_feedback(term: str, table: str, column: str, values: tuple[str, ...]) -> Feedback:
    listed = ", ".join(repr(v) for v in values)
    return Feedback("value", f"The question says {term!r}, which is stored in {table}.{column} as {listed}. "
                    "Add that filter.", table, column, "", values, term)


def _locate(term: str, cols: list[tuple[str, str]], profiles: list[dict]) -> Feedback | None:
    want = roots(term)
    best: tuple[float, str, str, tuple[str, ...]] | None = None
    for (table, column), prof in zip(cols, profiles, strict=True):
        hits = [v for v in prof["values"] if _match(want, v)] if prof["complete"] else []
        if not hits:
            continue
        # Prefer an exact name, then few matching values, then the broader column order in the catalog.
        exact = [v for v in hits if roots(v) == want]
        chosen = tuple(exact or hits)
        score = (2.0 if exact else 1.0) + 1 / (1 + len(chosen))
        if best is None or score > best[0]:
            best = (score, table, column, chosen)
    return _value_feedback(term, *best[1:]) if best else None
