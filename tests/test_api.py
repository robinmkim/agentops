import httpx
import pytest

from agentops.api import create_app
from agentops.service import Service


@pytest.fixture
async def client(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app, raise_app_exceptions=False), base_url="http://test") as c:
        c.app = app
        yield c


async def test_ask(client):
    r = await client.post("/v1/ask", json={"question": "How many street trees are there?"})
    body = r.json()
    assert (r.status_code, body["status"], body["message"]) == (200, "answered", "5,000")
    assert r.headers["x-request-id"] == body["request_id"]
    assert {t["agent"] for t in body["trace"]} >= {"planner", "retriever", "sql", "database", "critic"}


@pytest.mark.parametrize("body", [{}, {"question": ""}, {"question": "x" * 501}, {"question": "abc", "mode": "fast"},
                                  {"question": "abc", "extra": 1}])
async def test_bad_input_is_422(client, body):
    assert (await client.post("/v1/ask", json=body)).status_code == 422


async def test_sql_check_endpoint_does_not_run_anything(client):
    bad = (await client.post("/v1/sql/validate", json={"sql": "DROP TABLE street_trees"})).json()
    ok = (await client.post("/v1/sql/validate", json={"sql": "SELECT count(*) FROM street_trees"})).json()
    assert (bad["allowed"], bad["code"], ok["allowed"]) == (False, "not_select", True)


async def test_schema_and_metrics(client):
    assert len((await client.get("/v1/schema")).json()) == 12
    await client.post("/v1/ask", json={"question": "How many high schools are there?"})
    m = (await client.get("/v1/metrics")).json()
    assert m["questions"] == 1
    assert m["latency_ms"]["p50"] > 0
    assert m["tokens_estimated"] is True


async def test_ready_only_while_the_database_answers(client):
    assert (await client.get("/readyz")).status_code == 200
    await client.app.state.service.db.close()
    assert (await client.get("/readyz")).status_code == 503


async def test_page_has_a_strict_policy(client):
    r = await client.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert "<script>" not in r.text


async def test_api_key_when_configured(settings):
    app = create_app(settings.model_copy(update={"api_key": type(settings.api_key)("local-test-key")}))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test") as c:
        assert (await c.get("/v1/schema")).status_code == 401
        assert (await c.get("/v1/schema", headers={"X-API-Key": "wrong"})).status_code == 401
        assert (await c.get("/v1/schema", headers={"X-API-Key": "local-test-key"})).status_code == 200


async def test_unexpected_errors_do_not_leak(client, monkeypatch):
    async def boom(*_):
        raise RuntimeError("password=hunter2")
    monkeypatch.setattr(Service, "ask", boom)
    r = await client.post("/v1/ask", json={"question": "How many trees?"})
    assert r.status_code == 500
    assert "hunter2" not in r.text
