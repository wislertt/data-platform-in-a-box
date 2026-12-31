"""Polaris's REST APIs, as one principal."""

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

NOT_FOUND = 404
TIMEOUT_SECONDS = 30


class PolarisError(Exception):
    """A request Polaris refused, or did not answer: then `status` is None."""

    def __init__(self, message: str, status: int | None) -> None:
        super().__init__(message)
        self.status = status


def _send(request: urllib.request.Request) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        # the path and status only: a request body may hold a secret, and Polaris may echo it
        raise PolarisError(
            f"{request.method} {request.selector}: {error.code} {error.reason}",
            error.code,
        ) from None
    except (OSError, http.client.HTTPException) as error:
        raise PolarisError(
            f"{request.method} {request.selector}: no answer from Polaris ({error})",
            None,
        ) from None
    return json.loads(raw) if raw else {}


def token(url: str, client_id: str, client_secret: str) -> str:
    """An access token with every role of the principal."""
    form = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": "PRINCIPAL_ROLE:ALL",
    }
    request = urllib.request.Request(
        f"{url}/api/catalog/v1/oauth/tokens",
        data=urllib.parse.urlencode(form).encode(),
        method="POST",
    )
    return _send(request)["access_token"]


class PolarisApi:
    def __init__(self, url: str, client_id: str, client_secret: str) -> None:
        self.url = url
        self._token = token(url, client_id, client_secret)

    def call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.url}{path}",
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        return _send(request)

    def find(self, path: str) -> dict[str, Any] | None:
        """What is at `path`, or None when there is nothing."""
        try:
            return self.call("GET", path)
        except PolarisError as error:
            if error.status == NOT_FOUND:
                return None
            raise
