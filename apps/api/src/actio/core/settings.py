"""Process configuration, read from ``ACTIO_*`` environment variables.

Settings never read ``.env`` files themselves: whatever starts the process supplies the
environment. Tests build their own settings, so local secrets can't leak into a test
run.
"""

import re
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BeforeValidator, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from actio.core.rate_limit import Rate


def _rate(value: object) -> object:
    return Rate.parse(value) if isinstance(value, str) else value


# A rate is written as text, such as `30/hour`. `NoDecode` keeps pydantic-settings from
# trying to read the environment variable as JSON first.
RateSetting = Annotated[Rate, NoDecode, BeforeValidator(_rate)]

ANSWERS_FOR_AT_MOST = 80
"""The longest name ``Settings.channels_answer_for`` may be, in characters, once the white
space around it is taken off: a company's or a service's name, which stands twice in what
a channel's model is told, and twice more where it is shown passages."""


class DatabaseSettings(BaseSettings):
    """The database's address, which every process reads, and each command beside the
    roles: ``PlanSettings`` and ``KnowledgeSettings`` add what each of those reads."""

    model_config = SettingsConfigDict(env_prefix="ACTIO_", frozen=True)

    database_url: SecretStr
    """Postgres, as ``postgresql://user:password@host:5432/database``. Required.

    It holds a password, so it is a secret: it never appears when settings are printed.
    A password with characters such as ``@`` or ``/`` must be percent-encoded.
    """

    @field_validator("database_url")
    @classmethod
    def _is_postgres(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(("postgresql://", "postgres://")):
            raise ValueError("must start with postgresql://")
        return value


class PlanSettings(DatabaseSettings):
    """What ``actio plan`` reads, and nothing else: the database's address and the plans
    file. So it runs where the settings it doesn't use are unset, or wrong, as Valkey's
    may be. ``Settings``, which every role reads, holds these too, as they are written
    here."""

    plans_file: Path = Path("config/plans.toml")
    """The file that says what the models cost, and how much each kind of account may
    use. Found the same way as the models file."""


class KnowledgeSettings(DatabaseSettings):
    """What ``actio knowledge`` reads, and nothing else: the database's address and the
    models file, which says whether the installation has a model that embeds texts. So it
    runs where the settings it doesn't use are unset, or wrong, as Valkey's may be.
    ``Settings`` holds the models file too, by the same default."""

    models_file: Path = Path("config/models.toml")
    """The file that lists the models on offer, as ``Settings.models_file``."""


class Settings(PlanSettings):
    """What a process of any role reads: those of ``PlanSettings``, and the rest."""

    host: str = "127.0.0.1"
    """Interface to listen on. Localhost by default; containers set ``0.0.0.0``."""

    port: int = Field(default=8000, ge=1, le=65535)

    log_level: Literal["critical", "error", "warning", "info", "debug"] = "info"

    forwarded_allow_ips: str = "127.0.0.1"
    """Proxies trusted to report the client's address and scheme (``X-Forwarded-*``).

    Comma-separated addresses, or ``*`` for any. ``compose.yaml`` sets ``*``, because in
    that stack no client reaches the API but through the reverse proxy: what else shares
    a network with it is the stack's own containers.

    The rate limits count by the address this yields. Under ``*`` it is the first of the
    header, so the reverse proxy sends one address and never a list, behind a further
    proxy or a CDN too, which it is told of (``ACTIO_TRUSTED_PROXIES``).
    """

    valkey_url: SecretStr
    """Valkey, as ``valkey://:password@host:6379/0``. Required, and a secret too."""

    public_url: str = "http://localhost:8080"
    """The address people open in their browser, such as ``https://chat.example.com``.

    It decides two things. Requests that change something must come from pages at this
    origin. And when it is ``https``, the session cookie is marked ``Secure`` and takes
    the ``__Host-`` prefix; over plain ``http`` it can't be.
    """

    valkey_prefix: str = Field(default="actio", pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")
    """Starts every key Actio keeps in Valkey, so two deployments can share a database."""

    models_file: Path = Path("config/models.toml")
    """The file that lists the models on offer. The default is where the repository
    keeps it, seen from the repository's root; the container image sets its own path."""

    ollama_url: str = Field(default="http://127.0.0.1:11434", pattern=r"^https?://[^\s/]+/?$")
    """Where the Ollama server is, as seen from this process. From inside a container,
    ``127.0.0.1`` is the container itself: ``compose.yaml`` points at the host instead."""

    searxng_url: str | None = Field(default=None, pattern=r"^https?://[^\s/]+/?$")
    """Where the installation's SearXNG is, the web search the chat's tool `search_web`
    asks (ADR 0070), as seen from this process. Unset, the chat has no web search.
    ``compose.yaml`` points at its container, and ``make dev`` at the port that publishes
    it on 127.0.0.1."""

    telegram_bot_token: SecretStr | None = None
    """The token of the installation's Telegram bot, as @BotFather gives it: the API's
    process then answers the private text messages the bot is sent (ADR 0077). Unset, or
    empty, there is no bot. A secret: whoever has it is the bot. ``compose.yaml`` gives
    it to the API alone, from ``TELEGRAM_BOT_TOKEN`` in ``.env``."""

    whatsapp_access_token: SecretStr | None = None
    """The access token the installation's WhatsApp number sends messages with, on Meta's
    WhatsApp Business Platform: one of the four settings of the WhatsApp channel, which is
    on only where all four are set (ADR 0083). A secret: whoever has it writes as the
    number. ``compose.yaml`` gives it to the API alone, from ``WHATSAPP_ACCESS_TOKEN`` in
    ``.env``, as it gives the other three. Unset, empty or blank, it isn't set."""

    whatsapp_phone_number_id: str | None = None
    """The WhatsApp number's id at Meta, digits alone, which is no secret: where messages
    are sent from, and the account its chats are held with. White space around it is
    taken off; unset, empty or blank, it isn't set; anything else but 1 to 32 digits is
    refused."""

    whatsapp_app_secret: SecretStr | None = None
    """The secret of the Meta app the number is under, the key Meta signs each delivery to
    the webhook with: a delivery whose signature doesn't fit is refused. A secret."""

    whatsapp_verify_token: SecretStr | None = None
    """A secret the installation makes up, which Meta sends back when it verifies the
    webhook's address: the address is verified only for it."""

    whatsapp_api_url: str | None = Field(default=None, pattern=r"^https?://[^\s/?#]+/?$")
    """Where the WhatsApp number's texts and read receipts are asked, in the place of
    Meta's Graph API: a stand-in for Meta, such as ``make whatsapp-stand-in``'s (ADR 0083,
    revision "the Graph API's address is a setting"). Unset, empty or blank, Meta's own,
    which a real number leaves it. An address alone, ``http://`` or ``https://``, a host
    with or without a port, and no path, query, user's name or password; a last ``/`` is
    taken off, and anything else is refused, a port that is none among it. No setting of
    the four: alone it turns nothing on. ``compose.yaml``
    gives it to the API alone, from ``WHATSAPP_API_URL`` in ``.env``."""

    channels_answer_for: str | None = None
    """Whom the installation's channels answer for, such as ``Velora Cycles``: a company's
    or a service's name as it stands in a sentence, "the assistant of Velora Cycles". A
    channel's model is told that it is their AI assistant, and the Telegram bot's greeting
    names them (ADR 0081). Unset, empty or blank, nobody is named, and "this service"
    stands in the name's place. White space around it is taken off; longer than
    ``ANSWERS_FOR_AT_MOST``, or with a character that isn't a printable one (``str.isprintable``: a line break, a
    tab, a no-break space), it is refused. ``compose.yaml`` gives it to the API alone, from ``.env``."""

    alive_file: Path | None = None
    """A file the worker touches while it works, for a health check to look at
    (``actio.core.alive``). ``compose.yaml`` sets it for the worker's container. Unset,
    nothing is written."""

    # --- Rate limits, written as `30/hour`: 30 at once, then one more every two minutes.
    # An address is the client's IPv4 address, or its IPv6 /64 network. Several people
    # behind one router share an address, and so share these.

    limit_guests_per_address: RateSetting = Rate.parse("30/hour")
    """New guest accounts from one address, started by the page's visitors."""

    limit_guests_per_channel: RateSetting = Rate.parse("30/hour")
    """New chats of one channel, each a guest account: all of the Telegram bot's
    together, and all of the WhatsApp number's together, each channel counted apart."""

    limit_signups_per_address: RateSetting = Rate.parse("10/hour")
    """Sign-up attempts from one address. Each one hashes a password, and says whether
    the email address is already registered."""

    limit_logins_per_address: RateSetting = Rate.parse("30/hour")
    """Login attempts from one address, whichever accounts they are for."""

    limit_logins_per_email: RateSetting = Rate.parse("10/hour")
    """Password attempts for one email address, wherever they come from: logins, changes
    of the password, which ask for the current one, and makings of an API key, which ask
    for it too."""

    limit_turns_per_user: RateSetting = Rate.parse("120/hour")
    """Messages one account, a guest included, may send to a model."""

    limit_warm_ups_per_user: RateSetting = Rate.parse("120/hour")
    """Requests one account, a guest included, may make to have a model loaded ahead of
    a question. The page makes one a minute at most, in each tab."""

    limit_uploads_per_user: RateSetting = Rate.parse("60/hour")
    """Documents one account, a guest included, may upload, kept or refused."""

    @field_validator("public_url")
    @classmethod
    def _is_an_origin(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("must look like https://chat.example.com")
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            raise ValueError("must be an address only, with no path")
        return f"{parts.scheme}://{parts.netloc}"

    @field_validator("telegram_bot_token", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        # `compose.yaml` passes the variable on as empty where `.env` has no token.
        return None if value == "" else value

    @field_validator(
        "whatsapp_access_token",
        "whatsapp_app_secret",
        "whatsapp_verify_token",
        "whatsapp_api_url",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        # `compose.yaml` passes each on as empty where `.env` doesn't set it.
        text = value.get_secret_value() if isinstance(value, SecretStr) else value
        return None if isinstance(text, str) and not text.strip() else value

    @field_validator("whatsapp_api_url")
    @classmethod
    def _a_host_alone(cls, value: str | None) -> str | None:
        # What the pattern lets through and no call could be asked at, or that would put
        # a name and a password into an address: refused here, at the start.
        if value is None:
            return None
        try:
            parts = urlsplit(value)
            port = parts.port
        except ValueError:
            parts, port = None, None
        if (
            parts is None
            or not parts.hostname
            or port == 0
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError(
                "must be an address alone, such as http://127.0.0.1:8098: a host, with or"
                " without a port, and no user's name or password"
            )
        return value.removesuffix("/")

    @field_validator("whatsapp_phone_number_id")
    @classmethod
    def _digits_alone(cls, value: str | None) -> str | None:
        digits = (value or "").strip()
        if not digits:
            return None
        if not re.fullmatch(r"[0-9]{1,32}", digits):
            raise ValueError("must be the number's id at Meta: 1 to 32 digits, and nothing else")
        return digits

    @field_validator("channels_answer_for")
    @classmethod
    def _a_name_on_one_line(cls, value: str | None) -> str | None:
        name = (value or "").strip()
        if not name:
            return None
        if len(name) > ANSWERS_FOR_AT_MOST or not name.isprintable():
            raise ValueError(
                f"must be a name of at most {ANSWERS_FOR_AT_MOST} characters, on one line,"
                " with no line break, tab, no-break space or other character that isn't"
                " a printable one"
            )
        return name

    @field_validator("valkey_url")
    @classmethod
    def _is_valkey(cls, value: SecretStr) -> SecretStr:
        schemes = ("valkey://", "valkeys://", "redis://", "rediss://")
        if not value.get_secret_value().startswith(schemes):
            raise ValueError("must start with valkey:// (or valkeys://, for TLS)")
        return value
