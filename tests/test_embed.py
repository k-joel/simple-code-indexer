import threading
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from conftest import make_settings
from simple_code_indexer import embed
from simple_code_indexer.config import Settings
from simple_code_indexer.errors import EmbedError


def _settings(base_url: str) -> Settings:
    return make_settings(
        Path("/workspace"),
        embed_base_url=base_url,
        embed_model="Qwen3-Embedding-4B-Q6_K",
        embed_dim=2560,
        qdrant_collection="code_index_2560",
    )


def test_unreachable_endpoint_raises_and_marks_not_ok() -> None:
    # Connection refused: fails fast, retries exhausted, still fail-soft-able.
    with pytest.raises(EmbedError):
        embed.embed_texts(_settings("http://localhost:1"), ["anything"])
    assert embed.LAST_OK is False


def test_empty_input_returns_empty() -> None:
    assert embed.embed_texts(_settings("http://localhost:1"), []) == []


def _capture(monkeypatch) -> dict[str, list[str]]:
    captured: dict[str, list[str]] = {}

    def fake_post(settings: Settings, texts: list[str], **_kwargs) -> list[list[float]]:
        captured["texts"] = texts
        return [[0.0] * settings.embed_dim for _ in texts]

    monkeypatch.setattr(embed, "_post_embeddings", fake_post)
    return captured


def test_embed_query_applies_the_query_prefix(monkeypatch) -> None:
    captured = _capture(monkeypatch)
    settings = replace(
        _settings("http://unused"),
        embed_query_prefix="task: code retrieval | query: {query}",
    )

    embed.embed_query(settings, "parse a file")

    assert captured["texts"] == ["task: code retrieval | query: parse a file"]


def test_embed_documents_applies_the_document_prefix(monkeypatch) -> None:
    captured = _capture(monkeypatch)
    settings = replace(
        _settings("http://unused"),
        embed_document_prefix="title: {title} | text: {content}",
    )

    vectors = embed.embed_documents(settings, ["alpha", "beta"], title="src/a.py")

    assert len(vectors) == 2
    assert captured["texts"] == [
        "title: src/a.py | text: alpha",
        "title: src/a.py | text: beta",
    ]


def test_embed_documents_uses_none_without_a_title(monkeypatch) -> None:
    captured = _capture(monkeypatch)
    settings = replace(
        _settings("http://unused"),
        embed_document_prefix="title: {title} | text: {content}",
    )

    embed.embed_documents(settings, ["alpha"])

    assert captured["texts"] == ["title: none | text: alpha"]


def test_no_prompt_leaves_texts_unchanged(monkeypatch) -> None:
    captured = _capture(monkeypatch)

    embed.embed_documents(_settings("http://unused"), ["alpha"], title="src/a.py")

    assert captured["texts"] == ["alpha"]


def test_embed_texts_splits_requests_into_batches(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_post(settings: Settings, texts: list[str], **_kwargs) -> list[list[float]]:
        calls.append(list(texts))
        return [[0.0] * settings.embed_dim for _ in texts]

    monkeypatch.setattr(embed, "_post_embeddings", fake_post)
    settings = _settings("http://unused")

    vectors = embed.embed_texts(settings, [f"text-{i}" for i in range(40)])

    assert [len(call) for call in calls] == [16, 16, 8]
    assert len(vectors) == 40
    assert calls[0][0] == "text-0"
    assert calls[-1][-1] == "text-39"


def test_post_embeddings_rewrites_loopback_to_ipv4(monkeypatch) -> None:
    urls: list[str] = []

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"data": [{"index": 0, "embedding": [0.0] * 2560}]}

    def fake_post(url: str, **kwargs) -> Response:
        urls.append(url)
        return Response()

    monkeypatch.setattr(embed.httpx, "post", fake_post)

    vectors = embed._post_embeddings(_settings("http://localhost:8080"), ["alpha"])

    assert urls == ["http://127.0.0.1:8080/v1/embeddings"]
    assert len(vectors) == 1


