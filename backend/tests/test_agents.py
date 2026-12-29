import json

import httpx
import pytest

from markettwin.agents.fake import FakeLLM
from markettwin.agents.llm import LLMError, OpenAICompatible, Reply, Session
from markettwin.agents.pipeline import analyse
from markettwin.contracts import Strict


class Answer(Strict):
    n: int


class Scripted:
    model = "scripted"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []

    def complete(self, role, messages):
        self.seen.append(messages)
        return Reply(self.replies.pop(0), 10, 5)


class Spy(FakeLLM):
    def __init__(self, file):
        super().__init__(file)
        self.roles, self.prompts = [], []

    def complete(self, role, messages):
        self.roles.append(role)
        self.prompts.append(json.dumps(messages, ensure_ascii=False))
        return super().complete(role, messages)


def test_bad_answers_are_retried_with_the_error():
    llm = Scripted("sorry", '{"n": "x"}', '```json\n{"n": 3}\n```')
    session = Session(llm, 1000)
    assert session.ask("r", "s", {}, Answer).n == 3
    assert "Fix these problems" in llm.seen[1][-1]["content"]
    assert session.steps[0].attempts == 3
    assert session.tokens == 45


def test_gives_up_after_three_bad_answers():
    with pytest.raises(LLMError, match="invalid output 3 times"):
        Session(Scripted("a", "b", "c"), 1000).ask("r", "s", {}, Answer)


def test_token_budget_stops_the_run():
    with pytest.raises(LLMError, match="token budget"):
        Session(Scripted("bad", "bad"), 15).ask("r", "s", {}, Answer)


def test_invented_evidence_is_rejected(load):
    file, _ = load("fitness-app")
    llm = FakeLLM(file)
    llm._answers["analyst"]["assumptions"][0]["evidence_ids"] = ["made-up"]
    with pytest.raises(LLMError, match="unknown evidence id made-up"):
        analyse(file.scenario, file.evidence, llm, 1000)


def test_reviewer_can_ask_for_exactly_one_revision(load):
    file, _ = load("invoice-tool")
    llm = Spy(file)
    llm._answers["reviewer"]["challenges"][0]["needs_revision"] = True
    analyse(file.scenario, file.evidence, llm, 1000)
    assert llm.roles == ["researcher", "analyst", "reviewer", "analyst-revision"]


def test_answer_key_never_reaches_the_first_agent(load):
    file, _ = load("lunch-club")
    llm = Spy(file)
    analyse(file.scenario, file.evidence, llm, 1000)
    assert file.expected.trap not in "".join(llm.prompts)
    assert file.reference.challenges[0].issue not in "".join(llm.prompts)
    assert file.reference.assumptions[0].rationale not in llm.prompts[0]


def provider(settings, handler):
    live = settings.model_copy(update={"llm_api_key": type(settings.llm_api_key)("secret-key")})
    llm = OpenAICompatible(live, httpx.MockTransport(handler))
    llm.retry_delay = 0
    return llm


def stream(*events):
    lines = [f"data: {json.dumps(e)}\n\n" for e in events]
    return httpx.Response(200, text="".join(lines) + "data: [DONE]\n\n")


def text(content, finish=None):
    return {"choices": [{"delta": {"content": content}, "finish_reason": finish}]}


USAGE = {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}


def test_provider_streams_the_reply(settings):
    def handler(request):
        assert str(request.url) == "https://api.openai-next.com/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer secret-key"
        body = json.loads(request.content)
        assert body["model"] == settings.llm_model
        assert body["stream"] is True
        return stream(text("h"), text("i"), text("", "stop"), USAGE)

    assert provider(settings, handler).complete("r", []) == Reply("hi", 7, 2)


@pytest.mark.parametrize(
    "first",
    [
        httpx.Response(524, html="<!DOCTYPE html>"),
        httpx.Response(429, text="slow down"),
        stream(text("half an ans")),
        stream({"error": {"message": "overloaded"}}),
    ],
)
def test_temporary_faults_are_retried(settings, first):
    replies = [first, stream(text("ok", "stop"))]
    reply = provider(settings, lambda _: replies.pop(0)).complete("r", [])
    assert reply.text == "ok"
    assert len(reply.faults) == 1


@pytest.mark.parametrize(
    ("response", "message", "calls"),
    [
        (lambda: httpx.Response(401, text="bad key"), "401: bad key", 1),
        (lambda: httpx.Response(524, html="<!DOCTYPE html>"), "returned 524$", 3),
        (lambda: httpx.Response(200, text="data: nonsense\n\n"), "unexpected response", 1),
        (lambda: stream(text("{", "length")), "cut off", 1),
    ],
)
def test_provider_errors_are_clear(settings, response, message, calls):
    seen = []

    def handler(request):
        seen.append(request)
        return response()

    with pytest.raises(LLMError, match=message) as e:
        provider(settings, handler).complete("r", [])
    assert len(seen) == calls
    assert "secret-key" not in str(e.value)


def test_missing_key_is_explained(settings):
    with pytest.raises(LLMError, match="MT_LLM_API_KEY is empty"):
        OpenAICompatible(settings)
