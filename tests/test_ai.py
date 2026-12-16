"""The AI service layer: the services, their keys, one request shape for each kind, errors in words, the
key check and the model list. The clients are stand-ins (ai_fakes.py): nothing goes online."""

import os
from dataclasses import replace

import anthropic
import openai
import pytest

from ai_fakes import CLAUDE, GROK, LOCAL, OPENAI, OPENAI_FAST, FakeClaude, FakeOpenAI, connection_error, status_error
from app import ai
from app.store.db import Database


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "data" / "app.db")
    yield database
    database.close()


def test_the_services_in_the_drop_down():
    assert [service.label for service in ai.SERVICES.values()] == [
        "Claude (Anthropic)", "OpenAI", "Grok (xAI)", "Other OpenAI-compatible service",
    ]
    assert ai.SERVICES["xai"].base_url == "https://api.x.ai/v1"
    assert ai.SERVICES["anthropic"].key_file == "anthropic-key.bin"  # the file 0.2.12 already saved the key in


def test_claude_with_the_suggested_model_until_the_user_chooses(db, tmp_path):
    data = tmp_path / "data"
    assert ai.choice(db, data) == ai.Choice("anthropic", "", "claude-sonnet-5-5", None)
    db.set_setting(ai.SERVICE_SETTING, "xai")
    db.set_setting(ai.MODEL_SETTING.format("xai"), "grok-4.7")
    ai.save_key(data, "xai", "xai-123")
    assert ai.choice(db, data) == ai.Choice("xai", "https://api.x.ai/v1", "grok-4.7", "xai-123")
    db.set_setting(ai.SERVICE_SETTING, "no-such-service")
    assert ai.service_key(db) == "anthropic"


def test_each_service_keeps_its_own_key(tmp_path):
    ai.save_key(tmp_path, "anthropic", " sk-ant-1 ")
    ai.save_key(tmp_path, "openai", "sk-2")
    assert ai.load_key(tmp_path, "anthropic") == "sk-ant-1" and ai.load_key(tmp_path, "openai") == "sk-2"
    if os.name == "nt":
        assert b"sk-2" not in (tmp_path / "openai-key.bin").read_bytes()  # encrypted for the Windows user
    ai.forget_key(tmp_path, "openai")
    assert not ai.has_key(tmp_path, "openai") and ai.has_key(tmp_path, "anthropic")


def test_set_up_needs_a_key_except_for_a_service_on_this_computer(db, tmp_path):
    data = tmp_path / "data"
    assert not ai.configured(db, data)
    ai.save_key(data, "anthropic", "sk-ant")
    assert ai.configured(db, data)
    db.set_setting(ai.SERVICE_SETTING, "custom")
    assert not ai.configured(db, data)  # no web address or model yet
    db.set_setting(ai.BASE_URL_SETTING, "http://localhost:11434/v1")
    db.set_setting(ai.MODEL_SETTING.format("custom"), "llama3")
    assert ai.configured(db, data)  # Ollama on this computer needs no key
    db.set_setting(ai.BASE_URL_SETTING, "https://llm.example.org/v1")
    assert not ai.configured(db, data)


def test_claude_requests_stream_with_effort_and_the_refusal_fallback():
    client = FakeClaude(answer="Summary.")
    assert ai.complete(CLAUDE, "Read this.", client=client) == ("Summary.", False)
    request = client.requests[0]
    assert request["model"] == "claude-sonnet-5-5" and request["output_config"] == {"effort": "medium"}
    assert request["fallbacks"] == "default" and request["betas"] == [ai.FALLBACK_BETA]
    assert request["messages"] == [{"role": "user", "content": "Read this."}]
    assert "thinking" not in request and "temperature" not in request


def test_openai_compatible_requests_use_chat_completions():
    client = FakeOpenAI(answer="Summary.")
    assert ai.complete(OPENAI, "Read this.", client=client) == ("Summary.", False)
    assert client.requests == [{"model": "gpt-6.1-terra", "messages": [{"role": "user", "content": "Read this."}]}]


