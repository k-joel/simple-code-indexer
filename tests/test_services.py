from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_settings
from simple_code_indexer import services
from simple_code_indexer.config import ManagedService, Settings


class Result:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class Docker:
    """Fake `docker` CLI: records calls and simulates container state."""

    def __init__(
        self,
        statuses: dict[str, str] | None = None,
        *,
        missing: bool = False,
        info: bool = False,
    ) -> None:
        self.calls: list[list[str]] = []
        self.statuses = statuses or {}
        self.missing = missing
        self.info = info

    def __call__(self, argv: list[str], **kwargs: object) -> Result:
        self.calls.append(list(argv))
        args = argv[1:]
        if args[0] == "info":
            return Result(0 if self.info else 1)
        if args[0] == "inspect":
            if self.missing:
                return Result(1, stderr="no such object")
            name = args[-1]
            status = self.statuses.get(name)
            if status is None:
                return Result(1, stderr="no such object")
            return Result(0, stdout=status + "\n")
        if args[0] in {"start", "unpause"}:
            self.missing = False
            self.statuses[args[1]] = "running"
        if args[0] == "compose":
            name = f"simple-ci-{args[-1]}-1"
            if "ps" in args:
                return Result(0, stdout=f"{name}\n" if name in self.statuses else "")
            self.missing = False
            self.statuses[name] = "running"
        return Result(0)

    def commands(self) -> list[tuple[str, ...]]:
        return [tuple(call[1:]) for call in self.calls]


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


@pytest.fixture(autouse=True)
def _reset_state() -> Iterator[None]:
    services.LAST_STATE.clear()
    yield
    services.LAST_STATE.clear()


@pytest.fixture(autouse=True)
def _fast_time(monkeypatch) -> None:
    monkeypatch.setattr(services, "_clock", Clock())
    monkeypatch.setattr(services, "_sleep", lambda _seconds: None)
    # Embedding probes try GET /v1/models first (T-4); default it to 404 so
    # _http_post stubs below stay the decision point, hermetically.
    from types import SimpleNamespace

    monkeypatch.setattr(
        services.httpx,
        "get",
        lambda *args, **kwargs: SimpleNamespace(status_code=404),
    )


def _settings(
    tmp_path: Path,
    *,
    embedding: ManagedService | None = None,
    qdrant: ManagedService | None = None,
    api_key: str | None = None,
    timeout: float = 45.0,
) -> Settings:
    del timeout  # accepted for call-site compatibility; not a Settings field
    return make_settings(
        tmp_path,
        qdrant_url="http://127.0.0.1:6333",
        embed_base_url="http://127.0.0.1:8080",
        embed_dim=1024,
        embed_api_key=api_key,
        embedding_service=embedding,
        qdrant_service=qdrant,
        vector_store="qdrant",
    )


def _install_docker(monkeypatch, docker: Docker) -> None:
    monkeypatch.setattr(services, "_which", lambda _name: "/usr/bin/docker")
    monkeypatch.setattr(services, "_run", docker)


def test_the_qdrant_container_is_skipped_for_faiss(tmp_path: Path, monkeypatch) -> None:
    docker = Docker({"simple-ci-qdrant": "running"}, info=True)
    _install_docker(monkeypatch, docker)
    settings = replace(
        _settings(tmp_path, qdrant=ManagedService("simple-ci-qdrant")),
        vector_store="faiss",
    )

    services.ensure_managed_services(settings)

    assert services.LAST_STATE["qdrant"] == "not_managed"
    assert docker.commands() == []


def test_unmanaged_services_are_reported(tmp_path: Path, monkeypatch) -> None:
    _install_docker(monkeypatch, Docker(info=True))
    services.ensure_managed_services(_settings(tmp_path))

    assert services.LAST_STATE == {
        "embedding": "not_managed",
        "qdrant": "not_managed",
    }


