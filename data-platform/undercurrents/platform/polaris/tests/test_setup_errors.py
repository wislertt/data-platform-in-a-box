"""What setup says when Polaris refuses or dies, against a stand-in server."""

import json
import threading
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar, override

import pytest
from platform_kit.naming import load_platform_config

from polaris import PolarisError, setup


class StandIn(BaseHTTPRequestHandler):
    """A Polaris whose root principal can log in and has no grants."""

    dies = False

    def _answer(self, status: int, body: dict[str, str]) -> None:
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self) -> None:
        if not self.dies:
            self._answer(404, {})

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.endswith("/oauth/tokens"):
            self._answer(200, {"access_token": "none"})
        else:
            self._answer(403, {})

    @override
    def log_message(self, format: str, *args: object) -> None:
        pass


class LoginsFail(BaseHTTPRequestHandler):
    """A Polaris with everything in it, where only root still gets a token."""

    status = 503
    posted: ClassVar[list[str]] = []

    def _answer(self, status: int, body: dict[str, Any]) -> None:
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self) -> None:
        self._answer(
            200, {"storageConfigInfo": {}, "properties": {}, "entityVersion": 1}
        )

    def do_PUT(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self._answer(200, {})

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.posted.append(self.path)
        if self.path.endswith("/oauth/tokens") and b"client_id=root" not in body:
            self._answer(self.status, {})
        else:
            self._answer(200, {"access_token": "none"})

    @override
    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serving(handler: type[BaseHTTPRequestHandler]) -> Generator[str]:
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def url() -> Iterator[str]:
    with serving(StandIn) as address:
        yield address


def test_a_root_without_grants_gets_the_way_out(url: str) -> None:
    with pytest.raises(PolarisError) as refused:
        setup(url, load_platform_config(), "d")
    assert "403" in str(refused.value)
    assert "drop schema polaris_schema cascade" in str(refused.value)
    assert "payments" in str(refused.value)


def test_a_polaris_that_dies_during_setup_is_a_polaris_error(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(StandIn, "dies", True)
    with pytest.raises(PolarisError, match="GET /api/management/v1/catalogs/pay"):
        setup(url, load_platform_config(), "d")


def test_a_polaris_that_is_not_there_is_a_polaris_error() -> None:
    with pytest.raises(PolarisError, match="oauth/tokens"):
        setup("http://127.0.0.1:1", load_platform_config(), "d")


@pytest.mark.parametrize("status", [400, 429, 500, 503])
def test_a_failed_login_check_does_not_reset_the_principal(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    monkeypatch.setattr(LoginsFail, "status", status)
    monkeypatch.setattr(LoginsFail, "posted", [])
    with (
        serving(LoginsFail) as url,
        pytest.raises(PolarisError, match=f"oauth/tokens: {status}"),
    ):
        setup(url, load_platform_config(), "d")
    assert not [path for path in LoginsFail.posted if path.endswith("/reset")]
