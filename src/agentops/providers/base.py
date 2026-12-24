"""What an agent needs from a language model, and the messages passed between agents."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field


class ProviderError(Exception):
    """The provider failed or declined. The message is safe to show."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    # True when counts come from estimate_tokens(), not from a real model.
    estimated: bool = False

    def __add__(self, o: Usage) -> Usage:
        return Usage(self.input_tokens + o.input_tokens, self.output_tokens + o.output_tokens,
                     self.calls + o.calls, self.estimated or o.estimated)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Subtask(_Out):
    question: str = Field(description="A self-contained question answered by one SQL query")
    search_text: str = Field(description="The question plus synonyms, used to find relevant tables")


class Plan(_Out):
    subtasks: list[Subtask]
    refusal: str = Field(description="Why the question can't be answered from the data; empty when it can")


class Draft(_Out):
    sql: str = Field(description="One PostgreSQL SELECT, or empty when the tables can't answer the question")
    note: str = Field(description="One sentence on how the question was read")


class Review(_Out):
    ok: bool
    issues: list[str] = Field(description="Concrete problems with the SQL, empty when ok")
    lookup_terms: list[str] = Field(description="Words from the question that should be a filter but are not in the SQL")


@dataclass(frozen=True)
class Feedback:
    """One finding from the critic. `message` is for a model; the other fields are for code."""

    kind: str  # invalid | error | literal | value | empty | review
    message: str
    table: str = ""
    column: str = ""
    wrong: str = ""
    values: tuple[str, ...] = ()
    term: str = ""


@dataclass
class WriteRequest:
    question: str
    tables: list[str]
    feedback: list[Feedback] = field(default_factory=list)
    previous_sql: str = ""


class Provider(Protocol):
    name: str

    async def plan(self, question: str) -> tuple[Plan, Usage]: ...
    async def write_sql(self, req: WriteRequest) -> tuple[Draft, Usage]: ...
    async def review(self, question: str, sql: str, result: dict) -> tuple[Review, Usage]: ...
    async def close(self) -> None: ...


def estimate_tokens(text: str) -> int:
    """Rough size only (about 4 characters per token). Not a tokenizer, not for billing."""
    return max(1, round(len(text) / 4))
