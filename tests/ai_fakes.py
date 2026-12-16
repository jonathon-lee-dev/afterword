"""Stand-ins for the Anthropic and OpenAI clients, and a meeting folder to work on, for the AI tests.
Nothing here goes online."""

import json
from types import SimpleNamespace

import httpx2

from app import ai, summary


class _Stream:
    """What client.beta.messages.stream(...) gives: a context manager whose stream has get_final_message()."""

    def __init__(self, client, request):
        self._client, self._request = client, request

    def __enter__(self):
        return self._client.answer_for(self._request)

    def __exit__(self, *args):
        return False


def pieces(text: str, size: int = 8) -> list[str]:
    """The answer as a service streams it: a few characters at a time."""
    return [text[i:i + size] for i in range(0, len(text), size)]


class FakeClaude:
    """Stands in for anthropic.Anthropic: records each request and answers with `answer`, or raises `error`."""

    def __init__(self, answer="An answer.", stop_reason="end_turn", error=None, models=("claude-sonnet-5-5", "claude-haiku-5-5"),
                 usage=(1200, 300, 0, 0)):
        """`usage`: (input, output, cache written, cache read) tokens, as Claude counts them; None for no count.
        `during`, if set, is called with the text streamed so far after each piece."""
        self.requests = []
        self.answer, self.stop_reason, self.error, self._models = answer, stop_reason, error, models
        self.usage = usage
        self.during = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **request: _Stream(self, request)))
        self.models = SimpleNamespace(retrieve=self._retrieve, list=self._list)

    def answer_for(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        content = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.answer)]
        usage = None
        if self.usage is not None:
            names = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            usage = SimpleNamespace(**dict(zip(names, self.usage)))
        message = SimpleNamespace(stop_reason=self.stop_reason, content=content, usage=usage)
        return SimpleNamespace(get_final_message=lambda: message, text_stream=self._text_stream())

    def _text_stream(self):
        written = ""
        for piece in pieces(self.answer):
            written += piece
            yield piece
            if self.during:
                self.during(written)

    def _retrieve(self, model):
        self.requests.append({"retrieve": model})
        if self.error:
            raise self.error

    def _list(self):
        if self.error:
            raise self.error
        return [SimpleNamespace(id=model) for model in self._models]


class FakeOpenAI:
    """Stands in for openai.OpenAI (any OpenAI-compatible service)."""

    def __init__(self, answer="An answer.", finish_reason="stop", error=None, refusal=None,
                 models=("gpt-6.1-terra", "text-embedding-3-large", "gpt-6-luna", "whisper-1"), usage=(1500, 400),
                 prompt_tokens=None, tier=None):
        """`usage`: (prompt, completion) tokens, as OpenAI counts them; None for a service that gives no count.
        `prompt_tokens`: what the service says it read, in place of usage's first number.
        `tier`: the tier the service says it answered on, as OpenAI does ("default", "fast"); None for one that does not say."""
        self.requests = []
        self.tier = tier
        self.answer, self.finish_reason, self.error, self.refusal, self._models = answer, finish_reason, error, refusal, models
        if prompt_tokens is not None:
            usage = (prompt_tokens, usage[1] if usage else 0)
        self.usage = usage
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.models = SimpleNamespace(retrieve=self._retrieve, list=self._list)

    def _create(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        usage = None if self.usage is None else SimpleNamespace(prompt_tokens=self.usage[0], completion_tokens=self.usage[1])
        if request.get("stream"):
            return self._chunks(usage if (request.get("stream_options") or {}).get("include_usage") else None)
        message = SimpleNamespace(content=self.answer, refusal=self.refusal)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason=self.finish_reason)], usage=usage, service_tier=self.tier
        )

    def _chunks(self, usage):
        """The answer as Chat Completions streams it: pieces of text, then the reason it stopped, then the tokens used."""
        def chunk(content=None, refusal=None, finish_reason=None):
            delta = SimpleNamespace(content=content, refusal=refusal)
            return SimpleNamespace(
                choices=[SimpleNamespace(index=0, delta=delta, finish_reason=finish_reason)], usage=None, service_tier=self.tier
            )

        for piece in pieces(self.answer or ""):
            yield chunk(content=piece)
        if self.refusal:
            yield chunk(refusal=self.refusal)
        yield chunk(finish_reason=self.finish_reason)
        if usage is not None:
            yield SimpleNamespace(choices=[], usage=usage)

    def _retrieve(self, model):
        self.requests.append({"retrieve": model})
        if self.error:
            raise self.error

    def _list(self):
        if self.error:
            raise self.error
        return [SimpleNamespace(id=model) for model in self._models]


def status_error(sdk, name, code, message="error"):
    request = httpx2.Request("POST", "https://api.example.com/v1/messages")
    return getattr(sdk, name)(message, response=httpx2.Response(code, request=request), body=None)


def connection_error(sdk):
    return sdk.APIConnectionError(request=httpx2.Request("POST", "https://api.example.com/v1/messages"))


CLAUDE = ai.Choice("anthropic", "", "claude-sonnet-5-5", "sk-ant-test")
OPENAI = ai.Choice("openai", "https://api.openai.com/v1", "gpt-6.1-terra", "sk-test")
OPENAI_FAST = ai.Choice("openai", "https://api.openai.com/v1", "gpt-6.1-terra", "sk-test", ai.OPENAI_FAST)  # Settings: Speed, Fast
GROK = ai.Choice("xai", "https://api.x.ai/v1", "grok-4.3", "xai-test")
LOCAL = ai.Choice("custom", "http://localhost:11434/v1", "llama3", None)


def switch_on(db, data, automatic=False, words=False, service="anthropic"):
    db.set_setting(summary.ENABLED_SETTING, "1")
    db.set_setting(summary.AUTO_SETTING, "1" if automatic else "0")
    db.set_setting("corrections_enabled", "1" if words else "0")
    db.set_setting(ai.SERVICE_SETTING, service)
    ai.save_key(data, service, "sk-test")


def make_meeting(root, name="2026-12-11_093000", turns=None, subject="Budget review"):
    folder = root / "meetings" / name
    folder.mkdir(parents=True)

    def words(text, conf=0.95, unsure=()):
        return [{"w": w, "start": i, "end": i + 1, "conf": 0.3 if w in unsure else conf} for i, w in enumerate(text.split())]

    turns = turns if turns is not None else [
        {"start": 0, "end": 3, "speaker": "S1", "track": "mic", "text": "Shall we agree the budget?", "flags": [],
         "words": words("Shall we agree the budget?")},
        {"start": 4, "end": 12, "speaker": "S2", "track": "system", "text": "Yes, Pria will send the figures by Friday.",
         "flags": ["low-confidence"], "words": words("Yes, Pria will send the figures by Friday.", unsure=("Pria",))},
        {"start": 13, "end": 20, "speaker": "S1", "track": "mic", "text": "Thanks. The total is 40 thousand.", "flags": [],
         "words": words("Thanks. The total is 40 thousand.")},
    ]
    transcript = {
        "meta": {"mode": "own-laptop", "low_confidence_below": 0.6},
        "speakers": [
            {"id": "S1", "track": "mic", "name": "Alex", "person_id": 1},
            {"id": "S2", "track": "system", "name": None, "person_id": None},
        ],
        "turns": turns,
    }
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    meeting = {"mode": "own-laptop", "started_at": "2026-12-11T09:30:00+10:00", "attendee_names": ["Priya", "Tom"]}
    if subject:
        meeting["calendar"] = {"subject": subject}
    (folder / "meeting.json").write_text(json.dumps(meeting), encoding="utf-8")
    return folder

