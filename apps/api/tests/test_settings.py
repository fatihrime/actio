import re
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from actio.core import alive
from actio.core.rate_limit import Rate
from actio.core.settings import Settings

DATABASE = "postgresql://actio:s3cret-db@db.internal:5432/actio"
VALKEY = "valkey://:s3cret-kv@kv.internal:6379/0"


@pytest.fixture
def stores(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two required settings, as the environment would give them."""
    monkeypatch.setenv("ACTIO_DATABASE_URL", DATABASE)
    monkeypatch.setenv("ACTIO_VALKEY_URL", VALKEY)


@pytest.mark.usefixtures("stores")
def test_defaults_listen_on_localhost_only() -> None:
    settings = Settings()

    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.forwarded_allow_ips == "127.0.0.1"


@pytest.mark.usefixtures("stores")
def test_reads_actio_prefixed_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIO_PORT", "9000")
    monkeypatch.setenv("ACTIO_LOG_LEVEL", "debug")

    settings = Settings()

    assert settings.port == 9000
    assert settings.log_level == "debug"
    assert settings.database_url.get_secret_value() == DATABASE
    assert settings.valkey_url.get_secret_value() == VALKEY


@pytest.mark.usefixtures("stores")
def test_never_reads_dotenv_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("ACTIO_PORT=9999\n")
    monkeypatch.chdir(tmp_path)

    assert Settings().port == 8000


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize("port", [0, 65536])
def test_rejects_out_of_range_ports(port: int) -> None:
    with pytest.raises(ValidationError):
        Settings(port=port)


def test_the_database_and_valkey_are_required() -> None:
    """A process without them fails at startup, with the names of what is missing."""
    with pytest.raises(ValidationError) as failure:
        Settings()

    missing = {error["loc"][0] for error in failure.value.errors()}
    assert missing == {"database_url", "valkey_url"}


@pytest.mark.usefixtures("stores")
def test_passwords_never_show_when_settings_are_printed() -> None:
    settings = Settings()

    shown = f"{settings!r} {settings} {settings.model_dump()} {settings.model_dump_json()}"
    assert "s3cret" not in shown


@pytest.mark.usefixtures("stores")
def test_the_public_address_defaults_to_the_local_stack() -> None:
    assert Settings().public_url == "http://localhost:8080"


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("https://chat.example.com", "https://chat.example.com"),
        ("https://chat.example.com/", "https://chat.example.com"),  # as browsers write an origin
        ("http://192.168.1.20:8080", "http://192.168.1.20:8080"),
    ],
)
def test_the_public_address_is_kept_as_an_origin(given: str, kept: str) -> None:
    assert Settings(public_url=given).public_url == kept


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize(
    "given", ["chat.example.com", "ftp://chat.example.com", "https://chat.example.com/app", ""]
)
def test_a_public_address_that_is_not_an_origin_is_refused(given: str) -> None:
    with pytest.raises(ValidationError, match="public_url"):
        Settings(public_url=given)


@pytest.mark.parametrize(
    ("field", "url"),
    [
        ("database_url", "mysql://root@localhost/actio"),
        ("database_url", "localhost:5432"),
        ("valkey_url", "http://localhost:6379"),
    ],
)
def test_rejects_urls_for_other_kinds_of_server(field: str, url: str) -> None:
    database = SecretStr(url if field == "database_url" else DATABASE)
    valkey = SecretStr(url if field == "valkey_url" else VALKEY)
    with pytest.raises(ValidationError, match=field) as failure:
        Settings(database_url=database, valkey_url=valkey)

    assert url not in str(failure.value)  # a rejected URL may hold a password too


@pytest.mark.usefixtures("stores")
def test_models_are_listed_in_the_repositorys_file_and_run_on_this_machines_ollama() -> None:
    settings = Settings()

    assert settings.models_file == Path("config/models.toml")
    assert settings.ollama_url == "http://127.0.0.1:11434"


@pytest.mark.usefixtures("stores")
def test_the_models_file_and_ollama_can_be_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIO_MODELS_FILE", "/app/config/models.toml")
    monkeypatch.setenv("ACTIO_OLLAMA_URL", "http://host.docker.internal:11434")

    settings = Settings()

    assert settings.models_file == Path("/app/config/models.toml")
    assert settings.ollama_url == "http://host.docker.internal:11434"


@pytest.mark.usefixtures("stores")
def test_prices_and_plans_are_in_the_file_beside_the_models_unless_told_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Settings().plans_file == Path("config/plans.toml")

    monkeypatch.setenv("ACTIO_PLANS_FILE", "/app/config/plans.toml")
    assert Settings().plans_file == Path("/app/config/plans.toml")


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize(
    "url", ["127.0.0.1:11434", "ollama", "ftp://ollama:11434", "http://ollama:11434/api", ""]
)
def test_ollamas_address_is_a_server_not_a_path_on_one(url: str) -> None:
    with pytest.raises(ValidationError, match="ollama_url"):
        Settings(ollama_url=url)


@pytest.mark.usefixtures("stores")
def test_there_is_no_web_search_unless_the_settings_say_where_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`compose.yaml` tells the API where its SearXNG is, and `make dev` where the port
    that publishes it is (ADR 0070)."""
    monkeypatch.delenv("ACTIO_SEARXNG_URL", raising=False)  # a developer's shell may say it
    assert Settings().searxng_url is None

    monkeypatch.setenv("ACTIO_SEARXNG_URL", "http://searxng:8080")

    assert Settings().searxng_url == "http://searxng:8080"


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize(
    "url", ["searxng:8080", "searxng", "ftp://searxng:8080", "http://searxng:8080/search", ""]
)
def test_the_web_searchs_address_is_a_server_not_a_path_on_one(url: str) -> None:
    with pytest.raises(ValidationError, match="searxng_url"):
        Settings(searxng_url=url)


@pytest.mark.usefixtures("stores")
def test_the_channels_answer_for_nobody_named_unless_the_settings_name_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name as it stands in a sentence, without the white space around it; empty, or
    blank, is nobody (ADR 0081)."""
    monkeypatch.delenv("ACTIO_CHANNELS_ANSWER_FOR", raising=False)  # a shell may say it
    assert Settings().channels_answer_for is None

    monkeypatch.setenv("ACTIO_CHANNELS_ANSWER_FOR", "  Velora Cycles ")
    assert Settings().channels_answer_for == "Velora Cycles"

    for blank in ("", "  "):
        monkeypatch.setenv("ACTIO_CHANNELS_ANSWER_FOR", blank)
        assert Settings().channels_answer_for is None
    assert Settings(channels_answer_for="x" * 80).channels_answer_for == "x" * 80


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize(
    "name",
    ["x" * 81, "Velora\nCycles", "Velora\tCycles", "Velora\x00", "Velora\u00a0Cycles"],
    ids=["81 characters", "a line break", "a tab", "a control character", "a no-break space"],
)
def test_a_name_too_long_or_not_on_one_printable_line_stops_the_process_at_startup(
    name: str,
) -> None:
    with pytest.raises(ValidationError, match="channels_answer_for") as failure:
        Settings(channels_answer_for=name)

    assert [error["loc"] for error in failure.value.errors()] == [("channels_answer_for",)]
    assert "must be a name of at most 80 characters, on one line" in str(failure.value)


def test_whom_the_channels_answer_for_is_given_to_the_api_alone_from_env() -> None:
    """By its bare name, passed on from .env when it is set there, as the rate limits are,
    and to no other service; and .env.example shows it quoted, as a name of several words
    has to be for `scripts/with-dev-env.sh`, which reads .env with the shell."""
    root = Path(__file__).resolve().parents[3]
    compose, example = (root / "compose.yaml").read_text(), (root / ".env.example").read_text()
    services = compose.partition("\nservices:\n")[2].partition("\nnetworks:\n")[0]
    blocks = re.split(r"^  ([a-z][a-z0-9_-]*):\n", services, flags=re.M)[1:]
    given = {
        name
        for name, block in zip(blocks[::2], blocks[1::2], strict=True)
        if "ACTIO_CHANNELS_ANSWER_FOR" in block
    }

    assert given == {"api"}
    assert re.findall(r"^ *ACTIO_CHANNELS_ANSWER_FOR:.*$", compose, re.M) == [
        "      ACTIO_CHANNELS_ANSWER_FOR:"
    ]
    assert '\n# ACTIO_CHANNELS_ANSWER_FOR="Velora Cycles"\n' in example


WHATSAPP = {
    "whatsapp_access_token": "ACTIO_WHATSAPP_ACCESS_TOKEN",
    "whatsapp_phone_number_id": "ACTIO_WHATSAPP_PHONE_NUMBER_ID",
    "whatsapp_app_secret": "ACTIO_WHATSAPP_APP_SECRET",
    "whatsapp_verify_token": "ACTIO_WHATSAPP_VERIFY_TOKEN",
}
"""The WhatsApp number's four settings, by the variable each is read from."""

SECRETS = ("whatsapp_access_token", "whatsapp_app_secret", "whatsapp_verify_token")


@pytest.mark.usefixtures("stores")
def test_the_whatsapp_numbers_four_settings_are_read_from_their_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unset, none is set (ADR 0083); each is read from its own variable, the three
    secrets as secrets, which never show when settings are printed, and the number's id,
    which is none, as it is, without the white space around it."""
    for variable in WHATSAPP.values():
        monkeypatch.delenv(variable, raising=False)  # a shell may say them
    assert [getattr(Settings(), name) for name in WHATSAPP] == [None] * 4

    for name in SECRETS:
        monkeypatch.setenv(WHATSAPP[name], f"s3cret-{name}")
    monkeypatch.setenv(WHATSAPP["whatsapp_phone_number_id"], " 106540352242922\n")
    settings = Settings()

    assert [getattr(settings, name).get_secret_value() for name in SECRETS] == [
        f"s3cret-{name}" for name in SECRETS
    ]
    assert settings.whatsapp_phone_number_id == "106540352242922"
    shown = f"{settings!r} {settings} {settings.model_dump()} {settings.model_dump_json()}"
    assert "s3cret" not in shown


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize("blank", ["", "  ", "\t\n"], ids=["empty", "spaces", "a tab and a line"])
def test_a_whatsapp_setting_that_is_empty_or_blank_is_unset(
    monkeypatch: pytest.MonkeyPatch, blank: str
) -> None:
    """As `compose.yaml` passes each on where `.env` doesn't set it: the channel is then
    off, and the API starts."""
    for variable in WHATSAPP.values():
        monkeypatch.setenv(variable, blank)

    settings = Settings()

    assert [getattr(settings, name) for name in WHATSAPP] == [None] * 4
    assert Settings(whatsapp_app_secret=SecretStr(blank)).whatsapp_app_secret is None


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize(
    "number",
    ["+15550783881", "1065-4035", "10654035224292a", "١٠٦٥", "1" * 33],
    ids=["a phone number", "a hyphen", "a letter", "other digits", "33 digits"],
)
def test_a_whatsapp_numbers_id_that_isnt_digits_alone_stops_the_process_at_startup(
    number: str,
) -> None:
    """It goes into the address messages are sent to: 1 to 32 digits, and nothing else,
    refused in one sentence that names the setting."""
    with pytest.raises(ValidationError, match="whatsapp_phone_number_id") as failure:
        Settings(whatsapp_phone_number_id=number)

    assert [error["loc"] for error in failure.value.errors()] == [("whatsapp_phone_number_id",)]
    assert "must be the number's id at Meta: 1 to 32 digits, and nothing else" in str(failure.value)
    assert Settings(whatsapp_phone_number_id="1" * 32).whatsapp_phone_number_id == "1" * 32


@pytest.mark.usefixtures("stores")
def test_the_whatsapp_numbers_texts_go_to_meta_unless_the_settings_name_another_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unset, empty or blank, as `compose.yaml` passes it on where `.env` doesn't set it,
    there is none, and the client asks Meta (ADR 0083, revision "the Graph API's address is
    a setting"). Set, an address alone, with or without a port, without its last `/`."""
    monkeypatch.delenv("ACTIO_WHATSAPP_API_URL", raising=False)  # a shell may say it
    assert Settings().whatsapp_api_url is None

    for blank in ("", "  ", "\t\n"):
        monkeypatch.setenv("ACTIO_WHATSAPP_API_URL", blank)
        assert Settings().whatsapp_api_url is None
    for given, kept in [
        ("https://stand-in.example", "https://stand-in.example"),
        ("http://host.docker.internal:8098", "http://host.docker.internal:8098"),
        ("http://127.0.0.1:8098/", "http://127.0.0.1:8098"),
        ("http://[::1]:8098", "http://[::1]:8098"),
    ]:
        monkeypatch.setenv("ACTIO_WHATSAPP_API_URL", given)
        assert Settings().whatsapp_api_url == kept


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8098/v27.0",
        "http://127.0.0.1:8098?to=meta",
        "http://127.0.0.1:8098/?to=meta",
        "http://127.0.0.1:8098#top",
        "http://127.0.0.1 :8098",
        " http://127.0.0.1:8098",
        "ftp://127.0.0.1:8098",
        "127.0.0.1:8098",
        "http://",
        "http://:8098",
        "http://127.0.0.1:8o98",
        "http://127.0.0.1:80980",
        "http://127.0.0.1:0",
        "http://name:password@127.0.0.1:8098",
        "http://name@127.0.0.1:8098",
        "http://[::1:8098",
    ],
    ids=[
        "a path",
        "a query",
        "a query after a slash",
        "a fragment",
        "a space",
        "a space before",
        "another scheme",
        "no scheme",
        "no host",
        "a port and no host",
        "a port that is no number",
        "a port past the last",
        "the port 0",
        "a name and a password",
        "a name",
        "a bracket that never closes",
    ],
)
def test_an_address_in_metas_place_that_isnt_one_alone_stops_the_process_at_startup(
    url: str,
) -> None:
    with pytest.raises(ValidationError, match="whatsapp_api_url") as failure:
        Settings(whatsapp_api_url=url)

    assert [error["loc"] for error in failure.value.errors()] == [("whatsapp_api_url",)]