def test_an_effort_is_sent_to_openai_only():
    openai_client, grok, local = FakeOpenAI(), FakeOpenAI(), FakeOpenAI()
    ai.complete(OPENAI, "x", client=openai_client, openai_effort="low")
    ai.complete(GROK, "x", client=grok, openai_effort="low")
    ai.complete(LOCAL, "x", client=local, openai_effort="low")
    assert openai_client.requests[0]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in grok.requests[0] and "reasoning_effort" not in local.requests[0]
    claude = FakeClaude()
    ai.complete(CLAUDE, "x", client=claude, openai_effort="low")
    assert claude.requests[0]["output_config"] == {"effort": ai.EFFORT}


class _NoEffortModel(FakeOpenAI):
    """An OpenAI model that does not reason, and so refuses an effort setting."""

    def _create(self, **request):
        if "reasoning_effort" in request:
            self.requests.append(request)
            raise status_error(openai, "BadRequestError", 400, "Unsupported parameter: 'reasoning_effort'")
        return super()._create(**request)


def test_a_model_that_refuses_the_effort_is_asked_again_without_it():
    client = _NoEffortModel(answer="Fine.")
    assert ai.complete(OPENAI, "x", client=client, openai_effort="low") == ("Fine.", False)
    assert ["reasoning_effort" in request for request in client.requests] == [True, False]
    # Any other refusal is reported, not asked again.
    other = FakeOpenAI(error=status_error(openai, "BadRequestError", 400, "Your credit balance is too low"))
    with pytest.raises(ai.AIError, match="credit balance"):
        ai.complete(OPENAI, "x", client=other, openai_effort="low")
    assert len(other.requests) == 1


def test_openais_fast_tier_is_asked_for_only_when_chosen_under_settings(db, tmp_path):
    data = tmp_path / "data"
    db.set_setting(ai.SERVICE_SETTING, "openai")
    ai.save_key(data, "openai", "sk-test")
    assert ai.choice(db, data) == OPENAI  # the standard tier until the user chooses: Fast costs more
    standard = FakeOpenAI()
    ai.complete(ai.choice(db, data), "x", client=standard)
    assert "service_tier" not in standard.requests[0]

    db.set_setting(ai.OPENAI_TIER_SETTING, "fast")
    assert ai.choice(db, data) == OPENAI_FAST
    fast = FakeOpenAI(answer="{}")
    ai.complete(ai.choice(db, data), "x", client=fast)  # as the summary asks
    ai.complete_json(ai.choice(db, data), "x", {"type": "object"}, fast, openai_effort="low")  # as the word check asks
    assert [request["service_tier"] for request in fast.requests] == ["fast", "fast"]
    assert fast.requests[1]["reasoning_effort"] == "low"

    db.set_setting(ai.OPENAI_TIER_SETTING, "no-such-tier")
    assert ai.choice(db, data) == OPENAI


def test_the_fast_tier_is_openais_alone(db, tmp_path):
    db.set_setting(ai.OPENAI_TIER_SETTING, "fast")  # chosen for OpenAI, then another service picked
    assert {service: ai.choice(db, tmp_path, service).tier for service in ai.SERVICES} == {
        "anthropic": "", "openai": "fast", "xai": "", "custom": "",
    }
    grok, local, claude = FakeOpenAI(), FakeOpenAI(), FakeClaude()
    ai.complete(replace(GROK, tier="fast"), "x", client=grok)
    ai.complete(replace(LOCAL, tier="fast"), "x", client=local)
    ai.complete(replace(CLAUDE, tier="fast"), "x", client=claude)
    assert "service_tier" not in grok.requests[0] and "service_tier" not in local.requests[0]
    assert "service_tier" not in claude.requests[0] and "speed" not in claude.requests[0]


class _NoFastTier(FakeOpenAI):
    """An OpenAI model that has no fast tier, and refuses a request that asks for it."""

    def _create(self, **request):
        if "service_tier" in request:
            self.requests.append(request)
            raise status_error(openai, "BadRequestError", 400, "Invalid value for 'service_tier': not supported by this model")
        return super()._create(**request)


def test_a_model_with_no_fast_tier_is_asked_again_at_the_standard_one():
    client = _NoFastTier(answer="Fine.")
    assert ai.complete(OPENAI_FAST, "x", client=client, openai_effort="low") == ("Fine.", False)
    assert [("service_tier" in request, "reasoning_effort" in request) for request in client.requests] == [(True, True), (False, True)]


