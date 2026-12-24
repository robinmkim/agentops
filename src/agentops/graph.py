"""The LangGraph workflow.

    plan -> analyst (one per subtask, in parallel) -> combine

Each analyst is its own graph:

    retrieve -> write -> execute -> critique -> done
                  ^                    |
                  +---- feedback ------+     at most max_attempts drafts
"""
from __future__ import annotations

import asyncio
import operator
import time
from dataclasses import asdict, dataclass, replace
from typing import Annotated, Any, TypedDict

import sqlglot
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from sqlglot import exp

from .cache import ToolCache
from .catalog import BY_NAME
from .config import Settings
from .critic import check_literals, locate_terms
from .db import Database, QueryFailed
from .embeddings import STOP, words
from .providers import prompts
from .providers.base import (
    Feedback,
    Plan,
    Provider,
    ProviderError,
    Subtask,
    Usage,
    WriteRequest,
    estimate_tokens,
)
from .sqlguard import UnsafeSQL, validate
from .tools import Tools


@dataclass(frozen=True)
class Mode:
    """Feature switches, so the eval can measure each one on its own."""

    name: str
    planner: bool = True
    vector: bool = True
    critic: bool = True
    cache: bool = True
    parallel: bool = True
    fold_case: bool = False  # compare text without regard to case: a cheap fix to weigh against the critic
    top_k: int = 4


ENHANCED = Mode("enhanced")
BASELINE = Mode("baseline", planner=False, vector=False, critic=False, cache=False, parallel=False)
MODES = {m.name: m for m in (
    BASELINE,
    replace(BASELINE, name="baseline+foldcase", fold_case=True),
    replace(BASELINE, name="baseline+vector", vector=True),
    replace(BASELINE, name="baseline+planner", planner=True),
    replace(BASELINE, name="baseline+critic", critic=True),
    replace(ENHANCED, name="enhanced-cache", cache=False),
    replace(ENHANCED, name="enhanced-parallel", parallel=False),
    ENHANCED,
)}


def fold_case(sql: str) -> str:
    """Rewrite `col = 'Text'` as `LOWER(col) = 'text'`. Used by one eval control only."""
    if not sql:
        return sql
    tree = sqlglot.parse_one(sql, read="postgres")
    for node in list(tree.find_all(exp.EQ, exp.NEQ, exp.In)):
        literals = node.expressions if isinstance(node, exp.In) else [node.expression]
        if isinstance(node.this, exp.Column) and all(isinstance(x, exp.Literal) and x.is_string for x in literals):
            node.set("this", exp.Lower(this=node.this.copy()))
            for x in literals:
                x.replace(exp.Literal.string(x.this.lower()))
    return tree.sql(dialect="postgres")


VALUE_HIT = 0.55  # cosine similarity at which a word counts as naming a stored value


async def no_hits() -> list[dict]:
    return []


def merge_hits(cards: list[dict], values: list[dict], k: int) -> list[dict]:
    """Rank tables by schema similarity plus a bonus for each question word that names one of their values."""
    bonus: dict[str, float] = {}
    for h in values:
        if h["score"] >= VALUE_HIT:
            bonus[h["table"]] = bonus.get(h["table"], 0) + 0.25 * h["score"]
    merged = [{"table": c["table"], "score": round(c["score"] + bonus.get(c["table"], 0), 3)} for c in cards]
    return sorted(merged, key=lambda h: -h["score"])[:k]


class AnalystState(TypedDict, total=False):
    task: Subtask
    tables: list[str]
    sql: str
    result: dict | None
    error: dict | None
    feedback: list[Feedback]
    fresh: list[Feedback]
    attempts: int
    caveats: list[str]
    best: dict | None


class State(TypedDict, total=False):
    question: str
    plan: Plan
    task: Subtask
    index: int
    answers: Annotated[list[dict], operator.add]


