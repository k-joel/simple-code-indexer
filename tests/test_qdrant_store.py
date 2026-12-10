import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from conftest import make_settings
from simple_code_indexer import qdrant_store
from simple_code_indexer.config import Settings
from simple_code_indexer.errors import QdrantUnavailable
from simple_code_indexer.models import Chunk

QDRANT_URL = "http://localhost:6333"


def _settings() -> Settings:
    return make_settings(
        Path("/workspace"),
        embed_base_url="http://localhost:8080",
        embed_model="Qwen3-Embedding-4B-Q6_K",
        embed_dim=2560,
        qdrant_collection="code_index_2560",
    )


def test_point_id_is_stable_and_index_sensitive() -> None:
    a = qdrant_store.point_id("src/foo.cpp", 0)
    b = qdrant_store.point_id("src/foo.cpp", 0)
    c = qdrant_store.point_id("src/foo.cpp", 1)
    d = qdrant_store.point_id("src/bar.cpp", 0)
    assert a == b
    assert len({a, c, d}) == 3
    assert a.version == 5  # uuid5, fixed namespace
    assert a != c and a != d


def _collection_info(size: int, distance: str = "Cosine") -> SimpleNamespace:
    return SimpleNamespace(
        config=SimpleNamespace(
            params=SimpleNamespace(
                vectors=SimpleNamespace(size=size, distance=distance)
            )
        )
    )


class _FakeClient:
    """Stands in for QdrantClient so collection-cache behaviour needs no server."""

    def __init__(self) -> None:
        self.created: list[str] = []
        self.attempts = 0
        self.vector_size = 2560
        self.payload_indexes: list[str] = []

    def collection_exists(self, name: str) -> bool:
        return False

    def create_collection(self, name: str, vectors_config: object = None) -> None:
        self.attempts += 1
        self.created.append(name)
        time.sleep(0.05)  # open the check-then-create window for the race test

    def create_payload_index(
        self,
        name: str,
        *,
        field_name: str = "",
        field_schema: object = None,
        wait: bool = True,
    ) -> None:
        self.payload_indexes.append(field_name)

    def get_collection(self, name: str) -> SimpleNamespace:
        return _collection_info(self.vector_size)


class _ExistingClient(_FakeClient):
    """A collection that already exists before this process touches it."""

    def __init__(self, vector_size: int = 2560) -> None:
        super().__init__()
        self.vector_size = vector_size

    def collection_exists(self, name: str) -> bool:
        return True


def test_ensure_collection_is_keyed_by_url_and_collection(monkeypatch) -> None:
    client = _FakeClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())
    first = _settings()
    second = replace(first, qdrant_collection="code_index_other_2560")

    qdrant_store.ensure_collection(first)
    qdrant_store.ensure_collection(second)
    qdrant_store.ensure_collection(first)  # cached: no third create

    assert client.created == [first.qdrant_collection, second.qdrant_collection]


def test_ensure_collection_indexes_the_path_payload(monkeypatch) -> None:
    """ISS-005: per-file vector cleanup filters on `path`, so it must be indexed."""
    client = _FakeClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    qdrant_store.ensure_collection(_settings())
    qdrant_store.ensure_collection(_settings())  # cached: indexed once

    assert client.payload_indexes == ["path"]


def test_a_payload_index_failure_does_not_block_the_collection(monkeypatch) -> None:
    class _NoIndexClient(_FakeClient):
        def create_payload_index(self, name: str, **kwargs: object) -> None:
            raise RuntimeError("server too old for payload indexes")

    client = _NoIndexClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    qdrant_store.ensure_collection(_settings())  # fail-soft, indexing continues

    assert qdrant_store.LAST_OK is True


class _RaceClient(_FakeClient):
    """An observer that checks first and loses the create race (Qdrant 409)."""

    def __init__(self) -> None:
        super().__init__()
        self.exists = False

    def collection_exists(self, name: str) -> bool:
        return self.exists

    def create_collection(self, name: str, vectors_config: object = None) -> None:
        self.attempts += 1
        self.exists = True  # the other writer won
        raise RuntimeError("409 Conflict: collection already exists")


def test_ensure_collection_tolerates_a_concurrent_create(monkeypatch) -> None:
    client = _RaceClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    qdrant_store.ensure_collection(_settings())  # must not raise

    assert qdrant_store.LAST_OK is True
    qdrant_store.ensure_collection(_settings())
    assert client.attempts == 1  # now cached, not retried


def test_validate_collection_never_creates(monkeypatch) -> None:
    client = _FakeClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    with pytest.raises(QdrantUnavailable, match="does not exist"):
        qdrant_store.validate_collection(_settings())

    assert client.created == []
    assert client.attempts == 0