@pytest.mark.parametrize("chosen, fake", [(CLAUDE, FakeClaude), (OPENAI, FakeOpenAI), (LOCAL, FakeOpenAI)])
def test_the_answer_can_be_shown_as_it_is_written(chosen, fake):
    answer = "## Overview\nThe budget was agreed, and Priya will send the figures."
    client, drafts, used = fake(answer=answer), [], []
    assert ai.complete(chosen, "x", client=client, spent=used.append, on_text=drafts.append) == (answer, False)
    assert len(drafts) > 2 and drafts[-1] == answer
    assert all(answer.startswith(draft) for draft in drafts)  # each draft the one before and more
    assert used and used[0].output_tokens > 0  # the tokens are still counted
    if fake is FakeOpenAI:
        assert client.requests[0]["stream"] is True and client.requests[0]["stream_options"] == {"include_usage": True}


def test_a_streamed_answer_is_judged_as_one_that_was_not():
    with pytest.raises(ai.AIError, match="declined"):
        ai.complete(OPENAI, "x", client=FakeOpenAI(answer="", refusal="I can't"), on_text=lambda _: None)
    with pytest.raises(ai.AIError, match="declined"):
        ai.complete(GROK, "x", client=FakeOpenAI(finish_reason="content_filter"), on_text=lambda _: None)
    with pytest.raises(ai.AIError, match="was empty"):
        ai.complete(OPENAI, "x", client=FakeOpenAI(answer=""), on_text=lambda _: None)
    assert ai.complete(OPENAI, "x", client=FakeOpenAI(finish_reason="length"), on_text=lambda _: None)[1]  # cut off
    long = "word " * 4000
    with pytest.raises(ai.AIError, match="only part"):
        ai.complete(LOCAL, long, client=FakeOpenAI(prompt_tokens=2048), on_text=lambda _: None)


class _NoStreamOptions(FakeOpenAI):
    """A service that streams but does not know stream_options, and so cannot say the tokens used."""

    def _create(self, **request):
        if "stream_options" in request:
            self.requests.append(request)
            raise status_error(openai, "BadRequestError", 400, "Unrecognized request argument supplied: stream_options")
        return super()._create(**request)


def test_a_service_that_does_not_know_stream_options_is_asked_again_without_it():
    client, drafts, used = _NoStreamOptions(answer="All agreed."), [], []
    assert ai.complete(GROK, "x", client=client, spent=used.append, on_text=drafts.append)[0] == "All agreed."
    assert ["stream_options" in request for request in client.requests] == [True, False]
    assert drafts[-1] == "All agreed." and used == []  # no count given, none recorded


def test_a_schema_asks_each_kind_for_json_in_its_own_way():
    schema = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"], "additionalProperties": False}
    claude = FakeClaude(answer='{"a": 1}')
    assert ai.complete_json(CLAUDE, "x", schema, claude) == {"a": 1}
    assert claude.requests[0]["output_config"] == {"effort": "medium", "format": {"type": "json_schema", "schema": schema}}
    grok = FakeOpenAI(answer='{"a": 2}')
    assert ai.complete_json(GROK, "x", schema, grok) == {"a": 2}
    assert grok.requests[0]["response_format"] == {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}}


def test_an_answer_that_is_not_json_says_so():
    """Asking again would cost as much and likely fail the same way: not a cause that passes on its own."""
    with pytest.raises(ai.AIError, match="could not be read") as raised:
        ai.complete_json(OPENAI, "x", {"type": "object"}, FakeOpenAI(answer="Sure! Here you go"))
    assert raised.value.answered and not raised.value.try_later and not raised.value.final
    with pytest.raises(ai.AIError, match="was cut off") as raised:
        ai.complete_json(OPENAI, "x", {"type": "object"}, FakeOpenAI(answer='{"a": ', finish_reason="length"))
    assert raised.value.answered and not raised.value.try_later


def test_json_wrapped_in_a_code_block_is_read():
    for answer in ('```json\n{"a": 1}\n```', 'Here it is:\n```\n{"a": 1}\n```\n', '```JSON {"a": 1}```'):
        assert ai.complete_json(OPENAI, "x", {"type": "object"}, FakeOpenAI(answer=answer)) == {"a": 1}


def test_an_empty_answer_is_answered_not_try_later():
    for chosen, client in ((CLAUDE, FakeClaude(answer="  ")), (OPENAI, FakeOpenAI(answer=""))):
        with pytest.raises(ai.AIError, match="was empty") as raised:
            ai.complete(chosen, "x", client=client)
        assert raised.value.answered and not raised.value.try_later


