"""Bounded standard-library transport for future GitHub REST planners.

The module has no import-time I/O, credential discovery, logging, or shell
execution. Callers must inject every credential and transport endpoint.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.message import Message
from typing import Final, Protocol, cast
from urllib.error import HTTPError, URLError
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, OpenerDirector, ProxyHandler, Request, build_opener

_ACCEPT: Final = "application/vnd.github+json"
_API_VERSION: Final = "2026-03-10"
_DEFAULT_TIMEOUT_SECONDS: Final = 10.0
_DEFAULT_USER_AGENT: Final = "2718lab-template-github-client/1"
_MAX_ATTEMPTS: Final = 3
_MAX_PAGES: Final = 100
_MAX_RESPONSE_BYTES: Final = 1_048_576
_MAX_JSON_DEPTH: Final = 64
_MAX_RETRY_DELAY_SECONDS: Final = 60.0
_MAX_REQUEST_ID_LENGTH: Final = 128
_MAX_DOCUMENTATION_URL_LENGTH: Final = 256
_MAX_LINK_HEADER_LENGTH: Final = 8_192
_MAX_RATE_LIMIT_VALUE: Final = 1_000_000_000
_MAX_RATE_RESET_VALUE: Final = 100_000_000_000
_RETRYABLE_STATUSES: Final = frozenset({429, 502, 503, 504})
_REPLAY_SAFE_METHODS: Final = frozenset({"DELETE", "GET"})
_REQUEST_ID_PATTERN: Final = re.compile(r"[A-Za-z0-9._:-]+\Z")


class _Readable(Protocol):
    def read(self, n: int = -1) -> bytes:
        """Read at most the requested response bytes."""
        ...


class _ResponseTooLargeError(RuntimeError):
    """Keep remote response bodies out of errors and unbounded memory."""


class _ProtocolError(RuntimeError):
    """Signal a malformed successful API response without retaining its body."""


@dataclass(frozen=True)
class _Response:
    status: int
    headers: Mapping[str, str]
    data: object | None


class GitHubApiError(RuntimeError):
    """A bounded, redacted GitHub transport failure.

    The exception deliberately omits request URLs, credentials, request bodies,
    response bodies, and raw transport reasons. Only bounded safe diagnostics
    survive from a response.
    """

    def __init__(
        self,
        *,
        category: str,
        attempts: int,
        status: int | None = None,
        request_id: str | None = None,
        documentation_url: str | None = None,
        rate_limit_remaining: int | None = None,
        rate_limit_reset: int | None = None,
    ) -> None:
        self.category = category
        self.attempts = attempts
        self.status = status
        self.request_id = request_id
        self.documentation_url = documentation_url
        self.rate_limit_remaining = rate_limit_remaining
        self.rate_limit_reset = rate_limit_reset

        parts = [f"category={category}", f"attempts={attempts}"]
        if status is not None:
            parts.append(f"status={status}")
        if request_id is not None:
            parts.append(f"request_id={request_id}")
        if documentation_url is not None:
            parts.append(f"documentation_url={documentation_url}")
        if rate_limit_remaining is not None:
            parts.append(f"rate_limit_remaining={rate_limit_remaining}")
        if rate_limit_reset is not None:
            parts.append(f"rate_limit_reset={rate_limit_reset}")
        super().__init__("GitHub API request failed: " + ", ".join(parts))


class _NoRedirect(HTTPRedirectHandler):
    """Fail closed rather than allowing urllib to follow a remote redirect."""

    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> Request | None:
        del req, fp, code, msg, headers, newurl
        return None


def _nonempty_string(value: object, *, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\r" in value or "\n" in value:
        raise ValueError(f"{label} must be a nonempty header-safe string")
    return value


def _positive_timeout(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("timeout must be a positive number")
    timeout = float(value)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive number")
    return timeout


def _positive_page_bound(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _MAX_PAGES:
        raise ValueError(f"max_pages must be an integer from 1 through {_MAX_PAGES}")
    return value


def _origin(parts: SplitResult) -> tuple[str, str, int | None]:
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError("base_url has an invalid port") from error
    if parts.hostname is None:
        raise ValueError("base_url must include a host")
    return (parts.scheme.casefold(), parts.hostname.casefold(), port)


def _normalize_base_url(value: object) -> tuple[str, str, tuple[str, str, int | None]]:
    base_url = _nonempty_string(value, label="base_url")
    try:
        parts = urlsplit(base_url)
    except ValueError as error:
        raise ValueError("base_url is invalid") from error
    if (
        parts.scheme.casefold() not in {"http", "https"}
        or not parts.netloc
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise ValueError("base_url must be an absolute http(s) origin without credentials or query")
    origin = _origin(parts)
    path = parts.path.rstrip("/")
    normalized = urlunsplit((origin[0], parts.netloc, path, "", ""))
    return normalized, path, origin


def _headers_from(message: Message | None) -> dict[str, str]:
    if message is None:
        return {}
    return {name.casefold(): value for name, value in message.items()}


def _read_bounded(source: _Readable) -> bytes:
    body = source.read(_MAX_RESPONSE_BYTES + 1)
    if len(body) > _MAX_RESPONSE_BYTES:
        raise _ResponseTooLargeError
    return body


def _decode_json(body: bytes) -> object | None:
    if not body:
        return None
    try:
        value = json.loads(body.decode("utf-8"))
        _validate_json_depth(value)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise _ProtocolError from error
    return value


def _validate_json_depth(value: object) -> None:
    stack: list[tuple[object, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if isinstance(current, list):
            if depth >= _MAX_JSON_DEPTH:
                raise _ProtocolError
            items = cast(list[object], current)
            stack.extend((item, depth + 1) for item in items)
        elif isinstance(current, dict):
            if depth >= _MAX_JSON_DEPTH:
                raise _ProtocolError
            mapping = cast(dict[object, object], current)
            stack.extend((item, depth + 1) for item in mapping.values())


def _bounded_integer(headers: Mapping[str, str], name: str, maximum: int) -> int | None:
    value = headers.get(name)
    if value is None or len(value) > 20 or not value.isdecimal():
        return None
    parsed = int(value)
    if parsed > maximum:
        return None
    return parsed


def _request_id(headers: Mapping[str, str]) -> str | None:
    value = headers.get("x-github-request-id")
    if (
        value is None
        or len(value) > _MAX_REQUEST_ID_LENGTH
        or _REQUEST_ID_PATTERN.fullmatch(value) is None
    ):
        return None
    return value


def _documentation_url(body: bytes) -> str | None:
    try:
        payload = _decode_json(body)
    except _ProtocolError:
        return None
    if not isinstance(payload, dict):
        return None
    raw_payload = cast(dict[object, object], payload)
    value = raw_payload.get("documentation_url")
    if not isinstance(value, str) or len(value) > _MAX_DOCUMENTATION_URL_LENGTH:
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or parts.hostname != "docs.github.com"
        or port is not None
        or parts.username is not None
        or parts.password is not None
        or not parts.path.startswith("/")
    ):
        return None
    return urlunsplit(("https", "docs.github.com", parts.path, "", ""))


def _error_category(status: int, headers: Mapping[str, str]) -> str:
    if status == 422:
        return "validation"
    if status == 429 or headers.get("x-ratelimit-remaining") == "0":
        return "rate_limit"
    if 400 <= status < 500:
        return "client"
    if 500 <= status < 600:
        return "server"
    return "protocol"


def _split_link_header(value: str) -> tuple[str, ...]:
    parts: list[str] = []
    start = 0
    in_angle = False
    quote: str | None = None
    for index, character in enumerate(value):
        if quote is not None:
            if character == quote:
                quote = None
            continue
        if character in {"\"", "'"}:
            quote = character
        elif character == "<":
            in_angle = True
        elif character == ">":
            in_angle = False
        elif character == "," and not in_angle:
            parts.append(value[start:index])
            start = index + 1
    parts.append(value[start:])
    return tuple(parts)


def _next_link(value: str | None) -> str | None:
    if value is None:
        return None
    if len(value) > _MAX_LINK_HEADER_LENGTH:
        raise ValueError("link header is too long")
    for part in _split_link_header(value):
        match = re.match(r"\s*<([^>]*)>\s*(.*)\Z", part)
        if match is None:
            continue
        target, parameters = match.groups()
        for parameter in parameters.split(";"):
            name, separator, raw_value = parameter.strip().partition("=")
            if separator != "=" or name.casefold() != "rel":
                continue
            relation = raw_value.strip().strip("\"").casefold().split()
            if "next" in relation:
                return target
    return None


class GitHubClient:
    """A bounded synchronous JSON client with explicit dependency injection."""

    def __init__(
        self,
        *,
        token: str,
        base_url: str,
        timeout: float = _DEFAULT_TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        user_agent: str = _DEFAULT_USER_AGENT,
        api_version: str = _API_VERSION,
        max_pages: int = _MAX_PAGES,
    ) -> None:
        self._token = _nonempty_string(token, label="token")
        self._base_url, self._base_path, self._base_origin = _normalize_base_url(base_url)
        self._timeout = _positive_timeout(timeout)
        if not callable(sleep):
            raise ValueError("sleep must be callable")
        self._sleep = sleep
        if not callable(clock):
            raise ValueError("clock must be callable")
        self._clock = clock
        self._user_agent = _nonempty_string(user_agent, label="user_agent")
        self._api_version = _nonempty_string(api_version, label="api_version")
        self._max_pages = _positive_page_bound(max_pages)
        self._opener: OpenerDirector = build_opener(ProxyHandler({}), _NoRedirect())

    def get_json(self, path: str) -> object | None:
        """Perform one bounded GET and return JSON or ``None`` for 204."""
        return self._request_json("GET", self._url_for_path(path), body=None).data

    def get_paginated(self, path: str) -> list[object]:
        """Follow same-origin ``rel=next`` links in wire order up to ``max_pages``."""
        current_url = self._url_for_path(path)
        visited: set[str] = set()
        items: list[object] = []
        for page_index in range(self._max_pages):
            if current_url in visited:
                raise self._error(category="pagination", attempts=0)
            visited.add(current_url)
            response = self._request_json("GET", current_url, body=None)
            data = response.data
            if data is not None:
                if not isinstance(data, list):
                    raise self._error(
                        category="pagination",
                        attempts=1,
                        status=response.status,
                        headers=response.headers,
                    )
                items.extend(cast(list[object], data))
            try:
                link = _next_link(response.headers.get("link"))
            except ValueError:
                raise self._error(
                    category="pagination",
                    attempts=1,
                    status=response.status,
                    headers=response.headers,
                ) from None
            if link is None:
                return items
            if page_index + 1 >= self._max_pages:
                raise self._error(
                    category="pagination",
                    attempts=1,
                    status=response.status,
                    headers=response.headers,
                )
            current_url = self._url_for_next_link(link)
        raise self._error(category="pagination", attempts=0)

    def post_json(self, path: str, payload: object) -> object | None:
        """Perform one bounded POST with a canonical JSON body."""
        response = self._request_json(
            "POST", self._url_for_path(path), body=self._encode_json(payload)
        )
        return response.data

    def patch_json(self, path: str, payload: object) -> object | None:
        """Perform one bounded PATCH with a canonical JSON body."""
        response = self._request_json(
            "PATCH", self._url_for_path(path), body=self._encode_json(payload)
        )
        return response.data

    def delete(self, path: str) -> None:
        """Perform one bounded DELETE and discard any response representation."""
        self._request_json("DELETE", self._url_for_path(path), body=None)

    def _url_for_path(self, path: object) -> str:
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            raise ValueError("path must be an absolute relative path")
        if "\r" in path or "\n" in path:
            raise ValueError("path contains an unsafe control character")
        try:
            parts = urlsplit(path)
        except ValueError as error:
            raise ValueError("path is invalid") from error
        if parts.scheme or parts.netloc or parts.fragment:
            raise ValueError("path must not select another origin or fragment")
        base_parts = urlsplit(self._base_url)
        return urlunsplit(
            (
                self._base_origin[0],
                base_parts.netloc,
                self._base_path + parts.path,
                parts.query,
                "",
            )
        )

    def _url_for_next_link(self, link: object) -> str:
        if not isinstance(link, str) or not link or "\r" in link or "\n" in link:
            raise self._error(category="pagination", attempts=0)
        try:
            joined = urlsplit(urljoin(self._base_url + "/", link))
            origin = _origin(joined)
        except ValueError:
            raise self._error(category="pagination", attempts=0) from None
        if (
            joined.username is not None
            or joined.password is not None
            or joined.fragment
            or origin != self._base_origin
            or (self._base_path and not joined.path.startswith(self._base_path + "/"))
        ):
            raise self._error(category="pagination", attempts=0)
        return urlunsplit((origin[0], joined.netloc, joined.path, joined.query, ""))

    def _encode_json(self, payload: object) -> bytes:
        try:
            return json.dumps(
                payload,
                allow_nan=False,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError) as error:
            raise ValueError("payload must be JSON encodable") from error

    def _headers(self, *, has_json_body: bool) -> dict[str, str]:
        headers = {
            "Accept": _ACCEPT,
            "Authorization": f"Bearer {self._token}",
            "User-Agent": self._user_agent,
            "X-GitHub-Api-Version": self._api_version,
        }
        if has_json_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _request_json(self, method: str, url: str, *, body: bytes | None) -> _Response:
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            headers: Mapping[str, str] = {}
            raw_body = b""
            status = 0
            request = Request(
                url,
                data=body,
                headers=self._headers(has_json_body=body is not None),
                method=method,
            )
            try:
                response = self._opener.open(request, timeout=self._timeout)
                try:
                    headers = _headers_from(response.headers)
                    raw_body = _read_bounded(response)
                    status = response.status
                finally:
                    response.close()
            except HTTPError as error:
                headers = _headers_from(error.headers)
                try:
                    raw_body = _read_bounded(error)
                except _ResponseTooLargeError:
                    raise self._error(
                        category="response",
                        attempts=attempt,
                        status=error.code,
                        headers=headers,
                    ) from None
                if error.code in _RETRYABLE_STATUSES and method not in _REPLAY_SAFE_METHODS:
                    raise self._error(
                        category="uncertain",
                        attempts=attempt,
                        status=error.code,
                        headers=headers,
                        body=raw_body,
                    ) from None
                if error.code in _RETRYABLE_STATUSES and attempt < _MAX_ATTEMPTS:
                    delay = self._retry_delay(
                        headers,
                        attempt,
                        rate_limited=error.code == 429,
                    )
                    if delay is None:
                        raise self._error(
                            category=_error_category(error.code, headers),
                            attempts=attempt,
                            status=error.code,
                            headers=headers,
                            body=raw_body,
                        ) from None
                    self._sleep(delay)
                    continue
                raise self._error(
                    category=_error_category(error.code, headers),
                    attempts=attempt,
                    status=error.code,
                    headers=headers,
                    body=raw_body,
                ) from None
            except TimeoutError:
                if method not in _REPLAY_SAFE_METHODS:
                    raise self._error(category="uncertain", attempts=attempt) from None
                if attempt < _MAX_ATTEMPTS:
                    self._sleep(self._retry_delay({}, attempt, rate_limited=False) or 0.0)
                    continue
                raise self._error(category="timeout", attempts=attempt) from None
            except (URLError, OSError):
                if method not in _REPLAY_SAFE_METHODS:
                    raise self._error(category="uncertain", attempts=attempt) from None
                if attempt < _MAX_ATTEMPTS:
                    self._sleep(self._retry_delay({}, attempt, rate_limited=False) or 0.0)
                    continue
                raise self._error(category="connection", attempts=attempt) from None
            except _ResponseTooLargeError:
                raise self._error(
                    category="response",
                    attempts=attempt,
                    status=status,
                    headers=headers,
                ) from None

            if not 200 <= status < 300:
                raise self._error(
                    category=_error_category(status, headers),
                    attempts=attempt,
                    status=status,
                    headers=headers,
                    body=raw_body,
                )
            if status == 204:
                return _Response(status=status, headers=headers, data=None)
            try:
                data = _decode_json(raw_body)
            except _ProtocolError:
                raise self._error(
                    category="protocol", attempts=attempt, status=status, headers=headers
                ) from None
            return _Response(status=status, headers=headers, data=data)
        raise self._error(category="connection", attempts=_MAX_ATTEMPTS)

    def _retry_delay(
        self,
        headers: Mapping[str, str],
        attempt: int,
        *,
        rate_limited: bool,
    ) -> float | None:
        retry_after = headers.get("retry-after")
        if retry_after is not None and len(retry_after) <= 20:
            try:
                delay = float(retry_after)
            except ValueError:
                delay = -1.0
            if math.isfinite(delay) and delay >= 0:
                if delay > _MAX_RETRY_DELAY_SECONDS:
                    return None
                return delay
        if headers.get("x-ratelimit-remaining") == "0":
            reset = _bounded_integer(headers, "x-ratelimit-reset", _MAX_RATE_RESET_VALUE)
            if reset is not None:
                try:
                    now = float(self._clock())
                except (TypeError, ValueError, OverflowError):
                    return None
                if not math.isfinite(now):
                    return None
                delay = max(0.0, float(reset) - now)
                if delay > _MAX_RETRY_DELAY_SECONDS:
                    return None
                return delay
        if rate_limited:
            return _MAX_RETRY_DELAY_SECONDS
        return min(float(2 ** (attempt - 1)), _MAX_RETRY_DELAY_SECONDS)

    def _error(
        self,
        *,
        category: str,
        attempts: int,
        status: int | None = None,
        headers: Mapping[str, str] | None = None,
        body: bytes = b"",
    ) -> GitHubApiError:
        bounded_headers = headers or {}
        return GitHubApiError(
            category=category,
            attempts=attempts,
            status=status,
            request_id=_request_id(bounded_headers),
            documentation_url=_documentation_url(body),
            rate_limit_remaining=_bounded_integer(
                bounded_headers, "x-ratelimit-remaining", _MAX_RATE_LIMIT_VALUE
            ),
            rate_limit_reset=_bounded_integer(
                bounded_headers, "x-ratelimit-reset", _MAX_RATE_RESET_VALUE
            ),
        )


__all__ = ["GitHubApiError", "GitHubClient"]
