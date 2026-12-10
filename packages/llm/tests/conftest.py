"""Shared fixtures: recorded exchanges with real servers, replayed without them.

Each cassette holds one real exchange: the request the adapter sent, and what came
back. By default the tests replay them, and also check that the adapter still sends
exactly the recorded request. They have three homes in `fixtures/`:

- `ollama/`, an Ollama server's. `ACTIO_TEST_OLLAMA_URL=http://127.0.0.1:11434` sends
  the same requests to a real server instead (`make test-live`). The server needs the
  tests' models: granite4:micro, and bge-m3 for the texts embedded. With
  `ACTIO_RECORD_OLLAMA=1` as well, the server's answers become the new cassettes.
- `groq/` and `gemini/`, the cloud providers' OpenAI-compatible layers.
  `ACTIO_TEST_CLOUD=1` sends the same requests to the real servers instead, with the
  keys in `GROQ_API_KEY` and `GEMINI_API_KEY` (`make test-cloud`): a provider without a
  key has its tests skipped. With `ACTIO_RECORD_CLOUD=1` as well, the servers' answers
  become the new cassettes, tidied as they are written, the answer (`tidy_cloud`) and
  the request (`tidy_cloud_request`). Live, the request goes to the server as the
  adapter wrote it, and the adapter reads the answer as the server sent it: only what
  is written down is tidied, so that a loop's next request can send back what a real
  answer gave, such as a thought's signature, which the server would refuse a stand-in
  for.
"""

import json
import os
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx2
import pytest

from actio_llm import Ollama, OpenAICompatible, Timeouts
from actio_llm.openai_compatible import SIGNATURE_STAND_IN

LIVE_URL = os.environ.get("ACTIO_TEST_OLLAMA_URL")
RECORD = os.environ.get("ACTIO_RECORD_OLLAMA") == "1"
CLOUD = os.environ.get("ACTIO_TEST_CLOUD") == "1"
RECORD_CLOUD = os.environ.get("ACTIO_RECORD_CLOUD") == "1"
FIXTURES = Path(__file__).parent / "fixtures"

# `/api/show` also returns the license text, the prompt template and a Modelfile that
# names a path on the recording machine. The adapter reads none of them.
SHOW_KEYS = ("capabilities", "details", "model_info", "thinking")


def tidy(path: str, body: str) -> str:
    """What is saved of a model listing: the fields the adapter reads, and no file paths."""
    if path not in ("/api/show", "/api/tags"):
        return body
    data = json.loads(body)
    if path == "/api/show":
        data = {key: value for key, value in data.items() if key in SHOW_KEYS}
    for entry in [data, *data.get("models", [])]:
        entry.get("details", {}).pop("parent_model", None)
    return json.dumps(data)


type Home = Literal["ollama", "groq", "gemini"]


@dataclass(frozen=True, slots=True)
class Cloud:
    """A cloud provider whose cassettes are kept here."""

    url: str
    """Where its OpenAI-compatible API starts."""
    key_variable: str
    """The environment variable that holds its key, live."""