def test_running_container_is_not_started(tmp_path: Path, monkeypatch) -> None:
    docker = Docker({"simple-ci-embed": "running"}, info=True)
    _install_docker(monkeypatch, docker)
    monkeypatch.setattr(services, "_http_post", lambda *args: True)

    services.ensure_managed_services(
        _settings(tmp_path, embedding=ManagedService("simple-ci-embed"))
    )

    assert services.LAST_STATE["embedding"] == "running"
    assert ("start", "simple-ci-embed") not in docker.commands()


def test_stopped_container_is_started(tmp_path: Path, monkeypatch) -> None:
    docker = Docker({"simple-ci-embed": "exited"}, info=True)
    _install_docker(monkeypatch, docker)
    monkeypatch.setattr(services, "_http_post", lambda *args: True)

    services.ensure_managed_services(
        _settings(tmp_path, embedding=ManagedService("simple-ci-embed"))
    )

    assert services.LAST_STATE["embedding"] == "started"
    assert ("start", "simple-ci-embed") in docker.commands()


def test_paused_container_is_unpaused(tmp_path: Path, monkeypatch) -> None:
    docker = Docker({"simple-ci-qdrant": "paused"}, info=True)
    _install_docker(monkeypatch, docker)
    monkeypatch.setattr(services, "_http_get", lambda *args: True)

    services.ensure_managed_services(
        _settings(tmp_path, qdrant=ManagedService("simple-ci-qdrant"))
    )

    assert ("unpause", "simple-ci-qdrant") in docker.commands()
    assert services.LAST_STATE["qdrant"] == "started"


def test_missing_container_is_created_with_compose(tmp_path: Path, monkeypatch) -> None:
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services: {}\n", encoding="utf-8")
    docker = Docker(missing=True, info=True)
    _install_docker(monkeypatch, docker)
    monkeypatch.setattr(services, "_http_post", lambda *args: True)

    services.ensure_managed_services(
        _settings(
            tmp_path,
            embedding=ManagedService(
                "simple-ci-embed",
                compose_file=compose,
                compose_service="embed",
            ),
        )
    )

    assert ("compose", "-f", str(compose), "up", "-d", "embed") in docker.commands()
    assert services.LAST_STATE["embedding"] == "started"


def test_compose_wait_follows_the_container_compose_created(
    tmp_path: Path, monkeypatch
) -> None:
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services: {}\n", encoding="utf-8")
    docker = Docker(info=True)
    _install_docker(monkeypatch, docker)
    monkeypatch.setattr(services, "_http_post", lambda *args: True)

    services.ensure_managed_services(
        _settings(
            tmp_path,
            embedding=ManagedService(
                "stale-embed",
                compose_file=compose,
                compose_service="embed",
            ),
        )
    )

    assert services.LAST_STATE["embedding"] == "started"
    assert (
        "inspect",
        "-f",
        "{{.State.Status}}",
        "simple-ci-embed-1",
    ) in docker.commands()


def test_missing_container_without_compose_is_unavailable(
    tmp_path: Path, monkeypatch
) -> None:
    _install_docker(monkeypatch, Docker(missing=True, info=True))

    services.ensure_managed_services(
        _settings(tmp_path, embedding=ManagedService("gone-container"))
    )

    assert services.LAST_STATE["embedding"] == "unavailable"


