"""A client for version 1 of the AnkiConnect add-on's API.

See https://github.com/FooSoft/anki-connect/blob/master/API_V1.md
"""

import http.client
import itertools
import json
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from hanky.errors import (
    AnkiConnectAuthenticationError,
    AnkiConnectError,
    AnkiConnectOutdatedError,
    AnkiConnectUnreachableError,
    ConfigError,
)

_TIMEOUT_SECONDS = 30

# how long to wait for work AnkiConnect does in the background
_OPERATION_TIMEOUT_SECONDS = 300

# the largest request AnkiConnect accepts
MAX_REQUEST_BYTES = 16 * 1024 * 1024

_UNKNOWN_METHOD = -32601


class AnkiConnectClient:
    """Calls AnkiConnect's methods, turning every failure into an
    :class:`~hanky.errors.AnkiConnectError`. Never retries."""

    def __init__(self, url: str, api_key: str) -> None:
        """
        Args:
            url: where AnkiConnect is listening, without the path of the api
            api_key: the key AnkiConnect is protected with, empty if it isn't
        """
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ConfigError(
                f"'{url}' is not a valid AnkiConnect URL. It should look like "
                f"'http://127.0.0.1:8765'."
            )
        api_key = api_key.strip()
        if not (api_key.isascii() and api_key.isprintable()):
            # says nothing about the key itself, as it is a secret
            raise ConfigError(
                "The AnkiConnect API key contains characters which can't be sent. "
                "Use only unaccented letters, digits and punctuation."
            )
        self._url = url
        self._endpoint = url.rstrip("/") + "/api/v1"
        self._headers = {"Content-Type": "application/json"}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"
        self._request_ids = itertools.count(1)
        # an http proxy set in the environment can't reach anki on this machine,
        # and shouldn't be sent the user's cards
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method: str, **params: Any) -> Any:
        """Call a method and return its result.

        Raises:
            AnkiConnectError: or one of its subclasses, if there is no result
        """
        request_id = next(self._request_ids)
        reply = self._post(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )

        error = reply.get("error")
        if error is not None:
            if error.get("code") == _UNKNOWN_METHOD:
                raise self._outdated()
            raise _failed(method, error)
        if reply.get("id") != request_id or "result" not in reply:
            raise AnkiConnectError(
                f"AnkiConnect sent a reply to '{method}' that doesn't match the request."
            )
        return reply["result"]

    def wait_for(self, operation: dict) -> Any:
        """Wait for work AnkiConnect does in the background to finish.

        Args:
            operation: what the method which started the work returned

        Raises:
            AnkiConnectError: the work failed, or didn't finish in time
        """
        method = operation["method"]
        deadline = time.monotonic() + _OPERATION_TIMEOUT_SECONDS
        delay = 0.01
        while True:
            try:
                status = self.call(
                    "operations.get", operationId=operation["operationId"]
                )
            except AnkiConnectError as e:
                if e.error_type == "notFound":
                    raise AnkiConnectUnreachableError(
                        "Anki was restarted while AnkiConnect was working."
                    ) from e
                raise
            if status["state"] == "succeeded":
                return status["result"]
            if status["state"] in ("failed", "cancelled"):
                raise _failed(method, status["error"])
            if time.monotonic() >= deadline:
                raise AnkiConnectUnreachableError(
                    f"AnkiConnect did not finish '{method}' in time."
                )
            time.sleep(delay)
            delay = min(delay * 2, 1)

    def _post(self, body: dict) -> dict:
        request = urllib.request.Request(
            self._endpoint,
            json.dumps(body).encode("utf-8"),
            headers=self._headers,
            method="POST",
        )
        try:
            with self._opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
                content = response.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise AnkiConnectAuthenticationError(
                    "AnkiConnect rejected the API key. Set ANKI_CONNECT_API_KEY in "
                    "your config, or the api_key argument of AnkiConnectLoader, to "
                    "the apiKey in the add-on's settings."
                ) from e
            if e.code == 404:
                raise self._outdated() from e
            raise AnkiConnectError(
                f"AnkiConnect rejected the request (HTTP {e.code} {e.reason})."
            ) from e
        except (OSError, http.client.HTTPException) as e:
            # urllib wraps some errors in one which says less
            reason = getattr(e, "reason", e)
            raise AnkiConnectUnreachableError(
                f"Could not reach AnkiConnect at {self._url} ({reason}). Check that Anki "
                f"is running, and that the AnkiConnect add-on is installed and "
                f"enabled."
            ) from e

        try:
            reply = json.loads(content)
        except ValueError as e:
            raise self._outdated() from e
        # releases from before the v1 api answer on any path, in their own format
        if not isinstance(reply, dict) or "jsonrpc" not in reply:
            raise self._outdated()
        return reply

    def _outdated(self) -> AnkiConnectOutdatedError:
        return AnkiConnectOutdatedError(
            f"The server at {self._url} does not offer version 1 of the "
            f"AnkiConnect API. Update the AnkiConnect add-on in Anki, then "
            f"restart Anki."
        )


def _failed(method: str, error: dict) -> AnkiConnectError:
    data = error.get("data") or {}
    return AnkiConnectError(
        f"AnkiConnect could not complete '{method}': {error.get('message')}",
        error_type=data.get("type"),
    )
