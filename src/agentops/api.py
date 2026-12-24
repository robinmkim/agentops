from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .catalog import TABLES
from .config import Settings, get_settings
from .db import QueryFailed
from .graph import MODES
from .providers.base import Provider
from .service import Service
from .sqlguard import MAX_SQL_CHARS, UnsafeSQL, validate

log = logging.getLogger("agentops")
STATIC = Path(__file__).parent / "static"


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=500)
    mode: Literal["enhanced", "baseline"] = "enhanced"


class SqlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=MAX_SQL_CHARS)


def create_app(settings: Settings | None = None, provider: Provider | None = None) -> FastAPI:
    settings = settings or get_settings()
    recent: deque[dict] = deque(maxlen=500)  # latency and token history, in memory only

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with Service(settings, provider) as svc:
            app.state.service = svc
            yield

    app = FastAPI(title="AgentOps", version="0.1.0", lifespan=lifespan,
                  description="Educational multi-agent data analyst over synthetic NYC-style tables.")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        request.state.id = uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path == "/":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return response

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        log.exception("request %s failed", getattr(request.state, "id", "?"))
        return JSONResponse({"detail": "Something went wrong on the server"}, status_code=500)

    async def authorize(x_api_key: str | None = Header(default=None)) -> None:
        wanted = settings.api_key.get_secret_value()
        if wanted and not secrets.compare_digest((x_api_key or "").encode(), wanted.encode()):
            raise HTTPException(401, "A valid X-API-Key header is required")

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(authorize)])

    @v1.post("/ask", summary="Answer a question")
    async def ask(body: Ask, request: Request) -> dict:
        svc: Service = request.app.state.service
        out = await svc.ask(body.question, MODES[body.mode])
        recent.append({"status": out["status"], "mode": body.mode, **out["metrics"]})
        return {"request_id": request.state.id, **out}

    @v1.get("/schema", summary="Tables and data dictionary")
    async def schema() -> list[dict]:
        return [{"name": t.name, "title": t.title, "description": t.description,
                 "columns": [{"name": c.name, "type": c.type, "description": c.description} for c in t.columns]}
                for t in TABLES]

    @v1.post("/sql/validate", summary="Check SQL against the safety rules without running it")
    async def check(body: SqlIn) -> dict:
        try:
            q = validate(body.sql, settings.sql_max_rows)
        except UnsafeSQL as e:
            return {"allowed": False, "code": e.code, "message": str(e)}
        return {"allowed": True, "sql": q.sql, "tables": q.tables}

    @v1.get("/metrics", summary="Totals for the last 500 questions in this process")
    async def metrics(request: Request) -> dict:
        lat = sorted(r["latency_ms"] for r in recent)

        def pct(p: float) -> float | None:
            return lat[min(len(lat) - 1, int(p * len(lat)))] if lat else None
        return {"questions": len(recent), "latency_ms": {"p50": pct(0.5), "p95": pct(0.95)},
                "by_status": {s: sum(r["status"] == s for r in recent) for s in ("answered", "refused", "failed")},
                "input_tokens": sum(r["tokens"]["input_tokens"] for r in recent),
                "output_tokens": sum(r["tokens"]["output_tokens"] for r in recent),
                "tokens_estimated": any(r["tokens"]["estimated"] for r in recent),
                "tool_calls": sum(r["tool_calls"] for r in recent), "cache_hits": sum(r["cache_hits"] for r in recent),
                "cache_entries": len(request.app.state.service.cache)}

    app.include_router(v1)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict:
        return {"ok": True}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request) -> JSONResponse:
        try:
            await asyncio.wait_for(request.app.state.service.db.fetch("SELECT 1"), 3)
        except (QueryFailed, TimeoutError):
            return JSONResponse({"ok": False, "database": "unavailable"}, status_code=503)
        return JSONResponse({"ok": True, "provider": request.app.state.service.provider.name})

    for name, kind in (("app.js", "text/javascript"), ("app.css", "text/css")):
        app.add_api_route(f"/{name}", lambda name=name, kind=kind: FileResponse(STATIC / name, media_type=kind),
                          include_in_schema=False)

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    return app