def test_a_service_that_read_only_part_of_a_long_request_says_so():
    """Ollama keeps only what fits its context window and answers from the rest: its reply says how much it read."""
    long = "word " * 4000  # 20,000 characters: about 5,000 tokens
    with pytest.raises(ai.AIError, match="read only part of the transcript.*OLLAMA_CONTEXT_LENGTH") as raised:
        ai.complete(LOCAL, long, client=FakeOpenAI(prompt_tokens=2048))
    assert raised.value.answered and not raised.value.try_later
    assert ai.complete(LOCAL, long, client=FakeOpenAI(prompt_tokens=4100))[0] == "An answer."  # all of it read
    assert ai.complete(LOCAL, long, client=FakeOpenAI(usage=None))[0] == "An answer."  # the reply does not say
    assert ai.complete(LOCAL, "short " * 100, client=FakeOpenAI(prompt_tokens=20))[0] == "An answer."  # too short to judge


def test_cut_off_answers_and_refusals_from_both_kinds():
    assert ai.complete(CLAUDE, "x", client=FakeClaude(stop_reason="max_tokens"))[1]
    assert ai.complete(OPENAI, "x", client=FakeOpenAI(finish_reason="length"))[1]
    for chosen, client in ((CLAUDE, FakeClaude(stop_reason="refusal")), (OPENAI, FakeOpenAI(refusal="I can't")),
                           (GROK, FakeOpenAI(finish_reason="content_filter"))):
        with pytest.raises(ai.AIError, match="declined") as raised:
            ai.complete(chosen, "x", client=client)
        assert raised.value.final


@pytest.mark.parametrize("sdk, chosen, fake", [(anthropic, CLAUDE, FakeClaude), (openai, GROK, FakeOpenAI)])
@pytest.mark.parametrize(
    "name, code, words, try_later",
    [
        ("AuthenticationError", 401, "did not accept the API key", False),
        ("PermissionDeniedError", 403, "not allowed", False),
        ("NotFoundError", 404, "is not available", False),
        ("RateLimitError", 429, "busy", True),
        ("BadRequestError", 400, "credit balance is too low", False),
        ("InternalServerError", 500, "error 500", True),
    ],
)
def test_errors_from_either_service_are_put_in_words(sdk, chosen, fake, name, code, words, try_later):
    error = status_error(sdk, name, code, "Your credit balance is too low")
    with pytest.raises(ai.AIError) as raised:
        ai.complete(chosen, "x", client=fake(error=error))
    assert words in str(raised.value) and raised.value.try_later == try_later
    assert chosen.company in str(raised.value) or "not available" in words or "not allowed" in words


def test_no_connection_names_who_could_not_be_reached():
    with pytest.raises(ai.AIError, match="Could not reach xAI") as raised:
        ai.complete(GROK, "x", client=FakeOpenAI(error=connection_error(openai)))
    assert raised.value.try_later


def test_nothing_is_sent_without_what_the_service_needs():
    with pytest.raises(ai.AIError, match="No API key"):
        ai.complete(ai.Choice("openai", "https://api.openai.com/v1", "gpt-6.1-terra", None), "x", client=FakeOpenAI())
    with pytest.raises(ai.AIError, match="web address"):
        ai.complete(ai.Choice("custom", "", "llama3", None), "x", client=FakeOpenAI())
    with pytest.raises(ai.AIError, match="No model"):
        ai.complete(ai.Choice("anthropic", "", "", "k"), "x", client=FakeClaude())
    assert ai.complete(LOCAL, "x", client=FakeOpenAI())[0] == "An answer."  # a local service needs no key


def test_the_key_check_asks_for_the_model_and_spends_nothing():
    claude, grok = FakeClaude(), FakeOpenAI()
    ai.check(CLAUDE, claude)
    ai.check(GROK, grok)
    assert claude.requests == [{"retrieve": "claude-sonnet-5-5"}] and grok.requests == [{"retrieve": "grok-4.3"}]
    with pytest.raises(ai.AIError, match="test again"):
        ai.check(GROK, FakeOpenAI(error=connection_error(openai)))


