"""Constant traffic against the ingress, recording what happened to every request."""

import http.client
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Request:
    path: str
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    body: str | None = None
    write_id: str | None = None  # what must exist afterwards if the answer was a success


@dataclass(frozen=True)
class Sample:
    at: float
    seconds: float
    outcome: str  # an HTTP status, or the name of the exception
    write_id: str | None = None

    @property
    def failed(self) -> bool:
        return not self.outcome.startswith(("2", "3"))


class Client:
    """Opens one connection per request, so a broken connection cannot hide or multiply failures."""

    def __init__(self, host: str, port: int, ca: str, timeout: float = 5):
        self.host, self.port, self.timeout = host, port, timeout
        self.tls = ssl.create_default_context(cafile=ca)

    def send(self, request: Request) -> tuple[int, bytes]:
        connection = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout)
        try:
            # Always the local address, whatever the resolver says about .localhost.
            raw = socket.create_connection(("127.0.0.1", self.port), timeout=self.timeout)
            connection.sock = self.tls.wrap_socket(raw, server_hostname=self.host)
            connection.request(request.method, request.path, request.body, request.headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()


class Application(Protocol):
    """What the traffic needs to know about the application that receives it."""

    client: Client

    def next(self, number: int) -> Request: ...


class Load:
    """Requests start on schedule even when answers are late, so an outage is not under-counted."""

    def __init__(self, application: Application, per_second: int):
        self.client, self.application = application.client, application
        self.interval = 1 / per_second
        self.samples: list[Sample] = []
        self.stopping = threading.Event()
        self.threads: list[threading.Thread] = []

    def request(self, number: int) -> None:
        request = self.application.next(number)
        started = time.time()
        try:
            outcome = str(self.client.send(request)[0])
        except (OSError, http.client.HTTPException) as error:
            outcome = type(error).__name__
        self.samples.append(Sample(started, time.time() - started, outcome, request.write_id))

    def run(self) -> None:
        due = time.monotonic()
        while not self.stopping.is_set():
            thread = threading.Thread(target=self.request, args=(len(self.threads),), daemon=True)
            thread.start()
            self.threads.append(thread)
            due += self.interval
            self.stopping.wait(max(0, due - time.monotonic()))

    def __enter__(self) -> "Load":
        self.runner = threading.Thread(target=self.run, daemon=True)
        self.runner.start()
        return self

    def __exit__(self, *_) -> None:
        self.stopping.set()
        self.runner.join()
        for thread in self.threads:
            thread.join(self.client.timeout + 1)
