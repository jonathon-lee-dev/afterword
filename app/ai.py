"""The AI service that writes summaries and suggests word corrections: Claude, or any service that
accepts OpenAI's request format (OpenAI itself, Grok from xAI, or another, such as a local Ollama).

The user picks the service from a drop-down under Settings, with its model and API key. Everything
else in the app (app/summary.py, app/corrections.py) asks through complete(), so it works the same
whichever service is chosen.

Claude goes through Anthropic's own SDK. The others go through OpenAI's SDK, pointed at the
service's web address, using Chat Completions, the request format every such service accepts.

Each service's key is kept in its own encrypted file in the app's data folder
(app/store/protected.py), so switching between them does not mean pasting a key again.

Nothing here touches the database or Qt: Choice is read from the settings first and passed in, so
the request can run on a background thread.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

from app.store.protected import read_private, write_private

ANTHROPIC, COMPATIBLE = "anthropic", "openai-compatible"  # the two kinds of service


@dataclass(frozen=True)
class Service:
    label: str  # in the drop-down
    kind: str
    base_url: str  # "" for Claude (the SDK knows it) and for a service the user enters
    model: str  # the model suggested to start with; the user can pick another
    company: str  # who the transcript is sent to, in the Settings note
    key_file: str
    key_hint: str  # where to get a key


SERVICES = {
    "anthropic": Service(
        "Claude (Anthropic)", ANTHROPIC, "", "claude-sonnet-5-5", "Anthropic", "anthropic-key.bin",
        "Anthropic API key, from the Claude Console at platform.claude.com",
    ),
    "openai": Service(
        "OpenAI", COMPATIBLE, "https://api.openai.com/v1", "gpt-6.1-terra", "OpenAI", "openai-key.bin",
        "OpenAI API key, from platform.openai.com",
    ),
    "xai": Service(
        "Grok (xAI)", COMPATIBLE, "https://api.x.ai/v1", "grok-4.3", "xAI", "xai-key.bin",
        "xAI API key, from console.x.ai",
    ),
    "custom": Service(
        "Other OpenAI-compatible service", COMPATIBLE, "", "", "", "custom-key.bin",
        "The service's API key (leave empty for a local service that needs none)",
    ),
}
DEFAULT_SERVICE = "anthropic"

# Settings (the settings table)
SERVICE_SETTING = "ai_service"  # a key of SERVICES
BASE_URL_SETTING = "ai_base_url"  # the web address of the "custom" service
# The address the "custom" service's key was saved for. The key is only ever sent there, so a key for one
# service is not handed to the next address typed in. Missing (a key saved before this was kept): the
# address saved at the time, BASE_URL_SETTING.
KEY_ADDRESS_SETTING = "ai_custom_key_address"
MODEL_SETTING = "ai_model_{}"  # the model chosen for each service, by its key
# Settings' Speed choice, for the OpenAI service only: "" for OpenAI's standard tier, or OPENAI_FAST for its fast
# tier, where the same model answers about three times sooner at about twice the price for each token
# (measured 16 Dec 2026: benchmarks/README.md). Standard unless the user chooses Fast: it costs more.
OPENAI_TIER_SETTING = "ai_openai_tier"
OPENAI_FAST = "fast"

ANTHROPIC_URL = "https://api.anthropic.com"  # given to the SDK, so an ANTHROPIC_BASE_URL in the environment cannot send the key elsewhere
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")  # this computer

# Names for the models people are likely to see; any other model shows as its ID.
MODEL_NAMES = {
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-haiku-5-5": "Claude Haiku 5.5",
    "claude-opus-5-5": "Claude Opus 5.5",
}

MAX_TOKENS = 16000  # for Claude; other services are left to their own limit, which not all let you set
# A service that keeps only what fits its context window, as Ollama does, drops the start of a long request
# and answers from the rest. Its reply says how many tokens it read: fewer than this share of a rough count
# (CHARACTERS_PER_TOKEN) means part of the transcript was never read. Short requests are not checked, as
# the rough count is least sure there.
READ_AT_LEAST = 0.6
CHARACTERS_PER_TOKEN = 4
CHECK_READ_FROM_TOKENS = 1000
PART_READ = (
    "The AI service read only part of the transcript. Raise its context length (for Ollama, "
    "OLLAMA_CONTEXT_LENGTH) and try again."
)
EFFORT = "medium"  # Claude: how hard it thinks first. Reading and condensing does well at medium.
# OpenAI's own setting for how hard a reasoning model thinks first, sent only to OpenAI and only by a job that asks
# for it (the word check: app/corrections.py). Other services may not know it. A model that refuses it (one that
# does not reason) is asked again without it.
OPENAI_EFFORT_FIELD = "reasoning_effort"
# OpenAI's field for the tier a request is served on, sent only to OpenAI and only for the fast tier. A model
# with no fast tier that refuses it is asked again without it, and answers at the standard speed and price.
OPENAI_TIER_FIELD = "service_tier"
# Fields an OpenAI-compatible service may not know: when it refuses one by name, it is asked again without it.
OPTIONAL_FIELDS = (OPENAI_EFFORT_FIELD, OPENAI_TIER_FIELD, "stream_options")
TIMEOUT_SECONDS = 300
# If Claude declines a request for policy reasons (a false alarm on, say, a meeting about a cyber-security
# incident), the API tries the model's standard fallback in the same call instead of returning nothing.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIError(Exception):
    """No answer: the message says why, in words for the user.

    `try_later` is True when the cause may pass on its own (no connection, the service busy or down), so
    work waiting for the connection keeps waiting and is tried again soon. `final` is True when asking
    again would get the same answer (nothing to send, the model declining), so it stops waiting.
    `answered` is True when the service did answer, but with nothing the app can use (empty, cut off,
    unreadable, or read from only part of the transcript): asking again costs as much as the first time
    and will likely fail the same way, so work waiting for the connection is tried only a few times
    (app/ui/ai_service.py). Otherwise the user has something to fix, such as the key, and it is tried
    again the next time the app starts, the connection changes or Settings are saved.
    """

    def __init__(self, message: str, try_later: bool = False, final: bool = False, answered: bool = False):
        super().__init__(message)
        self.try_later = try_later
        self.final = final
        self.answered = answered


@dataclass(frozen=True)
class Usage:
    """The tokens one request used, as the service counted them: what it read (the transcript and
    instructions) and what it wrote (the answer, and any thinking first). Services charge by these.
    `tier`: the tier the service says it answered on, which sets the price of each token ("default" or
    "fast" from OpenAI); empty when it does not say."""

    input_tokens: int
    output_tokens: int
    tier: str = ""


@dataclass(frozen=True)
class Choice:
    """The service, model and key chosen under Settings: what a request needs.
    `tier`: OPENAI_FAST to ask OpenAI for its fast tier; empty for the standard one, and for every other service."""

    service: str
    base_url: str
    model: str
    key: str | None
    tier: str = ""

    @property
    def kind(self) -> str:
        return SERVICES[self.service].kind

    @property
    def company(self) -> str:
        return SERVICES[self.service].company or urlparse(self.base_url).hostname or "the service"


def model_name(model: str) -> str:
    return MODEL_NAMES.get(model, model)


# ---------------------------------------------------------------- settings


def service_key(db) -> str:
    key = db.get_setting(SERVICE_SETTING, DEFAULT_SERVICE) or DEFAULT_SERVICE
    return key if key in SERVICES else DEFAULT_SERVICE


def base_url(db, service: str) -> str:
    if service == "custom":
        return (db.get_setting(BASE_URL_SETTING, "") or "").strip()
    return SERVICES[service].base_url


def model(db, service: str) -> str:
    return (db.get_setting(MODEL_SETTING.format(service), "") or "").strip() or SERVICES[service].model


def openai_tier(db) -> str:
    """The tier chosen for OpenAI under Settings: OPENAI_FAST, or "" for the standard one."""
    return OPENAI_FAST if db.get_setting(OPENAI_TIER_SETTING, "") == OPENAI_FAST else ""


def choice(db, data_dir: Path, service: str | None = None) -> Choice:
    service = service or service_key(db)
    address = base_url(db, service)
    tier = openai_tier(db) if service == "openai" else ""
    return Choice(service, address, model(db, service), saved_key(db, data_dir, service, address), tier)


def destination(db) -> str:
    """Where requests go now: the service, and for "custom" its address. Work left waiting for the
    connection is marked with it, so it is never sent to a service chosen after it was made."""
    service = service_key(db)
    return f"{service} {same_address_form(base_url(db, service))}" if service == "custom" else service


def is_local(address: str) -> bool:
    return (urlparse(address).hostname or "").lower() in LOCAL_HOSTS


def needs_key(service: str, address: str = "") -> bool:
    """A local service (on this computer) may need no key; every other one does."""
    if service != "custom":
        return True
    return not is_local(address)


def address_problem(address: str) -> str | None:
    """Why the custom service's address cannot be used, in words for the user; None when it can.
    The transcript and the key travel to it, so only an encrypted (https) address will do, except
    for a service on this computer, whose requests never leave it."""
    parts = urlparse(address.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "The web address must start with https:// (or http:// for a service on this computer)."
    if parts.scheme == "http" and not is_local(address):
        return (
            "The web address must start with https://, so the transcript and the key are encrypted on their "
            "way. http:// is only for a service on this computer, such as http://localhost:11434/v1."
        )
    return None


def same_address_form(address: str) -> str:
    """An address written one way, so the same address typed with a different case or a trailing slash matches."""
    parts = urlparse(address.strip())
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{parts.path.rstrip('/')}" if parts.netloc else address.strip()


def key_address(db) -> str:
    """The address the custom service's saved key belongs to."""
    saved = db.get_setting(KEY_ADDRESS_SETTING, None)
    return (saved if saved is not None else base_url(db, "custom")) or ""


