"""Contract tests for the bounded local-only GitHub REST transport client."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import cast, get_type_hints

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "github-api"
TOKEN = "unit-token-never-log"


@dataclass(frozen=True)
class _ResponsePlan:
    status: int
    body: bytes = b""
    headers: tuple[tuple[str, str], ...] = ()
    close_connection: bool = False
    delay_seconds: float = 0.0


@dataclass(frozen=True)
class _RequestReceipt:
    method: str
    target: str
    headers: tuple[tuple[str, str], ...]
    body: bytes

    def header(self, name: str) -> str | None:
        normalized = name.casefold()
        for key, value in self.headers:
            if key.casefold() == normalized:
                return value
        return None


class _FakeGitHubServer(ThreadingHTTPServer):
    """A deterministic loopback-only server; no request can reach GitHub."""

    daemon_threads = True

    def __init__(self, plans: list[_ResponsePlan]) -> None:
        super().__init__(("127.0.0.1", 0), _FakeGitHubHandler)
        self.plans = plans
        self.receipts: list[_RequestReceipt] = []
        self.lock = Lock()

    @property
    def base_url(self) -> str:
        host, port = cast(tuple[str, int], self.server_address)
        return f"http://{host}:{port}"

    def take_plan(self) -> _ResponsePlan:
        with self.lock:
            if not self.plans:
                return _ResponsePlan(status=500)
            return self.plans.pop(0)

    def add_receipt(self, receipt: _RequestReceipt) -> None:
        with self.lock:
            self.receipts.append(receipt)


class _FakeGitHubHandler(BaseHTTPRequestHandler):
    def do_DELETE(self) -> None:
        self._dispatch()

    def do_GET(self) -> None:
        self._dispatch()

    def do_PATCH(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def log_message(self, format: str, *_args: object) -> None:
        """Keep loopback test transport quiet and deterministic."""
        del format, _args

    def _dispatch(self) -> None:
        server = cast(_FakeGitHubServer, self.server)
        length = int(self.headers.get("Content-Length", "0"))
        receipt = _RequestReceipt(
            method=self.command,
            target=self.path,
            headers=tuple((key, value) for key, value in self.headers.items()),
            body=self.rfile.read(length),
        )
        server.add_receipt(receipt)
        plan = server.take_plan()
        if plan.close_connection:
            self.close_connection = True
            return
        if plan.delay_seconds:
            time.sleep(plan.delay_seconds)
        self.send_response(plan.status)
        for name, value in plan.headers:
            self.send_header(name, value)
        self.end_headers()
        if plan.body:
            with suppress(BrokenPipeError):
                self.wfile.write(plan.body)


@contextmanager
def _fake_server(plans: list[_ResponsePlan]) -> Generator[_FakeGitHubServer, None, None]:
    server = _FakeGitHubServer(plans)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


def _fixture_json(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _json_plan(
    status: int,
    value: object,
    *,
    headers: tuple[tuple[str, str], ...] = (),
) -> _ResponsePlan:
    return _ResponsePlan(
        status=status,
        body=_json_bytes(value),
        headers=(("Content-Type", "application/json"), *headers),
    )


def _client(
    base_url: str,
    sleeps: list[float],
    *,
    timeout: float = 0.25,
    max_pages: int = 20,
    clock: Callable[[], float] | None = None,
):
    from template_tools.github_api import GitHubClient

    if clock is not None:
        return GitHubClient(
            token=TOKEN,
            base_url=base_url,
            timeout=timeout,
            sleep=sleeps.append,
            clock=clock,
            max_pages=max_pages,
        )
    return GitHubClient(
        token=TOKEN,
        base_url=base_url,
        timeout=timeout,
        sleep=sleeps.append,
        max_pages=max_pages,
    )


def test_public_client_import_contract() -> None:
    """The bounded client is available from the template-tools package."""
    from template_tools.github_api import GitHubClient

    assert GitHubClient.__name__ == "GitHubClient"


def test_get_post_patch_and_delete_use_github_headers_and_json_bodies() -> None:
    payload = {"title": "A bounded issue", "labels": ["bug", "security"]}
    with _fake_server(
        [
            _json_plan(200, {"id": 1}),
            _json_plan(201, {"id": 2}),
            _json_plan(200, {"id": 3}),
            _ResponsePlan(status=204),
        ]
    ) as server:
        sleeps: list[float] = []
        client = _client(server.base_url, sleeps)

        assert client.get_json("/repos/acme/widget") == {"id": 1}
        assert client.post_json("/repos/acme/widget/issues", payload) == {"id": 2}
        assert client.patch_json("/repos/acme/widget/issues/2", {"state": "closed"}) == {"id": 3}
        assert client.delete("/repos/acme/widget/issues/2") is None

    assert sleeps == []
    assert [receipt.method for receipt in server.receipts] == ["GET", "POST", "PATCH", "DELETE"]
    assert [receipt.target for receipt in server.receipts] == [
        "/repos/acme/widget",
        "/repos/acme/widget/issues",
        "/repos/acme/widget/issues/2",
        "/repos/acme/widget/issues/2",
    ]
    for receipt in server.receipts:
        assert receipt.header("Accept") == "application/vnd.github+json"
        assert receipt.header("X-GitHub-Api-Version") == "2026-03-10"
        assert receipt.header("User-Agent") == "2718lab-template-github-client/1"
        assert receipt.header("Authorization") == f"Bearer {TOKEN}"
    assert server.receipts[0].body == b""
    assert server.receipts[1].header("Content-Type") == "application/json"
    assert json.loads(server.receipts[1].body) == payload
    assert json.loads(server.receipts[2].body) == {"state": "closed"}
    assert server.receipts[3].body == b""


def test_get_paginated_preserves_page_order_from_relative_next_link() -> None:
    first_page = _fixture_json("page-one.json")
    second_page = _fixture_json("page-two.json")
    with _fake_server(
        [
            _json_plan(
                200,
                first_page,
                headers=(("Link", '</issues?per_page=2&page=2>; rel="next"'),),
            ),
            _json_plan(200, second_page),
        ]
    ) as server:
        sleeps: list[float] = []
        result = _client(server.base_url, sleeps).get_paginated("/issues?per_page=2&page=1")

    assert result == [
        {"id": 1, "title": "first"},
        {"id": 2, "title": "second"},
        {"id": 3, "title": "third"},
    ]
    assert sleeps == []
    assert [receipt.target for receipt in server.receipts] == [
        "/issues?per_page=2&page=1",
        "/issues?per_page=2&page=2",
    ]


def test_validation_error_preserves_safe_diagnostics_and_redacts_every_secret() -> None:
    from template_tools.github_api import GitHubApiError

    validation = _fixture_json("validation-error.json")
    with _fake_server(
        [
            _json_plan(
                422,
                validation,
                headers=(
                    ("X-GitHub-Request-Id", "unit-request-123"),
                    ("X-RateLimit-Remaining", "17"),
                    ("X-RateLimit-Reset", "1700000000"),
                ),
            )
        ]
    ) as server:
        sleeps: list[float] = []
        client = _client(server.base_url, sleeps)
        with pytest.raises(GitHubApiError) as caught:
            client.post_json("/repos/acme/private?query_secret=hidden-query", {"title": "invalid"})

    error = caught.value
    assert error.category == "validation"
    assert error.status == 422
    assert error.attempts == 1
    assert error.request_id == "unit-request-123"
    assert error.documentation_url == "https://docs.github.com/rest/unit-test"
    assert error.rate_limit_remaining == 17
    assert error.rate_limit_reset == 1_700_000_000
    assert sleeps == []
    diagnostic = f"{error!r} {error}"
    for secret in (
        TOKEN,
        "hidden-query",
        "response-body-secret",
        "details-secret",
        "127.0.0.1",
        "Authorization",
    ):
        assert secret not in diagnostic


def test_rate_limit_429_retries_once_with_injected_bounded_retry_after() -> None:
    with _fake_server(
        [
            _json_plan(
                429,
                {"message": "response-body-secret"},
                headers=(
                    ("Retry-After", "0.25"),
                    ("X-RateLimit-Remaining", "0"),
                    ("X-RateLimit-Reset", "1700000000"),
                ),
            ),
            _json_plan(200, {"ok": True}),
        ]
    ) as server:
        sleeps: list[float] = []
        result = _client(server.base_url, sleeps).get_json("/rate-limit")

    assert result == {"ok": True}
    assert sleeps == [0.25]
    assert len(server.receipts) == 2


@pytest.mark.parametrize(
    ("headers", "clock"),
    [
        ((("Retry-After", "120"),), lambda: 1_700_000_000.0),
        (
            (("X-RateLimit-Remaining", "0"), ("X-RateLimit-Reset", "1700000120")),
            lambda: 1_700_000_000.0,
        ),
    ],
    ids=["retry-after", "rate-limit-reset"],
)
def test_rate_limit_delay_above_bound_fails_without_sleep_or_retry(
    headers: tuple[tuple[str, str], ...],
    clock: Callable[[], float],
) -> None:
    from template_tools.github_api import GitHubApiError

    with _fake_server(
        [
            _json_plan(429, {"message": "wait"}, headers=headers),
            _json_plan(200, {"unexpected": True}),
        ]
    ) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps, clock=clock).get_json("/rate-limit")

    assert caught.value.category == "rate_limit"
    assert caught.value.status == 429
    assert caught.value.attempts == 1
    assert sleeps == []
    assert len(server.receipts) == 1


def test_rate_limit_reset_uses_injected_clock_and_exact_short_delay() -> None:
    with _fake_server(
        [
            _json_plan(
                429,
                {"message": "wait"},
                headers=(
                    ("X-RateLimit-Remaining", "0"),
                    ("X-RateLimit-Reset", "1700000000"),
                ),
            ),
            _json_plan(200, {"ok": True}),
        ]
    ) as server:
        sleeps: list[float] = []
        result = _client(
            server.base_url,
            sleeps,
            clock=lambda: 1_699_999_999.75,
        ).get_json("/rate-limit")

    assert result == {"ok": True}
    assert sleeps == [0.25]
    assert len(server.receipts) == 2


def test_rate_limit_without_timing_headers_waits_full_fallback() -> None:
    with _fake_server(
        [_json_plan(429, {"message": "wait"}), _json_plan(200, {"ok": True})]
    ) as server:
        sleeps: list[float] = []
        result = _client(server.base_url, sleeps).get_json("/rate-limit")

    assert result == {"ok": True}
    assert sleeps == [60.0]
    assert len(server.receipts) == 2


@pytest.mark.parametrize("status", [502, 503, 504])
def test_each_retryable_server_status_has_one_bounded_retry(status: int) -> None:
    plans = [_json_plan(status, {"message": "temporary"}), _json_plan(200, {"ok": status})]
    with _fake_server(plans) as server:
        sleeps: list[float] = []
        result = _client(server.base_url, sleeps).get_json("/retryable")

    assert result == {"ok": status}
    assert sleeps == [1.0]
    assert len(server.receipts) == 2


def test_retry_exhaustion_stops_after_exactly_three_attempts_without_body_leakage() -> None:
    from template_tools.github_api import GitHubApiError

    with _fake_server(
        [
            _json_plan(502, {"message": "response-body-secret"}),
            _json_plan(502, {"message": "response-body-secret"}),
            _json_plan(502, {"message": "response-body-secret"}),
        ]
    ) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps).get_json("/temporary?query_secret=hidden-query")

    error = caught.value
    assert error.category == "server"
    assert error.status == 502
    assert error.attempts == 3
    assert sleeps == [1.0, 2.0]
    assert len(server.receipts) == 3
    assert "response-body-secret" not in str(error)
    assert "hidden-query" not in str(error)


@pytest.mark.parametrize("method", ["post", "patch"])
@pytest.mark.parametrize(
    ("failure", "timeout"),
    [
        (_ResponsePlan(status=0, close_connection=True), 0.25),
        (_json_plan(502, {"message": "upstream failed"}), 0.25),
        (_ResponsePlan(status=200, delay_seconds=0.05), 0.001),
    ],
    ids=["connection", "status", "timeout"],
)
def test_non_idempotent_write_is_never_replayed_after_uncertain_failure(
    method: str,
    failure: _ResponsePlan,
    timeout: float,
) -> None:
    from template_tools.github_api import GitHubApiError

    with _fake_server([failure, _json_plan(200, {"unexpected": True})]) as server:
        sleeps: list[float] = []
        client = _client(server.base_url, sleeps, timeout=timeout)
        with pytest.raises(GitHubApiError) as caught:
            if method == "post":
                client.post_json("/mutation", {"value": 1})
            else:
                client.patch_json("/mutation", {"value": 1})

    assert caught.value.category == "uncertain"
    assert caught.value.attempts == 1
    assert sleeps == []
    assert [receipt.method for receipt in server.receipts] == [method.upper()]


def test_delete_is_replay_safe_but_always_returns_none() -> None:
    from template_tools.github_api import GitHubClient

    with _fake_server(
        [
            _ResponsePlan(status=0, close_connection=True),
            _json_plan(200, {"discarded": True}),
            _ResponsePlan(status=204),
        ]
    ) as server:
        sleeps: list[float] = []
        client = _client(server.base_url, sleeps)
        first = client.delete("/resource/1")
        second = client.delete("/resource/2")

    assert get_type_hints(GitHubClient.delete)["return"] is type(None)
    assert first is None
    assert second is None
    assert sleeps == [1.0]
    assert [receipt.method for receipt in server.receipts] == ["DELETE", "DELETE", "DELETE"]


def test_rate_limited_403_is_classified_but_not_retried() -> None:
    from template_tools.github_api import GitHubApiError

    with _fake_server(
        [
            _json_plan(
                403,
                {"message": "rate limited"},
                headers=(("X-RateLimit-Remaining", "0"), ("X-RateLimit-Reset", "1700000000")),
            )
        ]
    ) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps).get_json("/secondary-rate-limit")

    assert caught.value.category == "rate_limit"
    assert caught.value.attempts == 1
    assert sleeps == []
    assert len(server.receipts) == 1


def test_connection_failure_is_retried_at_most_three_times_with_injected_sleep() -> None:
    from template_tools.github_api import GitHubApiError

    with _fake_server([_ResponsePlan(status=0, close_connection=True)] * 3) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps).get_json("/connection?query_secret=hidden-query")

    error = caught.value
    assert error.category == "connection"
    assert error.attempts == 3
    assert sleeps == [1.0, 2.0]
    assert len(server.receipts) == 3
    assert "127.0.0.1" not in str(error)
    assert "hidden-query" not in str(error)


def test_timeout_is_retried_at_most_three_times_with_injected_sleep() -> None:
    from template_tools.github_api import GitHubApiError

    with _fake_server([_ResponsePlan(status=200, delay_seconds=0.05)] * 3) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps, timeout=0.001).get_json("/timeout")

    assert caught.value.category == "timeout"
    assert caught.value.attempts == 3
    assert sleeps == [1.0, 2.0]
    assert len(server.receipts) == 3


@pytest.mark.parametrize("depth", [100, 100_000], ids=["post-parse-bound", "parser-bound"])
def test_deep_json_is_normalized_to_bounded_typed_protocol_error(depth: int) -> None:
    from template_tools.github_api import GitHubApiError

    body = b"[" * depth + b"0" + b"]" * depth
    assert len(body) < 1_048_576
    with _fake_server(
        [_ResponsePlan(status=200, body=body, headers=(("Content-Type", "application/json"),))]
    ) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps).get_json("/deep?query_secret=hidden-query")

    assert caught.value.category == "protocol"
    assert caught.value.status == 200
    assert caught.value.attempts == 1
    assert sleeps == []
    assert len(server.receipts) == 1
    assert "hidden-query" not in str(caught.value)


def test_pagination_rejects_external_next_link_before_any_external_request() -> None:
    from template_tools.github_api import GitHubApiError

    external_link = '<https://example.invalid/next?query_secret=hidden-query>; rel="next"'
    with _fake_server(
        [
            _json_plan(
                200,
                [],
                headers=(("Link", external_link),),
            )
        ]
    ) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps).get_paginated("/issues")

    assert caught.value.category == "pagination"
    assert len(server.receipts) == 1
    assert sleeps == []
    assert "example.invalid" not in str(caught.value)
    assert "hidden-query" not in str(caught.value)


def test_pagination_page_bound_fails_closed() -> None:
    from template_tools.github_api import GitHubApiError

    with _fake_server(
        [
            _json_plan(200, [], headers=(("Link", '</issues?page=2>; rel="next"'),)),
            _json_plan(200, []),
        ]
    ) as server:
        sleeps: list[float] = []
        with pytest.raises(GitHubApiError) as caught:
            _client(server.base_url, sleeps, max_pages=1).get_paginated("/issues?page=1")

    assert caught.value.category == "pagination"
    assert len(server.receipts) == 1


def test_client_uses_explicit_token_not_a_discovered_environment_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "environment-token-must-not-be-used")
    with _fake_server([_json_plan(200, {"ok": True})]) as server:
        sleeps: list[float] = []
        assert _client(server.base_url, sleeps).get_json("/explicit-token") == {"ok": True}

    assert server.receipts[0].header("Authorization") == f"Bearer {TOKEN}"
