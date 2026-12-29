"""The only file that talks to a model provider."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..contracts import Step

T = TypeVar("T", bound=BaseModel)
MAX_ATTEMPTS = 3


class LLMError(RuntimeError):
    pass


class TemporaryError(LLMError):
    """Worth trying again: a timeout, rate limit or provider fault."""


@dataclass
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    faults: list[str] = field(default_factory=list)


class LLM(Protocol):
    model: str

    def complete(self, role: str, messages: list[dict[str, str]]) -> Reply: ...


class OpenAICompatible:
    """Works with OpenDev and any other OpenAI-compatible endpoint."""

    retry_delay = 2.0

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
        faults: list[str] = []
        for attempt in range(MAX_ATTEMPTS):
            start = time.monotonic()
            try:
                reply = self._stream(role, messages)
                reply.faults = faults
                return reply
            except TemporaryError as e:
                if attempt == MAX_ATTEMPTS - 1:
                    raise
                faults.append(f"{e} after {time.monotonic() - start:.0f}s")
                time.sleep(self.retry_delay * 2**attempt)
        raise AssertionError("unreachable")

    def _stream(self, role: str, messages: list[dict[str, str]]) -> Reply:
        """Stream the reply. OpenDev's proxy drops long requests that send nothing for a while."""
        body = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            **self._limit,
        }
        reply, finish = Reply(""), None
        try:
            with self._client.stream("POST", "chat/completions", json=body) as response:
                if response.is_error:
                    response.read()
                    kind = TemporaryError if _is_temporary(response.status_code) else LLMError
                    raise kind(f"provider returned {response.status_code}{_detail(response)}")
                for line in response.iter_lines():
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    event = json.loads(line[5:])
                    if event.get("error"):
                        raise TemporaryError("provider reported an error during the reply")
                    if usage := event.get("usage"):
                        reply.input_tokens = usage.get("prompt_tokens") or 0
                        reply.output_tokens = usage.get("completion_tokens") or 0
                    for choice in event.get("choices") or []:
                        reply.text += (choice.get("delta") or {}).get("content") or ""
                        finish = choice.get("finish_reason") or finish
        except httpx.HTTPError as e:
            raise TemporaryError(f"lost contact with the provider: {type(e).__name__}") from e
        except (ValueError, AttributeError, TypeError) as e:
            raise LLMError("provider returned an unexpected response format") from e
        if finish is None:
            raise TemporaryError("the provider's reply ended early")
        if finish == "length":
            raise LLMError(f"{role} reply was cut off. Raise MT_LLM_MAX_TOKENS.")
        return reply


def _is_temporary(status: int) -> bool:
    return status in (408, 429) or status >= 500


def _detail(response: httpx.Response) -> str:
    """The provider's own message, without dumping an HTML error page."""
    if "html" in response.headers.get("content-type", "") or response.text.lstrip()[:1] == "<":
        return ""
    return f": {response.text[:300]}"


class Session:
    """Runs validated calls, keeps a log and enforces the token budget."""

    def __init__(self, llm: LLM, token_budget: int, on_step: Callable[[str], None] | None = None):
        self.llm = llm
        self.on_step = on_step or (lambda role: None)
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
        self.on_step(role)
        problems: list[str] = []
        for _ in range(MAX_ATTEMPTS):
            if self.tokens >= self.token_budget:
                raise LLMError(f"token budget of {self.token_budget} used up at {role}")
            reply = self.llm.complete(role, messages)
            step.attempts += 1
            step.provider_faults += reply.faults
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