def saved_key(db, data_dir: Path, service: str, address: str) -> str | None:
    """The service's saved key, if it may be sent to `address`: the custom service's key only goes to
    the address it was saved for."""
    key = load_key(data_dir, service)
    if key and service == "custom" and same_address_form(key_address(db)) != same_address_form(address):
        return None
    return key


def keep_key(db, data_dir: Path, service: str, key: str, address: str = "") -> None:
    """Save a key typed under Settings; the custom service's key with the address it is for."""
    save_key(data_dir, service, key)
    if service == "custom":
        db.set_setting(KEY_ADDRESS_SETTING, address.strip())


def configured(db, data_dir: Path) -> bool:
    """A service, model and (where it needs one) a key are set."""
    service = service_key(db)
    address = base_url(db, service)
    if SERVICES[service].kind == COMPATIBLE and (not address or address_problem(address)):
        return False
    if not model(db, service):
        return False
    return saved_key(db, data_dir, service, address) is not None or not needs_key(service, address)


# ---------------------------------------------------------------- keys


def load_key(data_dir: Path, service: str) -> str | None:
    saved = read_private(Path(data_dir) / SERVICES[service].key_file)
    if saved is None:
        return None
    key = saved.decode("utf-8", errors="replace").strip()
    return key or None


def save_key(data_dir: Path, service: str, key: str) -> None:
    write_private(Path(data_dir) / SERVICES[service].key_file, key.strip().encode("utf-8"))


