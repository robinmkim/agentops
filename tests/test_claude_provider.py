"""The Claude provider against a fake HTTP transport. No network, no key, no cost."""
import json

import pytest

anthropic = pytest.importorskip("anthropic")
import httpx2  # noqa: E402

from agentops.providers.base import Feedback, ProviderError, WriteRequest  # noqa: E402
from agentops.providers.claude import ClaudeProvider  # noqa: E402


def provider(handler) -> ClaudeProvider:
    http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
    client = anthropic.AsyncAnthropic(api_key="test-only", http_client=http, max_retries=0)
    return ClaudeProvider("claude-opus-5-6", "low", client)


def reply(text: str, stop: str = "end_turn"):
    return httpx2.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_reason": stop,
        "stop_sequence": None, "content": [{"type": "text", "text": text}] if text else [],
        "usage": {"input_tokens": 120, "output_tokens": 30}})


REQ = WriteRequest("How many trees?", ["street_trees"], [Feedback("literal", "Use 'Alive'.")], "SELECT 1")


async def test_sends_schema_and_feedback_and_reads_usage():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return reply('{"sql": "SELECT count(*) FROM street_trees", "note": "n"}')
    draft, usage = await provider(handler).write_sql(REQ)
    assert draft.sql == "SELECT count(*) FROM street_trees"
    assert (usage.input_tokens, usage.output_tokens, usage.estimated) == (120, 30, False)
    text = json.dumps(seen["messages"])
    assert "TABLE street_trees" in text
    assert "Use 'Alive'." in text
    assert seen["model"] == "claude-opus-5-6"


@pytest.mark.parametrize(("response", "message", "retryable"), [
    (reply("", "refusal"), "declined", False),
    (reply("not json"), "schema", True),
    (reply('{"sql": "SELECT 1", "note": ""}', "max_tokens"), "no usable output", True),
    (httpx2.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "secret detail"}}),
     "credentials", False),
    (httpx2.Response(429, json={"type": "error", "error": {"type": "rate_limit_error", "message": "x"}}),
     "rate limiting", False),
    (httpx2.Response(500, json={"type": "error", "error": {"type": "api_error", "message": "x"}}), "HTTP 500", False),
])
async def test_failures_become_provider_errors(response, message, retryable):
    with pytest.raises(ProviderError, match=message) as e:
        await provider(lambda _: response).write_sql(REQ)
    assert e.value.retryable is retryable
    assert "secret detail" not in str(e.value)


async def test_network_failure():
    def handler(_):
        raise httpx2.ConnectError("no route")
    with pytest.raises(ProviderError, match="could not be reached"):
        await provider(handler).plan("q")