def test_validate_collection_accepts_and_caches_an_existing_collection(
    monkeypatch,
) -> None:
    client = _ExistingClient(vector_size=2560)
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    qdrant_store.validate_collection(_settings())
    qdrant_store.validate_collection(_settings())
    assert qdrant_store.LAST_OK is True


class _SearchClient(_ExistingClient):
    def query_points(
        self,
        name: str,
        *,
        query: list[float],
        limit: int,
        with_payload: bool,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            points=[
                SimpleNamespace(
                    payload={"path": "src/a.cpp", "chunk_index": 0}, score=0.9
                ),
                SimpleNamespace(payload={}, score=0.5),
            ]
        )


def test_readonly_search_validates_without_creating(monkeypatch) -> None:
    client = _SearchClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    hits = qdrant_store.search_readonly(_settings(), [0.0] * 2560, 5)

    assert [(hit.path, hit.chunk_index) for hit in hits] == [("src/a.cpp", 0)]
    assert client.created == []
    assert qdrant_store.LAST_OK is True


def test_readonly_search_never_creates_a_missing_collection(monkeypatch) -> None:
    client = _FakeClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    with pytest.raises(QdrantUnavailable, match="does not exist"):
        qdrant_store.search_readonly(_settings(), [0.0] * 2560, 5)

    assert client.created == []
    assert client.attempts == 0


def test_existing_collection_with_matching_size_is_accepted(monkeypatch) -> None:
    client = _ExistingClient(vector_size=2560)
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    qdrant_store.ensure_collection(_settings())

    assert qdrant_store.LAST_OK is True
    assert client.created == []  # existing collection is reused, not recreated


def test_existing_collection_with_wrong_vector_size_is_rejected(monkeypatch) -> None:
    client = _ExistingClient(vector_size=1024)
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    with pytest.raises(QdrantUnavailable, match="1024"):
        qdrant_store.ensure_collection(_settings())

    assert qdrant_store.LAST_OK is False
    assert client.created == []


def test_concurrent_first_use_creates_the_collection_once(monkeypatch) -> None:
    client = _FakeClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())
    settings = _settings()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: qdrant_store.ensure_collection(settings), range(8)))

    assert client.created == [settings.qdrant_collection]


def test_unreachable_qdrant_raises_and_marks_not_ok() -> None:
    unreachable = replace(_settings(), qdrant_url="http://localhost:1")
    with pytest.raises(QdrantUnavailable):
        qdrant_store.ensure_collection(unreachable)
    assert qdrant_store.LAST_OK is False


class _UpsertClient(_ExistingClient):
    def __init__(self) -> None:
        super().__init__()
        self.points: list[Any] = []
        self.deleted_collections: list[str] = []

    def upsert(self, collection: str, points: list, wait: bool) -> None:
        # Real Qdrant upsert replaces by point ID; mirror that here.
        new_ids = {str(p.id) for p in points}
        self.points = [p for p in self.points if str(p.id) not in new_ids]
        self.points.extend(points)

    def scroll(
        self, collection, scroll_filter: Any = None, limit=256, offset=None, **kw
    ):
        path = scroll_filter.must[0].match.value
        records = [
            SimpleNamespace(id=p.id, payload=p.payload)
            for p in self.points
            if (p.payload or {}).get("path") == path
        ]
        return records, None

    def delete(
        self, collection, points_selector: Any = None, wait: bool = True
    ) -> None:
        if isinstance(points_selector, list):
            stale = {str(p) for p in points_selector}
            self.points = [p for p in self.points if str(p.id) not in stale]
        else:
            path = points_selector.must[0].match.value
            self.points = [
                p for p in self.points if (p.payload or {}).get("path") != path
            ]

    def delete_collection(self, name: str) -> bool:
        self.deleted_collections.append(name)
        return True


def test_upsert_chunks_returns_the_point_ids(monkeypatch) -> None:
    client = _UpsertClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())
    chunk = Chunk(chunk_index=2, start_line=1, end_line=2, content="int f()")

    ids = qdrant_store.upsert_chunks(
        _settings(), "src/foo.cpp", [(chunk, [0.0] * 2560)]
    )

    assert ids == [str(qdrant_store.point_id("src/foo.cpp", 2))]
    assert len(client.points) == 1
    assert qdrant_store.LAST_OK is True