def forget_key(data_dir: Path, service: str) -> None:
    (Path(data_dir) / SERVICES[service].key_file).unlink(missing_ok=True)


def has_key(data_dir: Path, service: str) -> bool:
    return load_key(data_dir, service) is not None


# ---------------------------------------------------------------- requests


def make_client(chosen: Choice):
    """The SDK client for the chosen service. The key is passed in, so a key in the environment, or an
    `ant auth login` on this computer, is never used instead."""
    if chosen.kind == ANTHROPIC:
        import anthropic

        return anthropic.Anthropic(api_key=chosen.key or "", base_url=ANTHROPIC_URL, timeout=TIMEOUT_SECONDS, max_retries=2)
    _check_address(chosen)
    import openai

    # A local service may need no key, but the SDK insists on one: any text will do there.
    return openai.OpenAI(api_key=chosen.key or "none", base_url=chosen.base_url, timeout=TIMEOUT_SECONDS, max_retries=2)


def anthropic_request(chosen: Choice, content: str, schema: dict | None = None) -> dict:
    config = {"effort": EFFORT}
    if schema is not None:
        config["format"] = {"type": "json_schema", "schema": schema}
    return {
        "model": chosen.model,
        "max_tokens": MAX_TOKENS,
        "output_config": config,
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
        "messages": [{"role": "user", "content": content}],
    }