@pytest.mark.usefixtures("stores")
def test_the_worker_touches_no_file_unless_it_is_told_where(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its health check reads the same variable straight from its environment, without
    the settings, to stay quick to start (`actio.core.alive`)."""
    assert Settings().alive_file is None

    monkeypatch.setenv(alive.VARIABLE, "/run/actio/alive")

    assert alive.VARIABLE == "ACTIO_ALIVE_FILE"
    assert Settings().alive_file == Path("/run/actio/alive")


@pytest.mark.usefixtures("stores")
def test_the_rate_limits_have_defaults() -> None:
    settings = Settings()

    assert str(settings.limit_guests_per_address) == "30/hour"
    assert str(settings.limit_guests_per_channel) == "30/hour"
    assert str(settings.limit_signups_per_address) == "10/hour"
    assert str(settings.limit_logins_per_address) == "30/hour"
    assert str(settings.limit_logins_per_email) == "10/hour"
    assert str(settings.limit_turns_per_user) == "120/hour"
    assert str(settings.limit_warm_ups_per_user) == "120/hour"
    assert str(settings.limit_uploads_per_user) == "60/hour"


def test_every_rate_limit_can_be_set_for_the_container_stack() -> None:
    """compose.yaml passes settings on by name, and .env.example is where people look
    for them. A limit added to the settings must be added to both."""
    root = Path(__file__).resolve().parents[3]
    compose, example = (root / "compose.yaml").read_text(), (root / ".env.example").read_text()
    limits = [name for name in Settings.model_fields if name.startswith("limit_")]

    assert len(limits) == 8
    for name in limits:
        default = Settings.model_fields[name].default
        assert f"ACTIO_{name.upper()}:" in compose
        assert f"# ACTIO_{name.upper()}={default}\n" in example  # with its real default


@pytest.mark.usefixtures("stores")
def test_a_rate_limit_is_read_from_the_environment_as_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIO_LIMIT_GUESTS_PER_ADDRESS", "3/day")

    settings = Settings()

    assert settings.limit_guests_per_address == Rate(count=3, period_ms=86_400_000)
    assert settings.limit_guests_per_address.interval_ms == 8 * 3_600_000


@pytest.mark.usefixtures("stores")
def test_a_channels_new_guests_have_a_variable_of_their_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIO_LIMIT_GUESTS_PER_ADDRESS", "3/day")
    monkeypatch.setenv("ACTIO_LIMIT_GUESTS_PER_CHANNEL", "20/day")

    settings = Settings()

    assert str(settings.limit_guests_per_address) == "3/day"
    assert str(settings.limit_guests_per_channel) == "20/day"


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize("written", ["lots", "0/hour", "30 per hour", "30/fortnight", ""])
def test_a_rate_limit_written_wrongly_stops_the_process_at_startup(
    monkeypatch: pytest.MonkeyPatch, written: str
) -> None:
    monkeypatch.setenv("ACTIO_LIMIT_LOGINS_PER_EMAIL", written)

    with pytest.raises(ValidationError, match="must look like 30/hour") as failure:
        Settings()

    assert [error["loc"] for error in failure.value.errors()] == [("limit_logins_per_email",)]


@pytest.mark.usefixtures("stores")
def test_valkey_keys_start_with_a_prefix_that_can_be_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Settings().valkey_prefix == "actio"

    monkeypatch.setenv("ACTIO_VALKEY_PREFIX", "actio-staging")
    assert Settings().valkey_prefix == "actio-staging"


@pytest.mark.usefixtures("stores")
@pytest.mark.parametrize("prefix", ["", "Actio", "two words", "a:b", "{tag}", "x" * 33])
def test_a_prefix_that_would_make_odd_keys_is_refused(prefix: str) -> None:
    with pytest.raises(ValidationError, match="valkey_prefix"):
        Settings(valkey_prefix=prefix)
