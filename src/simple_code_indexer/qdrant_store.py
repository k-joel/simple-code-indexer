"""Qdrant semantic index: stable point IDs, upsert, delete-by-path, search."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any

from simple_code_indexer.config import Settings
from simple_code_indexer.errors import QdrantUnavailable
from simple_code_indexer.models import Chunk, VectorHit

logger = logging.getLogger(__name__)

# Outcome of the most recent Qdrant operation; read by get_status.
LAST_OK: bool | None = None
LAST_OK_AT: float | None = None  # monotonic time of the last success (F-23)

# Fixed namespace so point IDs are stable across processes.
POINT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "simple-code-indexer")

_ensured_collections: set[tuple[str, str, int]] = set()
_ensure_lock = threading.Lock()
_clients: dict[str, Any] = {}
_client_lock = threading.Lock()


def _note_ok() -> None:
    global LAST_OK, LAST_OK_AT
    LAST_OK = True
    LAST_OK_AT = time.monotonic()


def _note_fail() -> None:
    global LAST_OK
    LAST_OK = False


def _forget_collection(settings: Settings) -> None:
    """Drop ensured-cache entries for this URL+collection (any dim)."""
    with _ensure_lock:
        for key in list(_ensured_collections):
            if key[0] == settings.qdrant_url and key[1] == settings.qdrant_collection:
                _ensured_collections.discard(key)


def _drop_client(url: str) -> None:
    """Evict (and best-effort close) the cached client for a URL."""
    with _client_lock:
        client = _clients.pop(url, None)
    if client is not None:
        close = getattr(client, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                logger.debug("qdrant client close failed", exc_info=True)


def point_id(path: str, chunk_index: int) -> uuid.UUID:
    return uuid.uuid5(POINT_NAMESPACE, f"{path}:{chunk_index}")


def _client(settings: Settings):
    """Cached-per-URL client (F-09): one transport per URL, not per operation."""
    cached = _clients.get(settings.qdrant_url)
    if cached is not None:
        return cached
    with _client_lock:
        cached = _clients.get(settings.qdrant_url)
        if cached is None:
            from qdrant_client import QdrantClient

            # check_compatibility=False: client/server minors differ in this
            # env and the version probe would run on every created client.
            cached = QdrantClient(url=settings.qdrant_url, check_compatibility=False)
            _clients[settings.qdrant_url] = cached
        return cached


def _validate_collection_config(client: Any, settings: Settings) -> None:
    """Reject a collection our single unnamed vector cannot be upserted into.

    Trusting an existing collection's name alone silently costs the workspace
    every vector when its size differs from EMBED_DIM (fail-soft indexing only
    logs), so fail loudly with the numbers instead.
    """
    vectors = client.get_collection(settings.qdrant_collection).config.params.vectors
    size = getattr(vectors, "size", None)
    if size is None:
        raise QdrantUnavailable(
            f"collection {settings.qdrant_collection} does not use a single "
            f"unnamed vector of size {settings.embed_dim}"
        )
    if int(size) != settings.embed_dim:
        raise QdrantUnavailable(
            f"collection {settings.qdrant_collection} has vector size {size}, "
            f"expected {settings.embed_dim}; delete it or align EMBED_DIM"
        )
    # F-09: creation uses COSINE; a pre-created collection with another
    # distance would silently return non-cosine scores into shared ranking.
    distance = getattr(vectors, "distance", None)
    if distance is not None:
        name = str(getattr(distance, "name", distance)).lower()
        if "cosine" not in name:
            raise QdrantUnavailable(
                f"collection {settings.qdrant_collection} uses distance "
                f"{distance}, expected COSINE; delete it or recreate it"
            )


def _ensure_payload_index(client: Any, settings: Settings) -> None:
    """Create the `path` KEYWORD index the per-path filters rely on (ISS-005).

    `upsert_chunks` scrolls by `path` for every file it writes and
    `delete_by_path` filters on it too; without this index Qdrant evaluates the
    filter over the whole collection, so a write costs work proportional to the
    collection size. Creating an existing index with the same schema is a no-op
    on the server, so this is safe to repeat per process.
    """
    from qdrant_client.models import PayloadSchemaType

    try:
        client.create_payload_index(
            settings.qdrant_collection,
            field_name="path",
            field_schema=PayloadSchemaType.KEYWORD,
            wait=True,
        )
    except Exception:
        logger.warning(
            "cannot create the path payload index on %s; per-file vector "
            "cleanup will scan the collection",
            settings.qdrant_collection,
            exc_info=True,
        )


def ensure_collection(settings: Settings) -> None:
    """Create the collection if missing (idempotent; cached per URL + name).

    Serialized, and tolerant of a lost create race: the service probe, the index
    writer, and a semantic search all hit a fresh workspace's collection at
    once, and an unguarded check-then-create answers HTTP 409 to the losers —
    which fail-soft indexing would turn into permanently missing vectors.
    """
    from qdrant_client.models import Distance, VectorParams

    started = time.perf_counter()
    cache_key = (settings.qdrant_url, settings.qdrant_collection, settings.embed_dim)
    if cache_key in _ensured_collections:
        logger.debug("qdrant collection %s already ensured", settings.qdrant_collection)
        return
    with _ensure_lock:
        if cache_key in _ensured_collections:
            return
        try:
            client = _client(settings)
            created = False
            if not client.collection_exists(settings.qdrant_collection):
                try:
                    client.create_collection(
                        settings.qdrant_collection,
                        vectors_config=VectorParams(
                            size=settings.embed_dim, distance=Distance.COSINE
                        ),
                    )
                    created = True
                except Exception as exc:
                    if not client.collection_exists(settings.qdrant_collection):
                        raise
                    logger.debug(
                        "collection %s was created concurrently (%s)",
                        settings.qdrant_collection,
                        exc,
                    )
            _validate_collection_config(client, settings)
            _ensure_payload_index(client, settings)
            _ensured_collections.add(cache_key)
            _note_ok()
            logger.info(
                "qdrant collection %s %s (size=%d, %d ms)",
                settings.qdrant_collection,
                "created" if created else "ready",
                settings.embed_dim,
                int((time.perf_counter() - started) * 1000),
            )
        except QdrantUnavailable:
            _note_fail()
            raise
        except Exception as exc:
            _note_fail()
            _drop_client(settings.qdrant_url)
            raise QdrantUnavailable(f"cannot ensure collection: {exc}") from exc


def validate_collection(settings: Settings) -> None:
    """Validate an existing collection without creating it (reader role)."""
    cache_key = (settings.qdrant_url, settings.qdrant_collection, settings.embed_dim)
    if cache_key in _ensured_collections:
        return
    with _ensure_lock:
        if cache_key in _ensured_collections:
            return
        try:
            client = _client(settings)
            if not client.collection_exists(settings.qdrant_collection):
                raise QdrantUnavailable(
                    f"collection {settings.qdrant_collection} does not exist yet"
                )
            _validate_collection_config(client, settings)
            _ensured_collections.add(cache_key)
            _note_ok()
            logger.debug(
                "qdrant collection %s validated (size=%d)",
                settings.qdrant_collection,
                settings.embed_dim,
            )
        except QdrantUnavailable:
            _note_fail()
            raise
        except Exception as exc:
            _note_fail()
            _drop_client(settings.qdrant_url)
            raise QdrantUnavailable(f"cannot validate collection: {exc}") from exc


def ensure_ready(settings: Settings) -> None:
    """Writer-side readiness: create the collection when it is missing."""
    ensure_collection(settings)


def reset(settings: Settings) -> None:
    """Delete the collection if it exists and forget it was ensured (F-09)."""
    try:
        client = _client(settings)
        if client.collection_exists(settings.qdrant_collection):
            client.delete_collection(settings.qdrant_collection)
        _forget_collection(settings)
        _note_ok()
        logger.info("qdrant collection %s reset", settings.qdrant_collection)
    except QdrantUnavailable:
        _note_fail()
        raise
    except Exception as exc:
        _note_fail()
        _drop_client(settings.qdrant_url)
        raise QdrantUnavailable(f"qdrant reset failed: {exc}") from exc


def reconcile(settings: Settings) -> int:
    """Qdrant owns its vectors; there is no local journal to recover."""
    del settings
    return 0


def flush(settings: Settings) -> None:
    """Every upsert waits for the server, so there is nothing buffered here."""
    del settings


def last_ok(settings: Settings) -> bool:
    del settings
    return LAST_OK is True


def vector_index_age_s(settings: Settings) -> float | None:
    """Seconds since the last successful Qdrant operation (None if none)."""
    del settings
    if LAST_OK_AT is None:
        return None
    return max(0.0, time.monotonic() - LAST_OK_AT)


def describe(settings: Settings) -> str:
    """Human-readable identity of the store: the collection name."""
    return settings.qdrant_collection


def identity(settings: Settings) -> tuple[str, str, str]:
    """The binding stored in `meta`: (server URL, collection, vector profile).

    The collection name alone cannot bind an index: a pinned
    `qdrant.collection` does not carry the derived fingerprint, so switching
    embedding models at one dimension would keep (and silently mix) old-model
    points (ISS-001, ADR-033).
    """
    return (settings.qdrant_url, settings.qdrant_collection, settings.embed_fingerprint)


def upsert_chunks(
    settings: Settings, path: str, items: list[tuple[Chunk, list[float]]]
) -> list[str]:
    """Idempotent upsert of chunk vectors (stable IDs replace on re-index)."""
    from qdrant_client.models import PointStruct

    if not items:
        return []
    started = time.perf_counter()
    try:
        ensure_collection(settings)
        client = _client(settings)
        # F-09: replace-by-path (parity with sqlite-vec/FAISS): delete points
        # whose chunk_index vanished, else stale points linger forever.
        keep_ids = {str(point_id(path, chunk.chunk_index)) for chunk, _ in items}
        stale_ids: list[Any] = []
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        offset: Any = None
        while True:
            records, offset = client.scroll(
                settings.qdrant_collection,
                scroll_filter=Filter(
                    must=[FieldCondition(key="path", match=MatchValue(value=path))]
                ),
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for record in records:
                if str(record.id) not in keep_ids:
                    stale_ids.append(record.id)
            if offset is None:
                break
        if stale_ids:
            client.delete(
                settings.qdrant_collection, points_selector=stale_ids, wait=True
            )
        points = [
            PointStruct(
                id=str(point_id(path, chunk.chunk_index)),
                vector=vector,
                payload={"path": path, "chunk_index": chunk.chunk_index},
            )
            for chunk, vector in items
        ]
        client.upsert(settings.qdrant_collection, points=points, wait=True)
        _note_ok()
        logger.debug(
            "qdrant upsert %s: %d point(s) in %d ms",
            path,
            len(points),
            int((time.perf_counter() - started) * 1000),
        )
    except QdrantUnavailable:
        _forget_collection(settings)
        raise
    except Exception as exc:
        _note_fail()
        _drop_client(settings.qdrant_url)
        _forget_collection(settings)
        raise QdrantUnavailable(f"upsert failed for {path}: {exc}") from exc
    return [str(point.id) for point in points]


def delete_by_path(settings: Settings, path: str) -> None:
    """Drop every point of a deleted file."""
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    try:
        ensure_collection(settings)
        _client(settings).delete(
            settings.qdrant_collection,
            points_selector=Filter(
                must=[FieldCondition(key="path", match=MatchValue(value=path))]
            ),
            wait=True,
        )
        _note_ok()
        logger.debug("qdrant delete %s", path)
    except QdrantUnavailable:
        _forget_collection(settings)
        raise
    except Exception as exc:
        _note_fail()
        _drop_client(settings.qdrant_url)
        _forget_collection(settings)
        raise QdrantUnavailable(f"delete failed for {path}: {exc}") from exc


def _query_once(
    settings: Settings, vector: list[float], limit: int
) -> tuple[list[VectorHit], int]:
    """One query_points call; returns (valid hits, total points returned)."""
    response = _client(settings).query_points(
        settings.qdrant_collection,
        query=vector,
        limit=limit,
        with_payload=True,
    )
    hits: list[VectorHit] = []
    for point in response.points:
        payload = point.payload or {}
        if "path" not in payload or "chunk_index" not in payload:
            continue
        hits.append(
            VectorHit(
                path=str(payload["path"]),
                chunk_index=int(payload["chunk_index"]),
                score=float(point.score),
            )
        )
    return hits, len(response.points)


def _query_points(
    settings: Settings, vector: list[float], limit: int
) -> list[VectorHit]:
    """Query until `limit` valid hits, the store is exhausted, or a cap (F-25).

    Fetching exactly `limit` then filtering malformed points under-delivers;
    widen the fetch (limit, 2x, 4x — capped at 4x) instead.
    """
    if limit <= 0:
        return []
    started = time.perf_counter()
    hits: list[VectorHit] = []
    fetched = 0
    for fetch in (limit, limit * 2, limit * 4):
        hits, returned = _query_once(settings, vector, fetch)
        fetched = returned
        if len(hits) >= limit or returned < fetch:
            break
    _note_ok()
    logger.debug(
        "qdrant search: %d point(s) fetched, %d hit(s) in %d ms",
        fetched,
        len(hits),
        int((time.perf_counter() - started) * 1000),
    )
    return hits[:limit]


def search(settings: Settings, vector: list[float], limit: int) -> list[VectorHit]:
    """Nearest-chunk search; payload maps hits back to (path, chunk_index)."""
    try:
        ensure_collection(settings)
        return _query_points(settings, vector, limit)
    except QdrantUnavailable:
        _forget_collection(settings)
        raise
    except Exception as exc:
        _note_fail()
        _drop_client(settings.qdrant_url)
        _forget_collection(settings)
        raise QdrantUnavailable(f"search failed: {exc}") from exc


def search_readonly(
    settings: Settings, vector: list[float], limit: int
) -> list[VectorHit]:
    """Reader-side search: validate the collection, never create it."""
    try:
        validate_collection(settings)
        return _query_points(settings, vector, limit)
    except QdrantUnavailable:
        _forget_collection(settings)
        raise
    except Exception as exc:
        _note_fail()
        _drop_client(settings.qdrant_url)
        _forget_collection(settings)
        raise QdrantUnavailable(f"read-only search failed: {exc}") from exc