def test_missing_docker_is_fail_soft(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(services, "_which", lambda _name: None)
    monkeypatch.setattr(services, "_run", Docker(info=True))

    services.ensure_managed_services(
        _settings(tmp_path, qdrant=ManagedService("simple-ci-qdrant"))
    )

    assert services.LAST_STATE["qdrant"] == "unavailable"


def test_daemon_start_is_attempted(tmp_path: Path, monkeypatch) -> None:
    attempts: list[bool] = []
    monkeypatch.setattr(services, "_which", lambda _name: "/usr/bin/docker")
    monkeypatch.setattr(services, "_run", Docker(info=False))
    monkeypatch.setattr(services, "_start_docker_daemon", lambda: attempts.append(True))

    services.ensure_managed_services(
        _settings(tmp_path, qdrant=ManagedService("simple-ci-qdrant"))
    )

    assert attempts == [True]
    assert services.LAST_STATE["qdrant"] == "unavailable"


def test_embedding_probe_sends_the_bearer_header(tmp_path: Path, monkeypatch) -> None:
    captured: list[dict[str, str]] = []

    def _post(url: str, payload: dict, headers: dict[str, str], timeout: float) -> bool:
        captured.append(headers)
        return True

    _install_docker(monkeypatch, Docker({"simple-ci-embed": "running"}, info=True))
    monkeypatch.setattr(services, "_http_post", _post)

    services.ensure_managed_services(
        _settings(
            tmp_path,
            embedding=ManagedService("simple-ci-embed"),
            api_key="secret",
        )
    )

    assert captured == [{"Authorization": "Bearer secret"}]


def test_readiness_timeout_marks_unavailable(tmp_path: Path, monkeypatch) -> None:
    _install_docker(monkeypatch, Docker({"simple-ci-embed": "running"}, info=True))
    monkeypatch.setattr(services, "_http_post", lambda *args: False)

    services.ensure_managed_services(
        _settings(
            tmp_path,
            embedding=ManagedService("simple-ci-embed", startup_timeout_s=2.0),
        )
    )

    assert services.LAST_STATE["embedding"] == "unavailable"


def test_qdrant_probe_falls_back_to_collections(tmp_path: Path, monkeypatch) -> None:
    urls: list[str] = []

    def _get(url: str, timeout: float) -> bool:
        urls.append(url)
        return url.endswith("/collections")

    _install_docker(monkeypatch, Docker({"simple-ci-qdrant": "running"}, info=True))
    monkeypatch.setattr(services, "_http_get", _get)

    services.ensure_managed_services(
        _settings(tmp_path, qdrant=ManagedService("simple-ci-qdrant"))
    )

    assert urls[0].endswith("/healthz")
    assert urls[-1].endswith("/collections")
    assert services.LAST_STATE["qdrant"] == "running"


def test_http_probe_requires_a_2xx_status(monkeypatch) -> None:
    """T-4: 401/404/500 are answering-but-not-healthy, never ready."""
    from types import SimpleNamespace

    for status, expected in [
        (200, True),
        (201, True),
        (401, False),
        (404, False),
        (500, False),
    ]:
        monkeypatch.setattr(
            services.httpx,
            "get",
            lambda *a, _s=status, **k: SimpleNamespace(status_code=_s),
        )
        assert services._http_get("http://x/healthz", 1.0) is expected
        monkeypatch.setattr(
            services.httpx,
            "post",
            lambda *a, _s=status, **k: SimpleNamespace(status_code=_s),
        )
        assert services._http_post("http://x/v1/embeddings", {}, {}, 1.0) is expected


def test_embedding_probe_prefers_models_over_a_paid_ping(
    tmp_path: Path, monkeypatch
) -> None:
    """T-4: /v1/models 2xx means ready without an embedding POST."""
    seen: list[str] = []
    monkeypatch.setattr(
        services,
        "_http_get",
        lambda url, timeout, headers=None: seen.append(url) or True,
    )

    def _post(*args) -> bool:
        raise AssertionError("paid embedding ping must not run")

    monkeypatch.setattr(services, "_http_post", _post)
    assert services._probe("embedding", _settings(tmp_path)) is True
    assert seen == ["http://127.0.0.1:8080/v1/models"]


def test_wait_ready_backs_off_exponentially(tmp_path: Path, monkeypatch) -> None:
    """T-4: poll sleeps double 0.5s -> 1s -> 2s (capped) instead of fixed 0.5s."""
    sleeps: list[float] = []
    now = [0.0]

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(services, "_clock", fake_clock)
    monkeypatch.setattr(services, "_sleep", fake_sleep)
    monkeypatch.setattr(services, "_probe", lambda kind, settings: False)

    assert services._wait_ready("embedding", _settings(tmp_path), 4.0) is False
    assert sleeps[:3] == [0.5, 1.0, 2.0]