def compatible_request(chosen: Choice, content: str, schema: dict | None = None, openai_effort: str | None = None) -> dict:
    request = {"model": chosen.model, "messages": [{"role": "user", "content": content}]}
    if schema is not None:
        request["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}}
    if openai_effort and chosen.service == "openai":
        request[OPENAI_EFFORT_FIELD] = openai_effort
    if chosen.tier and chosen.service == "openai":
        request[OPENAI_TIER_FIELD] = chosen.tier
    return request


def complete(chosen: Choice, content: str, schema: dict | None = None, client=None, spent=None,
             openai_effort: str | None = None, on_text=None) -> tuple[str, bool]:
    """Ask the chosen service. Returns (the answer's text, whether it was cut off at its length limit).
    With `schema`, the answer is JSON matching it. Raises AIError. Goes online: run it off the window's thread.

    `spent`, if given, is called with the request's Usage as soon as the service answers, before the
    answer is looked at: an answer that is then refused, empty or unreadable was still paid for. It is
    not called when the service did not answer, or did not say how many tokens it used.

    `openai_effort`: how hard OpenAI's model thinks first ("low", "medium", "high"); ignored by other services.

    `on_text`, if given, is called with the answer's text so far each time more of it arrives, on this
    thread, so it can be shown while it is written. Only a draft: what is returned is the answer, and a
    part of the draft may not be in it (if Claude declined and its fallback model wrote the answer)."""
    if chosen.kind == COMPATIBLE and not chosen.base_url:
        raise AIError("No web address is set for the AI service. Add one under Settings.")
    _check_address(chosen)
    if not chosen.key and needs_key(chosen.service, chosen.base_url):
        raise AIError(f"No API key is saved for {SERVICES[chosen.service].label}. Add one under Settings.")
    if not chosen.model:
        raise AIError("No model is chosen for the AI service. Choose one under Settings.")
    client = client or make_client(chosen)
    if chosen.kind == ANTHROPIC:
        return _complete_anthropic(chosen, content, schema, client, spent, on_text)
    return _complete_compatible(chosen, content, schema, client, spent, openai_effort, on_text)


def _count(value) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def anthropic_usage(message) -> Usage | None:
    """Claude counts what it read from its prompt cache apart from the rest; all of it was read."""
    usage = getattr(message, "usage", None)
    if usage is None:
        return None
    read = sum(_count(getattr(usage, name, 0)) for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return Usage(read, _count(getattr(usage, "output_tokens", 0)))


def compatible_usage(response) -> Usage | None:
    """OpenAI's names (prompt and completion tokens). A local service may not count them at all."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    tier = getattr(response, OPENAI_TIER_FIELD, None)
    return Usage(
        _count(getattr(usage, "prompt_tokens", 0)), _count(getattr(usage, "completion_tokens", 0)),
        tier if isinstance(tier, str) else "",
    )


def _report(spent, usage: Usage | None) -> None:
    if spent is not None and usage is not None:
        spent(usage)


def _complete_anthropic(chosen: Choice, content: str, schema: dict | None, client, spent, on_text=None) -> tuple[str, bool]:
    import anthropic

    try:
        # Streamed, so a long answer is not cut off by a request timeout.
        with client.beta.messages.stream(**anthropic_request(chosen, content, schema)) as stream:
            if on_text is not None:
                written = ""
                for piece in stream.text_stream:
                    written += piece
                    on_text(written)
            message = stream.get_final_message()
    except anthropic.APIError as error:
        raise _error(error, anthropic, chosen) from error
    _report(spent, anthropic_usage(message))
    if message.stop_reason == "refusal":
        raise AIError(f"{model_name(chosen.model)} declined this request.", final=True)
    answer = "".join(block.text for block in message.content if block.type == "text").strip()
    if not answer:
        raise AIError(f"The answer from {chosen.company} was empty. Try again.", answered=True)
    return answer, message.stop_reason == "max_tokens"


def _create(client, request: dict):
    """Send a Chat Completions request. A field the service refuses by name (OPTIONAL_FIELDS) is refused before
    anything is read, so the request is sent again without it."""
    import openai

    while True:
        try:
            return client.chat.completions.create(**request)
        except openai.BadRequestError as error:
            refused = next((field for field in OPTIONAL_FIELDS if field in request and field in str(error)), None)
            if refused is None:
                raise
            request.pop(refused)


def _gather(chunks, on_text):
    """A streamed answer put back together in the shape of one that was not, with `on_text` told the
    text so far as it arrives."""
    parts, refusal, finish_reason, usage, tier = [], [], None, None, None
    for chunk in chunks:
        usage = getattr(chunk, "usage", None) or usage
        tier = getattr(chunk, OPENAI_TIER_FIELD, None) or tier
        for choice in getattr(chunk, "choices", None) or []:
            if getattr(choice, "index", 0) != 0:
                continue
            delta = choice.delta
            if getattr(delta, "content", None):
                parts.append(delta.content)
                on_text("".join(parts))
            if getattr(delta, "refusal", None):
                refusal.append(delta.refusal)
            finish_reason = choice.finish_reason or finish_reason
    message = SimpleNamespace(content="".join(parts), refusal="".join(refusal) or None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish_reason)], usage=usage, service_tier=tier
    )


def _complete_compatible(chosen: Choice, content: str, schema: dict | None, client, spent,
                         openai_effort: str | None = None, on_text=None) -> tuple[str, bool]:
    import openai

    request = compatible_request(chosen, content, schema, openai_effort)
    if on_text is not None:
        # Streamed so the text can be shown as it comes. Asked to say the tokens used at the end, which a
        # service that does not know stream_options refuses (_create then asks without it).
        request["stream"] = True
        request["stream_options"] = {"include_usage": True}
    try:
        response = _create(client, request)
        if on_text is not None:
            response = _gather(response, on_text)
    except openai.APIError as error:
        raise _error(error, openai, chosen) from error
    _report(spent, compatible_usage(response))
    if not response.choices:
        raise AIError(f"The answer from {chosen.company} was empty. Try again.", answered=True)
    first = response.choices[0]
    if getattr(first.message, "refusal", None) or first.finish_reason == "content_filter":
        raise AIError(f"{model_name(chosen.model)} declined this request.", final=True)
    if read_only_part(content, getattr(getattr(response, "usage", None), "prompt_tokens", None)):
        raise AIError(PART_READ, answered=True)
    answer = (first.message.content or "").strip()
    if not answer:
        raise AIError(f"The answer from {chosen.company} was empty. Try again.", answered=True)
    return answer, first.finish_reason == "length"


def read_only_part(content: str, prompt_tokens) -> bool:
    """The service says it read far fewer tokens than `content` holds: it dropped part of it to fit its
    context window. False when it does not say."""
    if not isinstance(prompt_tokens, int) or isinstance(prompt_tokens, bool) or prompt_tokens <= 0:
        return False
    expected = len(content) / CHARACTERS_PER_TOKEN
    return expected >= CHECK_READ_FROM_TOKENS and prompt_tokens < READ_AT_LEAST * expected


# A JSON answer some models wrap in a Markdown code block despite being asked for JSON alone.
_FENCED = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def complete_json(chosen: Choice, content: str, schema: dict, client=None, spent=None, openai_effort: str | None = None) -> dict:
    """complete() with a schema, its answer read as JSON."""
    answer, cut_off = complete(chosen, content, schema, client, spent, openai_effort)
    data = _json(answer)
    if not isinstance(data, dict):
        problem = "was cut off" if cut_off else "could not be read"
        raise AIError(f"The answer from {chosen.company} {problem}. Try again.", answered=True)
    return data


def _json(answer: str):
    """The answer read as JSON, or from the code block it was wrapped in; None when it cannot be."""
    for text in (answer, *(match.group(1) for match in _FENCED.finditer(answer))):
        try:
            return json.loads(text)
        except ValueError:
            continue
    return None


def _error(error: Exception, sdk, chosen: Choice) -> AIError:
    """An SDK error, in words for the user. Both SDKs name their errors the same way."""
    company, model = chosen.company, model_name(chosen.model)
    if isinstance(error, sdk.AuthenticationError):
        return AIError(f"{company} did not accept the API key. Check it under Settings.")
    if isinstance(error, sdk.PermissionDeniedError):
        return AIError(f"This API key is not allowed to use {model}. Check the key's permissions with {company}.")
    if isinstance(error, sdk.NotFoundError):
        return AIError(f"{model} is not available to this API key, or the web address is wrong. Choose another model under Settings.")
    if isinstance(error, sdk.RateLimitError):
        return AIError(f"{company} is busy, or the account's usage limit was reached. It will try again later.", try_later=True)
    if isinstance(error, sdk.BadRequestError):
        # For example "Your credit balance is too low": the service's own words say what to do.
        return AIError(f"{company} refused the request: {error.message}")
    if isinstance(error, sdk.APIStatusError):
        return AIError(f"{company}'s service had a problem (error {error.status_code}). It will try again later.", try_later=True)
    if isinstance(error, sdk.APIConnectionError):  # includes a timeout
        return AIError(f"Could not reach {company}. Check the internet connection. It will try again when online.", try_later=True)
    return AIError(f"The request could not be made ({type(error).__name__}: {error}).")


# ---------------------------------------------------------------- checking the key, and listing models

# Models a summary cannot use, by words in their IDs (OpenAI lists its speech, image and embedding models too).
_NOT_FOR_TEXT = ("embedding", "tts", "whisper", "dall-e", "image", "audio", "realtime", "transcribe", "moderation", "search", "sora")


def check(chosen: Choice, client=None) -> None:
    """Check that the key works and can use the chosen model, without spending anything. Raises AIError."""
    _check_address(chosen)
    sdk = _sdk(chosen)
    client = client or make_client(chosen)
    try:
        client.models.retrieve(chosen.model)
    except sdk.APIConnectionError as error:
        raise AIError(f"Could not reach {chosen.company}. Check the internet connection and the web address, then test again.") from error
    except sdk.APIError as error:
        raise _error(error, sdk, chosen) from error


def list_models(chosen: Choice, client=None) -> list[str]:
    """The text models the key can use, newest first where the service says. Raises AIError."""
    _check_address(chosen)
    sdk = _sdk(chosen)
    client = client or make_client(chosen)
    try:
        found = [item.id for item in client.models.list()]
    except sdk.APIConnectionError as error:
        raise AIError(f"Could not reach {chosen.company}. Check the internet connection and the web address.") from error
    except sdk.APIError as error:
        raise _error(error, sdk, chosen) from error
    return [model for model in found if not any(word in model.lower() for word in _NOT_FOR_TEXT)]


def _check_address(chosen: Choice) -> None:
    """Nothing is sent to an address the transcript and key should not travel to (address_problem)."""
    if chosen.kind == COMPATIBLE:
        problem = address_problem(chosen.base_url)
        if problem:
            raise AIError(problem)


def _sdk(chosen: Choice):
    if chosen.kind == ANTHROPIC:
        import anthropic

        return anthropic
    import openai

    return openai
