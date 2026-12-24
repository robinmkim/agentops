import json
import sys
from pathlib import Path

import pytest

from agentops.providers.base import ProviderError

sys.path.insert(0, str(Path(__file__).parent.parent / "eval"))
import agent_provider as ap  # noqa: E402


async def test_prompt_is_answered_only_after_it_is_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "recording", lambda split: tmp_path / "answers.jsonl")
    first = ap.RecordedAgents(ap.recording("dev"))
    with pytest.raises(ProviderError):
        await first.plan("How many trees?")
    (item,) = first.pending.values()
    assert "gold" not in json.dumps(item)

    batch = {"items": [item, {**item, "id": "bad"}, {**item, "id": "gone"}]}
    (tmp_path / "batch_0.json").write_text(json.dumps(batch))
    plan = {"subtasks": [{"question": "How many trees?", "search_text": "trees"}], "refusal": ""}
    lines = [{"id": item["id"], "output": plan}, {"id": "bad", "output": {"subtasks": "none"}}]
    (tmp_path / "answers_0.jsonl").write_text("\n".join(map(json.dumps, lines)))
    ap.merge("dev", tmp_path)

    again = ap.RecordedAgents(ap.recording("dev"))
    out, usage = await again.plan("How many trees?")
    assert out.subtasks[0].search_text == "trees" and usage.estimated and not again.pending
    assert len(ap.read_jsonl(ap.recording("dev"))) == 1
