from __future__ import annotations

from functools import lru_cache
from typing import Literal

from psycopg.conninfo import make_conninfo
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    db_host: str = "127.0.0.1"
    db_port: int = 5433
    db_name: str = "agentops"
    db_owner_password: SecretStr = SecretStr("")
    db_reader_password: SecretStr = SecretStr("")

    llm_provider: Literal["offline", "anthropic"] = "offline"
    llm_model: str = "claude-opus-5-6"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    api_key: SecretStr = SecretStr("")

    sql_timeout_ms: int = Field(3000, ge=50, le=60_000)
    sql_max_rows: int = Field(200, ge=1, le=5_000)
    request_timeout_s: float = Field(60, gt=0)
    max_attempts: int = Field(3, ge=1, le=5)
    max_concurrent_requests: int = Field(8, ge=1)
    cache_ttl_s: float = Field(300, gt=0)
    cache_max_entries: int = Field(512, ge=1)

    def dsn(self, role: Literal["owner", "reader"]) -> str:
        user, secret = {
            "owner": ("agentops_owner", self.db_owner_password),
            "reader": ("agentops_reader", self.db_reader_password),
        }[role]
        return make_conninfo(host=self.db_host, port=self.db_port, dbname=self.db_name, user=user,
                             password=secret.get_secret_value(), connect_timeout=5)


@lru_cache
def get_settings() -> Settings:
    return Settings()