CLOUDS: dict[Home, Cloud] = {
    "groq": Cloud("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": Cloud("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
}

# What a cloud provider's answer holds that names an account or one request of it, each
# with the fixed stand-in a cassette holds in its place. The cassettes are public.
STAND_INS = {
    # The account's organization, which Groq names in its refusals.
    re.compile(r"\borg_[A-Za-z0-9]+"): "org_00000000000000000000000000",
    # Groq's id of a request, and the id of a chat completion.
    re.compile(r"\breq_[A-Za-z0-9]+"): "req_00000000000000000000000000",
    re.compile(r"\bchatcmpl-[A-Za-z0-9-]+"): "chatcmpl-00000000-0000-0000-0000-000000000000",
}
SIGNATURE = "c2lnbmF0dXJl"
"""What a cassette holds in place of a thought signature: "signature", in base64. The
Gemini API's own are some hundreds of characters, which only it can read."""
SIGNED = re.compile(r'("thought_signature"\s*:\s*)"[^"]*"')
KEPT_HEADERS = ("retry-after",)
"""The headers of a cloud provider's answer that a cassette keeps, besides its type. No
header of the request is kept: one of them is the key."""


def tidy_cloud(path: str, status: int, body: str) -> str:
    """What is saved of a cloud provider's answer: of a list of models, only what the
    client reads, each model's id; of anything else, the body with each id above, and
    each thought signature, replaced by its stand-in."""
    if path.endswith("/models") and status == 200:
        data = json.loads(body)
        return json.dumps({"data": [{"id": entry["id"]} for entry in data["data"]]})
    for pattern, stand_in in STAND_INS.items():
        body = pattern.sub(stand_in, body)
    return SIGNED.sub(rf'\1"{SIGNATURE}"', body)


def tidy_cloud_request(sent: Any) -> Any:
    """What is saved of a request to a cloud provider: as the adapter sent it, with each
    thought signature in it, at any depth, replaced by the cassettes' stand-in, but for
    Google's own stand-in, which stays as the adapter wrote it. A copy: what is sent is
    never changed."""
    if isinstance(sent, dict):
        return {
            name: SIGNATURE
            if name == "thought_signature"
            and isinstance(value, str)
            and value != SIGNATURE_STAND_IN
            else tidy_cloud_request(value)
            for name, value in sent.items()
        }
    if isinstance(sent, list):
        return [tidy_cloud_request(value) for value in sent]
    return sent


class Tape(httpx2.AsyncBaseTransport):
    """Answers one request from a cassette, or passes it to a real server.

    `server` and `folder`, for a test of the tape itself: it asks `server` as it asks a
    real one live, and records its exchange in `folder`.

    `shown`, for an exchange of Ollama's that asks `/api/show` before it, as an
    embedding does: the name of the cassette of that question, which answers it as the
    version's cassette answers the version check, the request it holds checked too, and
    which live passes it to the server, unrecorded. The exchange under test is the one
    after it, recorded and replayed as every other."""

    def __init__(
        self,
        name: str,
        home: Home = "ollama",
        *,
        server: httpx2.AsyncBaseTransport | None = None,
        folder: Path | None = None,
        shown: str | None = None,
    ) -> None:
        self.name = name
        self._home = home
        self._shown = shown
        self._path = (folder or FIXTURES / home) / f"{name}.json"
        live = bool(LIVE_URL) if home == "ollama" else CLOUD
        self._record = RECORD if home == "ollama" else RECORD_CLOUD
        self._server: httpx2.AsyncBaseTransport | None = (
            httpx2.AsyncHTTPTransport() if live else None
        )
        if server is not None:
            self._server, self._record = server, True
        self._exchange: dict[str, Any] | None = None
        self._given: str | None = None
        """The body the adapter was given: the cassette's, or live what the server sent,
        which for a cloud provider isn't what is saved."""

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if self._home == "ollama" and path == "/api/version" and self.name != "version":
            # The adapter's version check, not the exchange under test.
            if self._server is not None:
                return await self._server.handle_async_request(request)
            recorded = json.loads((FIXTURES / "ollama" / "version.json").read_text())
            return httpx2.Response(200, content=recorded["body"].encode())
        if self._shown is not None and path == "/api/show":
            # What the model can do, asked before the exchange under test.
            if self._server is not None:
                return await self._server.handle_async_request(request)
            shown = json.loads((FIXTURES / "ollama" / f"{self._shown}.json").read_text())
            assert json.loads(request.content) == shown["request"], (
                f"the adapter no longer asks what was recorded in {self._shown}.json"
            )
            return httpx2.Response(
                shown["status"],
                headers={"content-type": shown["content_type"]},
                content=shown["body"].encode(),
            )

        sent = json.loads(request.content) if request.content else None
        if self._server is not None:
            response = await self._server.handle_async_request(request)
            body = (await response.aread()).decode()
            await response.aclose()
            self._exchange = {
                "method": request.method,
                "path": path,
                "request": sent if self._home == "ollama" else tidy_cloud_request(sent),
                "status": response.status_code,
                "content_type": response.headers.get("content-type", ""),
            }
            if self._home == "ollama":
                self._exchange["body"] = tidy(path, body) if response.status_code == 200 else body
                self._given = self._exchange["body"]
            else:
                self._exchange["body"] = tidy_cloud(path, response.status_code, body)
                self._given = body
                if kept := {
                    name: response.headers[name]
                    for name in KEPT_HEADERS
                    if name in response.headers
                }:
                    self._exchange["headers"] = kept
            if self._record:
                text = json.dumps(self._exchange, indent=2, ensure_ascii=False)
                self._path.write_text(text + "\n")
        else:
            self._exchange = json.loads(self._path.read_text())
            self._given = self._exchange["body"]
            assert (request.method, path) == (self._exchange["method"], self._exchange["path"])
            assert sent == self._exchange["request"], (
                f"the adapter no longer sends the request recorded in {self._path.name}"
            )
        return httpx2.Response(
            self._exchange["status"],
            headers={"content-type": self._exchange["content_type"]}
            | self._exchange.get("headers", {}),
            content=self._given.encode(),
        )

    async def aclose(self) -> None:
        if self._server is not None:
            await self._server.aclose()

    @property
    def given(self) -> str:
        """The answer the adapter was given, as it was: the cassette's, or live what the
        server sent. Each reading below is of it."""
        assert self._given is not None, "nothing was requested yet"
        return self._given

    @property
    def chunks(self) -> list[dict[str, Any]]:
        """The answer's lines as JSON, parsed here independently of the adapter."""
        return [json.loads(line) for line in self.given.splitlines() if line]

    @property
    def events(self) -> list[dict[str, Any]]:
        """The data of a streamed answer's events as JSON, parsed here independently of
        the adapter: every `data:` line but the `[DONE]` that ends them."""
        lines = self.given.splitlines()
        data = [line.removeprefix("data:").strip() for line in lines if line.startswith("data:")]
        return [json.loads(each) for each in data if each != "[DONE]"]

    @property
    def rest(self) -> str:
        """What a streamed answer holds besides its events: its lines that aren't
        empty and aren't `data:` lines, joined again."""
        lines = self.given.splitlines()
        return "\n".join(line for line in lines if line and not line.startswith("data:"))

    @property
    def body(self) -> Any:
        """The whole answer as JSON, such as a refusal or a list of models."""
        return json.loads(self.given)

    @property
    def saved(self) -> dict[str, Any]:
        """The exchange as the cassette holds it: replayed, as it was recorded, and live,
        as it is written, its request and its answer tidied."""
        assert self._exchange is not None, "nothing was requested yet"
        return self._exchange


type Start = Callable[..., tuple[Ollama, Tape]]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def ollama_with() -> AsyncIterator[Start]:
    """Call with a cassette's name to get an adapter that plays it, and the tape. `shown`
    names the cassette of the `/api/show` asked before it, where one is."""
    clients: list[httpx2.AsyncClient] = []

    def start(
        name: str, *, timeouts: Timeouts | None = None, shown: str | None = None
    ) -> tuple[Ollama, Tape]:
        tape = Tape(name, shown=shown)
        client = httpx2.AsyncClient(base_url=LIVE_URL or "http://ollama.test", transport=tape)
        clients.append(client)
        return Ollama(client, timeouts=timeouts), tape

    yield start
    for client in clients:
        await client.aclose()


type StartCloud = Callable[..., tuple[OpenAICompatible, Tape]]


@pytest.fixture
async def cloud_with() -> AsyncIterator[StartCloud]:
    """Call with a provider's home, `groq` or `gemini`, and a cassette's name, to get an
    adapter that plays it, and the tape. Options go to the adapter.

    - `key` is the key it is sent with, replayed and live alike: for a made-up one.
      Otherwise, live, the provider's own, and without that the test is skipped.
    - `replay_only` says why the exchange is never asked live, such as a limit that was
      reached, which depends on the account's state: its test is skipped there.
    """
    clients: list[httpx2.AsyncClient] = []

    def start(
        home: Home,
        name: str,
        *,
        key: str | None = None,
        replay_only: str | None = None,
        **options: Any,
    ) -> tuple[OpenAICompatible, Tape]:
        cloud = CLOUDS[home]
        if CLOUD and replay_only:
            pytest.skip(f"never asked live: {replay_only}")
        if CLOUD:
            # A provider without a key is skipped whole, its test of a made-up key too.
            if not os.environ.get(cloud.key_variable):
                pytest.skip(f"needs {cloud.key_variable}, the key it is asked with live")
            key = key or os.environ[cloud.key_variable]
        tape = Tape(name, home)
        client = httpx2.AsyncClient(
            base_url=cloud.url,
            headers={"Authorization": f"Bearer {key or 'replayed-without-a-key'}"},
            transport=tape,
        )
        clients.append(client)
        return OpenAICompatible(client, provider=home, **options), tape

    yield start
    for client in clients:
        await client.aclose()


@pytest.fixture
def tidied() -> Callable[[str, int, str], str]:
    """`tidy_cloud`, for a test of its own: a test module can't import this file."""
    return tidy_cloud


@pytest.fixture
def tidied_request() -> Callable[[Any], Any]:
    """`tidy_cloud_request`, for a test of its own."""
    return tidy_cloud_request


type Recording = Callable[..., tuple[OpenAICompatible, Tape]]


@pytest.fixture
async def recording(tmp_path: Path) -> AsyncIterator[Recording]:
    """Call with a provider's home and a handler that plays its server, to get an adapter
    whose tape asks that server as a real one is asked live, and records the exchange in
    a folder of the test's own; and the tape. Options go to the adapter."""
    clients: list[httpx2.AsyncClient] = []

    def start(
        home: Home, server: Callable[[httpx2.Request], httpx2.Response], **options: Any
    ) -> tuple[OpenAICompatible, Tape]:
        tape = Tape("exchange", home, server=httpx2.MockTransport(server), folder=tmp_path)
        client = httpx2.AsyncClient(base_url=CLOUDS[home].url, transport=tape)
        clients.append(client)
        return OpenAICompatible(client, provider=home, **options), tape

    yield start
    for client in clients:
        await client.aclose()


@pytest.fixture
def live_url() -> str:
    """The real server's address; skips the test when none is given."""
    if LIVE_URL is None:
        pytest.skip("needs a real Ollama server: set ACTIO_TEST_OLLAMA_URL (make test-live)")
    return LIVE_URL
