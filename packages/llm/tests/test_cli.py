"""The `actio-llm` command, run against a stand-in for the Ollama server."""

import json
from typing import Any

import httpx2
import pytest

from actio_llm import cli

TAGS = {
    "models": [
        {
            "name": "qwen3.5:4b",
            "size": 3_970_000_000,
            "details": {"parameter_size": "4.7B", "quantization_level": "Q4_K_M"},
        }
    ]
}
SHOW = {
    "capabilities": ["completion", "tools", "thinking"],
    "model_info": {"qwen35.context_length": 262_144},
}
ANSWER = [
    {"message": {"role": "assistant", "content": "", "thinking": "Let me think."}},
    {"message": {"role": "assistant", "content": "Mer"}},
    {"message": {"role": "assistant", "content": "haba!"}},
    {
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 12,
        "prompt_eval_cached_count": 4,
        "eval_count": 9,
        "eval_duration": 300_000_000,
        "load_duration": 1_500_000_000,
    },
]


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Point the CLI at a stand-in server; returns the chat requests it receives."""
    chats: list[dict[str, Any]] = []

    def route(request: httpx2.Request) -> httpx2.Response:
        match request.url.path:
            case "/api/version":
                return httpx2.Response(200, json={"version": "0.40.16"})
            case "/api/tags":
                return httpx2.Response(200, json=TAGS)
            case "/api/show":
                return httpx2.Response(200, json=SHOW)
            case _:
                chats.append(json.loads(request.content))
                body = "".join(json.dumps(chunk) + "\n" for chunk in ANSWER)
                return httpx2.Response(200, content=body.encode())

    monkeypatch.setattr(
        cli,
        "make_client",
        lambda url: httpx2.AsyncClient(base_url=url, transport=httpx2.MockTransport(route)),
    )
    return chats


@pytest.mark.usefixtures("server")
def test_models_lists_each_model_with_what_it_can_do(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["models"])

    assert capsys.readouterr().out == (
        "qwen3.5:4b  4.0 GB  4.7B Q4_K_M  context up to 262,144  [completion, thinking, tools]\n"
    )


def test_chat_streams_the_reasoning_then_the_answer_then_the_statistics(
    server: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(
        ["chat", "qwen3.5:4b", "Selam", "--system", "Be brief.", "--context", "8192", "--think"]
    )

    captured = capsys.readouterr()
    assert captured.out == "Let me think.\n\nMerhaba!\n"
    assert captured.err == (
        "[stop] · prompt 12 tokens (4 from cache) · answer 9 tokens"
        " · 30.0 tokens/s · model load 1.5 s\n"
    )
    [sent] = server
    assert sent["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Selam"},
    ]
    assert sent["options"] == {"num_ctx": 8192, "num_predict": 8192}
    assert sent["think"] is True


def test_chat_leaves_the_models_defaults_alone(server: list[dict[str, Any]]) -> None:
    cli.main(["chat", "qwen3.5:4b", "Selam"])

    [sent] = server
    assert sent["options"] == {"num_predict": 4096}  # only the answer's safety limit
    assert "think" not in sent


def test_a_failure_is_one_line_and_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    monkeypatch.setattr(
        cli,
        "make_client",
        lambda url: httpx2.AsyncClient(base_url=url, transport=httpx2.MockTransport(refuse)),
    )
    with pytest.raises(SystemExit) as stopped:
        cli.main(["chat", "qwen3.5:4b", "Selam"])

    assert stopped.value.code == 1
    assert capsys.readouterr().err.startswith("actio-llm: can't reach Ollama")


def test_the_server_address_comes_from_the_flag_or_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    urls: list[str] = []

    def record(url: str) -> httpx2.AsyncClient:
        urls.append(url)
        return httpx2.AsyncClient(
            base_url=url,
            transport=httpx2.MockTransport(lambda _request: httpx2.Response(200, json=TAGS | SHOW)),
        )

    monkeypatch.setattr(cli, "make_client", record)
    monkeypatch.delenv("ACTIO_OLLAMA_URL", raising=False)
    cli.main(["models"])
    monkeypatch.setenv("ACTIO_OLLAMA_URL", "http://gpu-box:11434")
    cli.main(["models"])
    cli.main(["--url", "http://other:11434", "models"])

    assert urls == ["http://127.0.0.1:11434", "http://gpu-box:11434", "http://other:11434"]


def test_a_context_window_below_one_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(["chat", "m", "hi", "--context", "0"])

    assert stopped.value.code == 2
    assert "must be at least 1" in capsys.readouterr().err


EMBEDDER = {"capabilities": ["embedding"], "model_info": {"bert.context_length": 8192}}


@pytest.fixture
def embedding(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Point the CLI at a stand-in server whose model embeds, and answers up to three
    texts with vectors in this order: the first, one at right angles to it, and one at a
    cosine of 0.36 to it. It counts 1,234 tokens, but for a text that says `uncounted`.
    Returns the requests to embed it receives."""
    asked: list[dict[str, Any]] = []

    def route(request: httpx2.Request) -> httpx2.Response:
        match request.url.path:
            case "/api/version":
                return httpx2.Response(200, json={"version": "0.40.16"})
            case "/api/show":
                return httpx2.Response(200, json=EMBEDDER)
            case _:
                asked.append(json.loads(request.content))
                texts = asked[-1]["input"]
                answer: dict[str, Any] = {
                    "embeddings": [[3.0, 0.0, 4.0], [0.0, 5.0, 0.0], [0.6, 0.8, 0.0]][: len(texts)]
                }
                if "uncounted" not in texts:
                    answer["prompt_eval_count"] = 1234
                return httpx2.Response(200, json=answer)

    monkeypatch.setattr(
        cli,
        "make_client",
        lambda url: httpx2.AsyncClient(base_url=url, transport=httpx2.MockTransport(route)),
    )
    return asked


