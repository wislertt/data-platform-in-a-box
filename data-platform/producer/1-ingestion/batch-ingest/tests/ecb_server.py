"""A local stand-in for the ECB data API."""

import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CSV = Path(__file__).parent / "ecb.csv"


class EcbServer:
    def __init__(self) -> None:
        self.url = ""
        self.status = 200
        self.body = CSV.read_bytes()
        # send half of the announced bytes, then close
        self.cut = False
        # how many requests to close without an answer
        self.drop = 0
        # where a redirect status sends the client
        self.location = ""
        # keep every request waiting instead of answering
        self.stall = False
        self.released = threading.Event()
        self.requests: list[tuple[str, dict[str, str]]] = []

    @classmethod
    @contextmanager
    def running(cls) -> Generator[EcbServer]:
        fake = cls()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                fake.requests.append((self.path, dict(self.headers)))
                if fake.stall:
                    fake.released.wait(2)
                    return
                if fake.drop:
                    fake.drop -= 1
                    return
                self.send_response(fake.status)
                if fake.location:
                    self.send_header("Location", fake.location)
                self.send_header("Content-Length", str(len(fake.body)))
                self.end_headers()
                sent = fake.body[: len(fake.body) // 2] if fake.cut else fake.body
                self.wfile.write(sent)

            def log_message(self, format: str, *args: object) -> None:
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = threading.Thread(
                target=http.serve_forever,
                kwargs={"poll_interval": 0.01},
                daemon=True,
            )
            thread.start()
            fake.url = f"http://127.0.0.1:{http.server_port}/data"
            try:
                yield fake
            finally:
                fake.released.set()
                http.shutdown()
                thread.join()