def test_retry_uses_jittered_backoff_and_marks_not_ok(monkeypatch) -> None:
    delays: list[float] = []
    attempts = 0

    def failing_post(url: str, **kwargs) -> None:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(embed.httpx, "post", failing_post)
    monkeypatch.setattr(embed, "_sleep", delays.append)
    monkeypatch.setattr(embed, "LAST_OK", None)

    with pytest.raises(EmbedError):
        embed._post_embeddings(_settings("http://localhost:8080"), ["alpha"])

    assert attempts == embed._ATTEMPTS
    assert len(delays) == embed._ATTEMPTS - 1
    for attempt, delay in enumerate(delays):
        ceiling = min(embed._BACKOFF_CAP_S, embed._BACKOFF_BASE_S * 2**attempt)
        assert 0.0 <= delay <= ceiling
    assert embed.LAST_OK is False


def test_stop_event_aborts_before_the_first_attempt(monkeypatch) -> None:
    attempts = 0

    def failing_post(url: str, **kwargs) -> None:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(embed.httpx, "post", failing_post)
    stop = threading.Event()
    stop.set()

    with pytest.raises(EmbedError):
        embed.embed_texts(
            _settings("http://localhost:8080"), ["alpha"], stop_event=stop
        )

    assert attempts == 0


def test_stop_event_interrupts_the_retry_backoff(monkeypatch) -> None:
    attempts = 0
    stop = threading.Event()

    def failing_post(url: str, **kwargs) -> None:
        nonlocal attempts
        attempts += 1
        stop.set()
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(embed.httpx, "post", failing_post)

    with pytest.raises(EmbedError):
        embed.embed_texts(
            _settings("http://localhost:8080"), ["alpha"], stop_event=stop
        )

    assert attempts == 1


def test_post_embeddings_caps_in_flight_requests(monkeypatch) -> None:
    lock = threading.Lock()
    release = threading.Event()
    active = 0
    peak = 0
    started = 0

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"data": [{"index": 0, "embedding": [0.0] * 2560}]}

    def fake_post(url: str, **kwargs) -> Response:
        nonlocal active, peak, started
        with lock:
            active += 1
            started += 1
            peak = max(peak, active)
            if started >= embed._MAX_INFLIGHT:
                release.set()
        release.wait(timeout=2.0)
        with lock:
            active -= 1
        return Response()

    monkeypatch.setattr(embed.httpx, "post", fake_post)
    results: list[list[list[float]]] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            results.append(
                embed._post_embeddings(_settings("http://localhost:8080"), ["alpha"])
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertions
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)

    assert not errors
    assert len(results) == 4
    assert peak == embed._MAX_INFLIGHT


def test_split_for_limit_prefers_lines_and_covers_text() -> None:
    text = "\n".join(f"line {i:04d} " + "x" * 80 for i in range(60))
    pieces = embed._split_for_limit(text)
    assert len(pieces) > 1
    assert "".join(pieces) == text
    assert all(len(p) <= embed._SAFE_CHARS for p in pieces)


def test_split_for_limit_plain_text() -> None:
    text = "y" * (embed._SAFE_CHARS * 2 + 100)
    pieces = embed._split_for_limit(text)
    assert "".join(pieces) == text
    assert all(len(p) <= embed._SAFE_CHARS for p in pieces)


def test_real_endpoint_returns_configured_dim(live_embed_settings) -> None:
    """Live (F-22): dim/model come from load_settings(), not a hardcoded 2560."""
    settings = live_embed_settings
    vectors = embed.embed_texts(settings, ["alpha", "beta"])
    assert len(vectors) == 2
    assert all(len(v) == settings.embed_dim for v in vectors)
    assert embed.LAST_OK is True


def test_real_endpoint_splits_oversized_text(live_embed_settings) -> None:
    """A >512-token text still yields exactly one configured-dim vector."""
    settings = live_embed_settings
    long_text = "def handler(request):\n    return request.value\n" * 80
    assert len(long_text) > embed._SAFE_CHARS
    vectors = embed.embed_texts(settings, [long_text])
    assert len(vectors) == 1
    assert len(vectors[0]) == settings.embed_dim
