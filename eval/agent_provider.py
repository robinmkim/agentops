"""Let Claude Code subagents play the model, so a real model can be evaluated without API calls.

The workflow can't call a subagent directly, so prompts and answers travel through files:

    python eval/agent_provider.py collect --batches DIR      # run until a prompt has no answer yet, write prompts
    ... subagents read DIR/batch_N.json and write DIR/answers_N.jsonl ...
    python eval/agent_provider.py merge --batches DIR        # check the answers and add them to the recording

Repeat until collect reports nothing pending, then score once:

    python eval/run_eval.py --split test --modes baseline,enhanced --passes 1 --agent-answers FILE

The recording is keyed by the exact prompt, so scoring can be repeated without any model.
collect never prints or computes scores.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, ValidationError

from agentops.providers import prompts
from agentops.providers.base import Draft, Plan, ProviderError, Review, Usage, WriteRequest, estimate_tokens

HERE = Path(__file__).parent
KINDS: dict[str, tuple[str, type[BaseModel]]] = {
    "plan": (prompts.PLAN, Plan), "write": (prompts.WRITE, Draft), "review": (prompts.REVIEW, Review)}


def recording(split: str) -> Path:
    return HERE / f"results/agent_answers_{split}.jsonl"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


class RecordedAgents:
    """Answers from the recording. A prompt without an answer is noted in `pending`, and that question fails."""

    name = "claude-code-subagents"

    def __init__(self, path: Path, wait_s: float = 0):
        self._wait_s = wait_s
        self._answers = {a["id"]: a["output"] for a in read_jsonl(path)}
        self.pending: dict[str, dict] = {}

    async def _ask(self, kind: str, text: str):
        system, out = KINDS[kind]
        key = sha256(f"{kind}\n{system}\n{text}".encode()).hexdigest()[:16]
        if key not in self._answers:
            self.pending[key] = {"id": key, "kind": kind, "input": text}
            await asyncio.sleep(self._wait_s)  # let parallel subtasks reach their own prompts before this one fails
            raise ProviderError("No recorded answer for this prompt")
        answer = out.model_validate(self._answers[key])
        # Subagents don't report tokens per prompt, so these are estimates.
        return answer, Usage(estimate_tokens(system + text), estimate_tokens(answer.model_dump_json()), 1, True)

    async def plan(self, question: str):
        return await self._ask("plan", f"<question>{question}</question>")

    async def write_sql(self, req: WriteRequest):
        return await self._ask("write", prompts.write_input(req))

    async def review(self, question: str, sql: str, result: dict):
        return await self._ask("review", prompts.review_input(question, sql, result))

    async def close(self) -> None:
        pass


async def find_pending(split: str, modes: list[str]) -> list[dict]:
    from agentops.config import get_settings
    from agentops.graph import MODES
    from agentops.service import Service
    questions = [q["question"] for q in read_jsonl(HERE / f"questions_{split}.jsonl")]  # labels are not passed on
    provider = RecordedAgents(recording(split), wait_s=0.5)
    async with Service(get_settings(), provider) as svc:
        for mode in modes:
            await asyncio.gather(*(svc.ask(q, MODES[mode]) for q in questions))
    return sorted(provider.pending.values(), key=lambda p: (p["kind"], p["id"]))


def collect(split: str, modes: list[str], batches: Path, count: int) -> None:
    pending = asyncio.run(find_pending(split, modes))
    batches.mkdir(parents=True, exist_ok=True)
    if any(batches.iterdir()):
        raise SystemExit(f"{batches} is not empty")
    count = min(count, len(pending))
    for n in range(count):
        items = pending[n::count]
        kinds = sorted({p["kind"] for p in items})
        roles = {k: {"instructions": KINDS[k][0], "output_schema": KINDS[k][1].model_json_schema()} for k in kinds}
        (batches / f"batch_{n}.json").write_text(json.dumps({"roles": roles, "items": items}, indent=1))
    by_kind = {k: sum(p["kind"] == k for p in pending) for k in KINDS}
    print(f"{len(pending)} prompts pending {by_kind}, in {count} batches")


def merge(split: str, batches: Path) -> None:
    good, bad, missing = [], [], []
    for path in sorted(batches.glob("batch_*.json")):
        answers = {a.get("id"): a.get("output") for a in read_jsonl(path.with_name(
            path.name.replace("batch_", "answers_") + "l"))}
        for item in json.loads(path.read_text())["items"]:
            if item["id"] not in answers:
                missing.append(item["id"])
                continue
            try:
                out = KINDS[item["kind"]][1].model_validate(answers[item["id"]])
                good.append({"id": item["id"], "kind": item["kind"], "output": out.model_dump()})
            except ValidationError:
                bad.append(item["id"])
    with recording(split).open("a") as f:
        f.writelines(json.dumps(g) + "\n" for g in good)
    print(f"{len(good)} answers recorded, {len(bad)} did not match the schema, {len(missing)} missing")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["collect", "merge"])
    ap.add_argument("--split", choices=["dev", "test"], default="test")
    ap.add_argument("--modes", default="baseline,enhanced")
    ap.add_argument("--batches", type=Path, required=True)
    ap.add_argument("--count", type=int, default=4, help="how many batches to split the prompts into")
    args = ap.parse_args()
    if args.step == "collect":
        collect(args.split, args.modes.split(","), args.batches, args.count)
    else:
        merge(args.split, args.batches)
