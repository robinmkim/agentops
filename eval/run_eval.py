"""Compare workflow modes on the labelled questions.

    python eval/run_eval.py --split dev --show-failures
    python eval/run_eval.py --split test --modes all --out eval/results/test.json

Every test run is appended to eval/results/test_runs.jsonl, so it is visible how often
the held-out set has been used.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import platform
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import psycopg

from agent_provider import RecordedAgents
from agentops.config import get_settings
from agentops.graph import MODES
from agentops.providers import make_provider
from agentops.service import Service
from scoring import mcnemar_exact, percentile, score, wilson

HERE = Path(__file__).parent
ROOT = HERE.parent


class Delayed:
    """Adds a fixed pause to each provider call, to show how the graph behaves when a model is slow."""

    def __init__(self, inner, ms: float):
        self._inner, self._s, self.name = inner, ms / 1000, inner.name

    def __getattr__(self, name):
        fn = getattr(self._inner, name)
        if name not in ("plan", "write_sql", "review"):
            return fn

        async def slow(*a):
            await asyncio.sleep(self._s)
            return await fn(*a)
        return slow


def load(split: str) -> list[dict]:
    names = ["dev", "test"] if split == "all" else [split]
    return [json.loads(line) for n in names for line in (HERE / f"questions_{n}.jsonl").read_text().splitlines() if line]


def gold(items: list[dict], dsn: str) -> list[list[list]]:
    with psycopg.connect(dsn) as conn:
        return [[[list(map(_plain, r)) for r in conn.execute(q).fetchall()] for q in it["gold_sql"]] for it in items]


def _plain(v):
    from agentops.db import _plain as plain
    return plain(v)


def code_hash() -> str:
    h = sha256()
    for p in sorted((ROOT / "src").rglob("*.py")):
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def machine() -> dict:
    cpu = platform.processor()
    if sys.platform == "darwin":
        cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    return {"cpu": cpu, "os": platform.platform(), "python": platform.python_version()}


async def run_mode(svc: Service, name: str, items: list[dict], golds: list, passes: int) -> dict:
    svc.cache.clear()
    runs = []
    for _ in range(passes):
        runs.append([await svc.ask(it["question"], MODES[name]) for it in items])
    first = runs[0]
    right = [score(it, g, o) for it, g, o in zip(items, golds, first, strict=True)]
    by_cat: dict[str, list[bool]] = defaultdict(list)
    for it, ok in zip(items, right, strict=True):
        by_cat[it["category"]].append(ok)
    n = len(items)
    m = [o["metrics"] for o in first]
    lo, hi = wilson(sum(right), n)
    return {
        "mode": name, "n": n, "correct": sum(right), "accuracy": sum(right) / n, "ci95": [lo, hi],
        "by_category": {c: [sum(v), len(v)] for c, v in sorted(by_cat.items())},
        "status": {s: sum(o["status"] == s for o in first) for s in ("answered", "refused", "failed")},
        # Wrong answers shown with no caveat are the ones a user would not notice.
        "wrong_without_caveat": sum(not ok and o["status"] == "answered" and not any(a["caveats"] for a in o["answers"])
                                    for ok, o in zip(right, first, strict=True)),
        "latency_ms_by_pass": [{"p50": percentile(x, 50), "p95": percentile(x, 95), "mean": sum(x) / n}
                               for x in ([o["metrics"]["latency_ms"] for o in r] for r in runs)],
        "tokens_per_question": sum(x["tokens"]["input_tokens"] + x["tokens"]["output_tokens"] for x in m) / n,
        "tokens_estimated": any(x["tokens"]["estimated"] for x in m),
        "provider_calls_per_question": sum(x["tokens"]["calls"] for x in m) / n,
        "attempts_per_question": sum(x["attempts"] for x in m) / n,
        "cache_hit_rate_by_pass": [sum(o["metrics"]["cache_hits"] for o in r) /
                                   max(1, sum(o["metrics"]["tool_calls"] for o in r)) for r in runs],
        "right": right, "_outcomes": first,
    }


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    ap.add_argument("--modes", default="baseline,enhanced", help="comma-separated, or 'all'")
    ap.add_argument("--category", help="only this category")
    ap.add_argument("--passes", type=int, default=2, help="pass 1 starts with an empty cache, later ones reuse it")
    ap.add_argument("--simulate-llm-ms", type=float, default=0, help="add this pause to every provider call")
    ap.add_argument("--show-failures", action="store_true", help="dev split only")
    ap.add_argument("--agent-answers", type=Path, help="use answers recorded by agent_provider.py as the model")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.show_failures and args.split != "dev":
        ap.error("--show-failures works only on dev, so that nobody tunes on held-out questions")
    names = list(MODES) if args.modes == "all" else args.modes.split(",")
    if unknown := set(names) - set(MODES):
        ap.error(f"unknown modes {sorted(unknown)}; choose from {list(MODES)}")

    settings = get_settings()
    items = [i for i in load(args.split) if not args.category or i["category"] == args.category]
    golds = gold(items, settings.dsn("reader") + " options='-c search_path=nyc'")
    provider = RecordedAgents(args.agent_answers) if args.agent_answers else make_provider(settings)
    if args.simulate_llm_ms:
        provider = Delayed(provider, args.simulate_llm_ms)
    async with Service(settings, provider) as svc:
        if not args.agent_answers:
            await svc.ask("How many trees are there?", MODES["enhanced"])  # warm the pool and imports
        results = [await run_mode(svc, n, items, golds, args.passes) for n in names]
    if args.agent_answers and provider.pending:
        raise SystemExit(f"{len(provider.pending)} prompts have no recorded answer; nothing was scored or logged")

    simulated = f", with a SIMULATED {args.simulate_llm_ms:g} ms per provider call" if args.simulate_llm_ms else ""
    print(f"\n{args.split} split, {len(items)} questions, provider {provider.name}{simulated}\n")
    print(f"{'mode':20}{'accuracy':>16}{'95% CI':>15}{'p50 ms':>8}{'p95 ms':>8}"
          f"{'p50 warm':>10}{'tokens*':>9}{'drafts':>8}{'silent wrong':>14}")
    for r in results:
        cold, warm = r["latency_ms_by_pass"][0], r["latency_ms_by_pass"][-1]
        ci = f"{100 * r['ci95'][0]:.0f}-{100 * r['ci95'][1]:.0f}%"
        print(f"{r['mode']:20}{r['correct']:>5}/{r['n']} = {100 * r['accuracy']:4.1f}%{ci:>14}{cold['p50']:>8.1f}"
              f"{cold['p95']:>8.1f}{warm['p50']:>10.1f}{r['tokens_per_question']:>9.0f}{r['attempts_per_question']:>8.2f}"
              f"{r['wrong_without_caveat']:>14}")
    print("* tokens per question" + (", estimated at 4 characters per token" if results[0]["tokens_estimated"] else ""))
    comparison = None
    if len(results) > 1:
        a, b = results[0], results[-1]
        only_a = sum(x and not y for x, y in zip(a["right"], b["right"], strict=True))
        only_b = sum(y and not x for x, y in zip(a["right"], b["right"], strict=True))
        comparison = {"a": a["mode"], "b": b["mode"], "only_a": only_a, "only_b": only_b,
                      "mcnemar_p": mcnemar_exact(only_a, only_b)}
        print(f"\n{b['mode']} vs {a['mode']}: {only_b} questions fixed, {only_a} broken, "
              f"exact McNemar p = {comparison['mcnemar_p']:.2g}")
    print("\nCorrect by category")
    cats = sorted({c for r in results for c in r["by_category"]})
    print(" " * 20 + "".join(f"{c:>11}" for c in cats))
    for r in results:
        print(f"{r['mode']:20}" + "".join(f"{'{}/{}'.format(*r['by_category'][c]):>11}" for c in cats))

    if args.show_failures:
        r = results[-1]
        print(f"\nFailures in {r['mode']}")
        for it, g, o, ok in zip(items, golds, r["_outcomes"], r["right"], strict=True):
            if not ok:
                print(f"\n{it['id']} [{it['category']}] {it['question']}\n  {o['status']}: {o['message'][:160]!r}")
                for a in o["answers"]:
                    print(f"  got  {a['sql']}  {a['caveats'] or ''}")
                for s, rows in zip(it["gold_sql"], g, strict=True):
                    print(f"  gold {s}\n       {rows[:2]}")
    record = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "split": args.split, "category": args.category,
              "provider": provider.name, "simulated_llm_ms": args.simulate_llm_ms, "code": code_hash(),
              "machine": machine(), "comparison": comparison,
              "results": [{k: v for k, v in r.items() if k not in ("_outcomes", "right")}
                          | {"correct_ids": [i["id"] for i, ok in zip(items, r["right"], strict=True) if ok]}
                          for r in results]}
    if args.out:
        args.out.write_text(json.dumps(record, indent=1) + "\n")
        print(f"\nWrote {args.out}")
    if args.split != "dev":
        with (HERE / "results/test_runs.jsonl").open("a") as f:
            short = {r["mode"]: r["correct"] for r in results}
            f.write(json.dumps({k: record[k] for k in ("at", "split", "category", "provider", "simulated_llm_ms", "code")}
                               | {"correct": short}) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