def test_embed_says_each_vectors_length_and_how_near_it_is_to_the_first(
    embedding: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["embed", "bge-m3", "Velora", "Cycles", "opens"])

    assert capsys.readouterr().out == (
        "text 1: 3 numbers\n"
        "text 2: 3 numbers, cosine to text 1: 0.000\n"
        "text 3: 3 numbers, cosine to text 1: 0.360\n"
        "the server counted 1,234 tokens\n"
    )
    [sent] = embedding
    assert (sent["model"], sent["input"]) == ("bge-m3", ["Velora", "Cycles", "opens"])


@pytest.mark.usefixtures("embedding")
def test_embed_one_text_says_its_length_alone(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["embed", "bge-m3", "Velora"])

    assert capsys.readouterr().out == "text 1: 3 numbers\nthe server counted 1,234 tokens\n"


@pytest.mark.usefixtures("embedding")
def test_embed_says_so_when_the_server_counted_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli.main(["embed", "bge-m3", "uncounted"])

    assert capsys.readouterr().out == "text 1: 3 numbers\ntoken count not reported\n"


def test_embed_with_a_model_that_cant_is_one_line_and_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def route(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.40.16"})
        return httpx2.Response(200, json=SHOW)  # a chat model's: no `embedding`

    monkeypatch.setattr(
        cli,
        "make_client",
        lambda url: httpx2.AsyncClient(base_url=url, transport=httpx2.MockTransport(route)),
    )
    with pytest.raises(SystemExit) as stopped:
        cli.main(["embed", "qwen3.5:4b", "Selam"])

    assert stopped.value.code == 1
    assert capsys.readouterr().err == (
        "actio-llm: model 'qwen3.5:4b' on Ollama can't embed texts: it has no `embedding`"
        " among its capabilities\n"
    )


@pytest.mark.usefixtures("embedding")
def test_a_text_to_embed_that_says_nothing_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(["embed", "bge-m3", "Velora", "  "])

    assert stopped.value.code == 2
    assert "a text to embed must say something" in capsys.readouterr().err