def test_upsert_shrink_deletes_stale_points(monkeypatch) -> None:
    """F-09: shrinking a file 5->2 chunks must delete points 2..4."""
    client = _UpsertClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())
    settings = _settings()
    path = "src/shrink.cpp"
    vec = [0.0] * 2560

    qdrant_store.upsert_chunks(
        settings,
        path,
        [
            (Chunk(chunk_index=i, start_line=i + 1, end_line=i + 1, content="x"), vec)
            for i in range(5)
        ],
    )
    assert len(client.points) == 5

    qdrant_store.upsert_chunks(
        settings,
        path,
        [
            (Chunk(chunk_index=i, start_line=i + 1, end_line=i + 1, content="x"), vec)
            for i in range(2)
        ],
    )
    remaining = sorted(p.id for p in client.points)
    assert remaining == sorted(str(qdrant_store.point_id(path, i)) for i in range(2))


def test_reset_deletes_collection_and_forgets_it(monkeypatch) -> None:
    client = _UpsertClient()
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())
    settings = _settings()

    qdrant_store.ensure_collection(settings)
    qdrant_store.reset(settings)

    assert client.deleted_collections == [settings.qdrant_collection]
    assert qdrant_store._ensured_collections == set()


def test_wrong_distance_collection_is_rejected(monkeypatch) -> None:
    class EuclideanClient(_ExistingClient):
        def get_collection(self, name):
            return _collection_info(2560, distance="Euclidean")

    monkeypatch.setattr(qdrant_store, "_client", lambda settings: EuclideanClient())
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    with pytest.raises(QdrantUnavailable, match="COSINE"):
        qdrant_store.ensure_collection(_settings())


def test_ensured_cache_key_includes_dim(monkeypatch) -> None:
    """F-09: a dim change must revalidate, not hit the old cache entry."""
    client = _ExistingClient(vector_size=2560)
    monkeypatch.setattr(qdrant_store, "_client", lambda settings: client)
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    qdrant_store.ensure_collection(_settings())
    with pytest.raises(QdrantUnavailable, match="2560"):
        qdrant_store.ensure_collection(replace(_settings(), embed_dim=8))


def test_client_is_cached_per_url(monkeypatch) -> None:
    import qdrant_client

    constructed: list[str] = []

    class CountingClient:
        def __init__(self, url: str | None = None, check_compatibility=None) -> None:
            constructed.append(str(url))

    monkeypatch.setattr(qdrant_client, "QdrantClient", CountingClient)
    monkeypatch.setattr(qdrant_store, "_clients", {})
    settings = _settings()

    first = qdrant_store._client(settings)
    assert qdrant_store._client(settings) is first
    qdrant_store._client(replace(settings, qdrant_url="http://localhost:9999"))
    assert constructed == [settings.qdrant_url, "http://localhost:9999"]


def test_search_overfetches_past_malformed_points(monkeypatch) -> None:
    """F-25: limit=5 must still return 5 valid hits past malformed points."""

    class OverfetchClient(_ExistingClient):
        def query_points(self, name, *, query, limit, with_payload):
            bad = [SimpleNamespace(payload={}, score=0.1 + i / 100) for i in range(5)]
            if limit <= 5:
                return SimpleNamespace(points=bad)
            good = [
                SimpleNamespace(
                    payload={"path": f"src/g{i}.cpp", "chunk_index": 0}, score=0.9
                )
                for i in range(5)
            ]
            return SimpleNamespace(points=bad + good)

    monkeypatch.setattr(qdrant_store, "_client", lambda settings: OverfetchClient())
    monkeypatch.setattr(qdrant_store, "_ensured_collections", set())

    hits = qdrant_store.search_readonly(_settings(), [0.0] * 2560, 5)
    assert len(hits) == 5


def test_vector_index_age_uses_last_success_timestamp(monkeypatch) -> None:
    monkeypatch.setattr(qdrant_store, "LAST_OK_AT", time.monotonic() - 5.0)
    age = qdrant_store.vector_index_age_s(_settings())
    assert age is not None and 4.0 < age < 6.0


def test_roundtrip_upsert_search_delete(live_qdrant_settings) -> None:
    """Live (F-22): real client round-trip at the configured dim."""
    settings = live_qdrant_settings
    qdrant_store.ensure_collection(settings)
    path = "tests/_qdrant_roundtrip.cpp"
    # Fixed pseudo-random vector with a real query nearby.
    vector = [0.01 * ((i % 7) - 3) for i in range(settings.embed_dim)]
    chunk = Chunk(chunk_index=0, start_line=1, end_line=3, content="int roundtrip() {}")
    try:
        ids = qdrant_store.upsert_chunks(settings, path, [(chunk, vector)])
        assert ids == [str(qdrant_store.point_id(path, 0))]
        hits = qdrant_store.search(settings, vector, limit=5)
        assert any(h.path == path and h.chunk_index == 0 for h in hits)
    finally:
        qdrant_store.delete_by_path(settings, path)
    remaining = [
        h for h in qdrant_store.search(settings, vector, limit=10) if h.path == path
    ]
    assert remaining == []
    assert qdrant_store.LAST_OK is True
