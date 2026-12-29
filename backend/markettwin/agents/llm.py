"""The only file that talks to a model provider."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..contracts import Step

T = TypeVar("T", bound=BaseModel)
MAX_ATTEMPTS = 3


class LLMError(RuntimeError):
    pass


@dataclass
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLM(Protocol):
    model: str

    def complete(self, role: str, messages: list[dict[str, str]]) -> Reply: ...


class OpenAICompatible:
    """Works with OpenDev and any other OpenAI-compatible endpoint."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        key = settings.llm_api_key.get_secret_value()
        if not key:
            raise LLMError("MT_LLM_API_KEY is empty. Add your own OpenDev key to .env.")
        self.model = settings.llm_model
        self._limit = {settings.llm_max_tokens_field: settings.llm_max_tokens}
        self._client = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {key}"},
            timeout=settings.llm_timeout_seconds,
            transport=transport or httpx.HTTPTransport(retries=2),
        )

    def complete(self, role: str, messages: list[dict[str, str]]) -> Reply:
        body = {"model": self.model, "messages": messages, **self._limit}
        try:
            response = self._client.post("chat/completions", json=body)
        except httpx.HTTPError as e:
            raise LLMError(f"could not reach the model provider: {type(e).__name__}") from e
        if response.is_error:
            raise LLMError(f"provider returned {response.status_code}: {response.text[:300]}")
        try:
            data = response.json()
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise LLMError("provider returned an unexpected response format") from e
        if choice.get("finish_reason") == "length":
            raise LLMError(f"{role} reply was cut off. Raise MT_LLM_MAX_TOKENS.")
        usage = data.get("usage") or {}
        return Reply(text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))


class Session:
    """Runs validated calls, keeps a log and enforces the token budget."""

    def __init__(self, llm: LLM, token_budget: int):
        self.llm = llm
        self.token_budget = token_budget
        self.steps: list[Step] = []

    @property
    def tokens(self) -> int:
        return sum(s.input_tokens + s.output_tokens for s in self.steps)

    def ask(
        self,
        role: str,
        system: str,
        payload: dict,
        output: type[T],
        check: Callable[[T], list[str]] = lambda _: [],
    ) -> T:
        """Get an answer matching `output`. On a bad answer, send the errors back and retry."""
        schema = json.dumps(output.model_json_schema())
        messages = [
            {
                "role": "system",
                "content": f"{system}\n\nReply with one JSON object only, matching this schema:\n"
                f"{schema}",
            },
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        step = Step(role=role, attempts=0)
        self.steps.append(step)
        problems: list[str] = []
        for _ in range(MAX_ATTEMPTS):
            if self.tokens >= self.token_budget:
                raise LLMError(f"token budget of {self.token_budget} used up at {role}")
            reply = self.llm.complete(role, messages)
            step.attempts += 1
            step.input_tokens += reply.input_tokens
            step.output_tokens += reply.output_tokens
            try:
                answer = output.model_validate_json(_json_part(reply.text))
                problems = check(answer)
                if not problems:
                    return answer
            except ValidationError as e:
                problems = [f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]
            messages = messages[:2] + [
                {"role": "assistant", "content": reply.text or "(empty)"},
                {
                    "role": "user",
                    "content": "Fix these problems and send the full JSON object again:\n- "
                    + "\n- ".join(problems[:20]),
                },
            ]
        raise LLMError(
            f"{role} gave invalid output {MAX_ATTEMPTS} times: {'; '.join(problems[:5])}"
        )


def _json_part(text: str) -> str:
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text
