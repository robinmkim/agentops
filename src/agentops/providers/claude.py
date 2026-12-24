"""Optional provider using the Claude API through the official SDK.

Used only when LLM_PROVIDER=anthropic. It sends the question, schema cards, critic
feedback and up to five result rows to the API, and is billed. The SDK finds credentials
itself; this app never reads or logs them.
"""
from __future__ import annotations

from typing import TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from . import prompts
from .base import Draft, Plan, ProviderError, Review, Usage, WriteRequest

T = TypeVar("T", bound=BaseModel)


class ClaudeProvider:
    def __init__(self, model: str, effort: str, client: anthropic.AsyncAnthropic | None = None):
        self.name = f"anthropic:{model}"
        self._model, self._effort = model, effort
        self._client = client or anthropic.AsyncAnthropic(timeout=45, max_retries=2)

    async def _ask(self, system: str, text: str, out: type[T]) -> tuple[T, Usage]:
        try:
            r = await self._client.beta.messages.parse(
                model=self._model, max_tokens=16_000, system=system,
                messages=[{"role": "user", "content": text}],
                output_config={"effort": self._effort}, output_format=out,
                # If a safety classifier declines, the API retries on a fallback model in the same call.
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except (ValidationError, ValueError):
            raise ProviderError("The model returned output that did not match the schema", retryable=True) from None
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.CredentialsError):
            raise ProviderError("The model provider rejected the credentials") from None
        except anthropic.RateLimitError:
            raise ProviderError("The model provider is rate limiting requests") from None
        except anthropic.APITimeoutError:
            raise ProviderError("The model provider timed out") from None
        except anthropic.APIStatusError as e:
            raise ProviderError(f"The model provider returned HTTP {e.status_code}") from None
        except anthropic.APIConnectionError:
            raise ProviderError("The model provider could not be reached") from None
        except anthropic.AnthropicError:
            raise ProviderError("The model provider is not configured") from None
        usage = Usage(r.usage.input_tokens, r.usage.output_tokens, 1)
        if r.stop_reason == "refusal":
            raise ProviderError("The model declined this question")
        if r.stop_reason != "end_turn" or r.parsed_output is None:
            raise ProviderError(f"The model gave no usable output ({r.stop_reason})", retryable=True)
        return r.parsed_output, usage

    async def plan(self, question: str) -> tuple[Plan, Usage]:
        return await self._ask(prompts.PLAN, f"<question>{question}</question>", Plan)

    async def write_sql(self, req: WriteRequest) -> tuple[Draft, Usage]:
        return await self._ask(prompts.WRITE, prompts.write_input(req), Draft)

    async def review(self, question: str, sql: str, result: dict) -> tuple[Review, Usage]:
        return await self._ask(prompts.REVIEW, prompts.review_input(question, sql, result), Review)

    async def close(self) -> None:
        await self._client.close()