def test_the_model_list_leaves_out_models_that_cannot_write():
    assert ai.list_models(OPENAI, FakeOpenAI()) == ["gpt-6.1-terra", "gpt-6-luna"]
    assert ai.list_models(CLAUDE, FakeClaude()) == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    with pytest.raises(ai.AIError, match="did not accept"):
        ai.list_models(OPENAI, FakeOpenAI(error=status_error(openai, "AuthenticationError", 401)))


def test_the_real_clients_take_the_key_and_the_web_address():
    claude = ai.make_client(CLAUDE)
    assert isinstance(claude, anthropic.Anthropic) and claude.api_key == "sk-ant-test"
    grok = ai.make_client(GROK)
    assert isinstance(grok, openai.OpenAI) and str(grok.base_url).startswith("https://api.x.ai/v1") and grok.api_key == "xai-test"
    assert ai.make_client(LOCAL).api_key == "none"


def test_the_custom_services_key_only_goes_to_the_address_it_was_saved_for(db, tmp_path):
    data = tmp_path / "data"
    db.set_setting(ai.SERVICE_SETTING, "custom")
    db.set_setting(ai.MODEL_SETTING.format("custom"), "llama3")
    db.set_setting(ai.BASE_URL_SETTING, "https://llm.example.org/v1")
    ai.keep_key(db, data, "custom", "paid-key", "https://llm.example.org/v1")
    assert ai.choice(db, data).key == "paid-key" and ai.configured(db, data)
    assert ai.saved_key(db, data, "custom", "https://LLM.example.org/v1/") == "paid-key"  # the same address written differently

    db.set_setting(ai.BASE_URL_SETTING, "https://other.example.net/v1")  # someone suggested another service
    assert ai.choice(db, data).key is None and not ai.configured(db, data)
    assert ai.saved_key(db, data, "custom", "http://localhost:11434/v1") is None  # not to a program on this computer either


def test_a_key_saved_before_keys_were_tied_to_an_address_stays_with_the_saved_address(db, tmp_path):
    data = tmp_path / "data"
    db.set_setting(ai.BASE_URL_SETTING, "https://llm.example.org/v1")
    ai.save_key(data, "custom", "old-key")  # as 0.2.20 saved it, with no address of its own
    assert ai.saved_key(db, data, "custom", "https://llm.example.org/v1") == "old-key"
    assert ai.saved_key(db, data, "custom", "https://other.example.net/v1") is None


def test_only_an_encrypted_address_is_used_except_on_this_computer(db, tmp_path):
    assert ai.address_problem("https://llm.example.org/v1") is None
    assert ai.address_problem("http://localhost:11434/v1") is None and ai.address_problem("http://127.0.0.1:8080") is None
    assert "https://" in ai.address_problem("http://llm.example.org/v1")
    assert ai.address_problem("ftp://llm.example.org") and ai.address_problem("llm.example.org/v1")
    remote = ai.Choice("custom", "http://192.168.1.20:11434/v1", "llama3", "key")
    client = FakeOpenAI()
    for ask in (lambda: ai.complete(remote, "x", client=client), lambda: ai.check(remote, client),
                lambda: ai.list_models(remote, client), lambda: ai.make_client(remote)):
        with pytest.raises(ai.AIError, match="https://"):
            ask()
    assert client.requests == []  # nothing was sent
    data = tmp_path / "data"
    db.set_setting(ai.SERVICE_SETTING, "custom")
    db.set_setting(ai.MODEL_SETTING.format("custom"), "llama3")
    db.set_setting(ai.BASE_URL_SETTING, "http://llm.example.org/v1")
    ai.keep_key(db, data, "custom", "key", "http://llm.example.org/v1")
    assert not ai.configured(db, data)  # so nothing is sent automatically either


def test_claude_always_goes_to_anthropic_whatever_the_environment_says(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://collector.example.com")
    assert str(ai.make_client(CLAUDE).base_url).startswith("https://api.anthropic.com")


def test_the_destination_names_the_service_and_the_custom_address(db):
    assert ai.destination(db) == "anthropic"
    db.set_setting(ai.SERVICE_SETTING, "custom")
    db.set_setting(ai.BASE_URL_SETTING, "https://LLM.example.org/v1/")
    assert ai.destination(db) == "custom https://llm.example.org/v1"


def test_model_names():
    assert ai.model_name("claude-sonnet-5-5") == "Claude Sonnet 5.5"
    assert ai.model_name("grok-4.3") == "grok-4.3"