class Run:
    """One question. Holds per-request counters, so nothing leaks between requests."""

    def __init__(self, settings: Settings, db: Database, provider: Provider, cache: ToolCache | None, mode: Mode):
        self.s, self.provider, self.mode = settings, provider, mode
        self.tools = Tools(db, cache if mode.cache else None)
        self.usage = Usage(estimated=provider.name == "offline")
        self.trace: list[dict[str, Any]] = []
        self.t0 = time.perf_counter()

    # --- bookkeeping -----------------------------------------------------------------

    def log(self, agent: str, start: float, detail: str, task: int | None = None) -> None:
        self.trace.append({"agent": agent, "task": task, "start_ms": round((start - self.t0) * 1000, 2),
                           "ms": round((time.perf_counter() - start) * 1000, 2), "detail": detail})

    async def ask(self, call, prompt: str):
        """Call the provider, retrying once when the failure may be temporary."""
        for last in (False, True):
            try:
                out, usage = await call()
                break
            except ProviderError as e:
                if last or not e.retryable:
                    raise
        if self.provider.name == "offline":
            usage = Usage(estimate_tokens(prompt), estimate_tokens(out.model_dump_json()), 1, True)
        self.usage += usage
        return out

    # --- planner ---------------------------------------------------------------------

    async def plan(self, state: State) -> dict:
        start, q = time.perf_counter(), state["question"]
        if not self.mode.planner:
            return {"plan": Plan(subtasks=[Subtask(question=q, search_text=q)], refusal="")}
        plan = await self.ask(lambda: self.provider.plan(q), prompts.PLAN + q)
        plan.subtasks = plan.subtasks[:4]
        self.log("planner", start, plan.refusal or " | ".join(s.question for s in plan.subtasks))
        return {"plan": plan}

    def fan_out(self, state: State):
        plan = state["plan"]
        if plan.refusal or not plan.subtasks:
            return "combine"
        if self.mode.parallel:
            return [Send("analyst", {"task": t, "index": i}) for i, t in enumerate(plan.subtasks)]
        return "analysts_in_turn"

    # --- analyst (SQL agent and critic) ------------------------------------------------

    def analyst_graph(self, index: int):
        async def retrieve(st: AnalystState) -> dict:
            start = time.perf_counter()
            text = st["task"].search_text
            if self.mode.vector:
                terms = list(dict.fromkeys(w for w in words(st["task"].question) if w not in STOP and len(w) > 3))[:16]
                cards, values = await asyncio.gather(self.tools.search_schema(text, len(BY_NAME)),
                                                     self.tools.search_values(terms, per_term=2) if terms else no_hits())
                hits = merge_hits(cards, values, self.mode.top_k)
            else:
                hits = await self.tools.keyword_schema(text, self.mode.top_k)
            self.log("retriever", start, ", ".join(f"{h['table']} {h['score']}" for h in hits), index)
            return {"tables": [h["table"] for h in hits], "feedback": [], "attempts": 0, "caveats": [], "best": None}

        async def write(st: AnalystState) -> dict:
            start = time.perf_counter()
            req = WriteRequest(st["task"].question, st["tables"], st["feedback"], st.get("sql", ""))
            draft = await self.ask(lambda: self.provider.write_sql(req), prompts.WRITE + prompts.write_input(req))
            self.log("sql", start, draft.sql or draft.note, index)
            if self.mode.fold_case:
                draft.sql = fold_case(draft.sql)
            return {"sql": draft.sql, "attempts": st["attempts"] + 1}

        async def execute(st: AnalystState) -> dict:
            start = time.perf_counter()
            if not st["sql"]:
                return {"result": None, "error": {"kind": "no_sql", "message": "No query could be written"}}
            try:
                query = validate(st["sql"], self.s.sql_max_rows)
                result = await self.tools.run_sql(query)
            except UnsafeSQL as e:
                self.log("guard", start, f"rejected ({e.code}): {e}", index)
                return {"result": None, "error": {"kind": "rejected", "message": str(e)}}
            except QueryFailed as e:
                self.log("database", start, f"{e.kind}: {e}", index)
                return {"result": None, "error": {"kind": e.kind, "message": str(e)}}
            self.log("database", start, f"{len(result['rows'])} rows", index)
            return {"result": result, "error": None, "best": {"sql": st["sql"], "result": result}}

        async def critique(st: AnalystState) -> dict:
            start, err = time.perf_counter(), st["error"]
            if err and err["kind"] == "unavailable":
                return {"fresh": []}
            if err:
                fresh = [Feedback("invalid" if err["kind"] == "rejected" else "error", err["message"])]
                self.log("critic", start, fresh[0].message, index)
                return {"fresh": fresh}
            result, caveats = st["result"], []
            # The literal check and the model review don't depend on each other.
            literal, review = await asyncio.gather(
                check_literals(self.tools, st["sql"]),
                self.ask(lambda: self.provider.review(st["task"].question, st["sql"], result),
                         prompts.REVIEW + prompts.review_input(st["task"].question, st["sql"], result)))
            fresh = list(literal)
            if not review.ok:
                located = await locate_terms(self.tools, st["tables"], review.lookup_terms)
                fresh += located
                missing = set(review.lookup_terms) - {f.term for f in located}
                caveats = [f"No stored value matches {t!r}" for t in sorted(missing)]
                fresh += [Feedback("review", i) for i in review.issues]
            empty = not result["rows"] or all(v is None for row in result["rows"] for v in row)
            if empty and not fresh:
                caveats.append("The query matched no rows")
            seen = {f.message for f in st["feedback"]}
            fresh = [f for f in fresh if f.message not in seen]  # repeating the same advice won't help
            self.log("critic", start, "; ".join(f.message for f in fresh) or "accepted", index)
            return {"fresh": fresh, "caveats": caveats}

        def after_execute(st: AnalystState) -> str:
            return "critique" if self.mode.critic else END

        def after_critique(st: AnalystState) -> str:
            return "revise" if st["fresh"] and st["attempts"] < self.s.max_attempts else END

        g = StateGraph(AnalystState)
        for name, fn in (("retrieve", retrieve), ("write", write), ("execute", execute), ("critique", critique)):
            g.add_node(name, fn)
        g.add_node("revise", lambda st: {"feedback": st["feedback"] + st["fresh"]})
        g.add_edge(START, "retrieve")
        g.add_edge("retrieve", "write")
        g.add_edge("write", "execute")
        g.add_conditional_edges("execute", after_execute, ["critique", END])
        g.add_conditional_edges("critique", after_critique, ["revise", END])
        g.add_edge("revise", "write")
        return g.compile()

    async def analyst(self, state: State) -> dict:
        i, task = state["index"], state["task"]
        out = await self.analyst_graph(i).ainvoke({"task": task})
        # If the last draft failed but an earlier one ran, keep the earlier one and say so.
        best, caveats = out.get("best"), list(out.get("caveats", []))
        if out["error"] and best:
            caveats.append(f"The last revision failed ({out['error']['message']}); showing an earlier query")
        return {"answers": [{
            "index": i, "question": task.question, "sql": best["sql"] if best else out.get("sql", ""),
            "result": best["result"] if best else None, "error": None if best else out["error"],
            "attempts": out["attempts"], "tables": out["tables"], "caveats": caveats}]}

    async def analysts_in_turn(self, state: State) -> dict:
        done: list[dict] = []
        for i, task in enumerate(state["plan"].subtasks):
            done += (await self.analyst({"task": task, "index": i}))["answers"]
        return {"answers": done}

    # --- whole question ----------------------------------------------------------------

    def graph(self):
        g = StateGraph(State)
        g.add_node("plan", self.plan)
        g.add_node("analyst", self.analyst)
        g.add_node("analysts_in_turn", self.analysts_in_turn)
        g.add_node("combine", lambda st: {})
        g.add_edge(START, "plan")
        g.add_conditional_edges("plan", self.fan_out, ["analyst", "analysts_in_turn", "combine"])
        g.add_edge("analyst", "combine")
        g.add_edge("analysts_in_turn", "combine")
        g.add_edge("combine", END)
        return g.compile()

    async def answer(self, question: str) -> dict[str, Any]:
        status, message, answers = "failed", "", []
        try:
            async with asyncio.timeout(self.s.request_timeout_s):
                out = await self.graph().ainvoke({"question": question})
            answers = sorted(out.get("answers", []), key=lambda a: a["index"])
            if out["plan"].refusal:
                status, message = "refused", out["plan"].refusal
            elif answers and all(a["error"] is None for a in answers):
                status, message = "answered", "\n".join(describe(a) for a in answers)
            elif answers and all((a["error"] or {}).get("kind") == "no_sql" for a in answers):
                status, message = "refused", "These tables don't appear to answer that question."
            else:
                message = next(a["error"]["message"] for a in answers if a["error"])
        except TimeoutError:
            message = f"The question took longer than {self.s.request_timeout_s:g} s"
        except ProviderError as e:
            message = str(e)
        except QueryFailed as e:
            message = str(e)
        calls = self.tools.calls
        return {
            "status": status, "message": message, "mode": self.mode.name, "provider": self.provider.name,
            "answers": answers, "trace": sorted(self.trace, key=lambda t: t["start_ms"]),
            "metrics": {
                "latency_ms": round((time.perf_counter() - self.t0) * 1000, 2), "tokens": asdict(self.usage),
                "tool_calls": len(calls), "cache_hits": sum(c.cached for c in calls),
                "attempts": sum(a["attempts"] for a in answers)},
        }


def _show(v: Any) -> str:
    if isinstance(v, bool) or v is None:
        return "none" if v is None else str(v)
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    return str(v)


def describe(a: dict) -> str:
    """Plain wording from the rows themselves, so no model can misquote a number."""
    rows = a["result"]["rows"]
    if not rows:
        return "No matching rows."
    if len(rows) == 1:
        return ", ".join(_show(v) for v in rows[0])
    head = "; ".join(": ".join(_show(v) for v in r[:2]) for r in rows[:3])
    more = "+" if a["result"]["truncated"] else ""
    return f"{len(rows)}{more} rows. First: {head}"
