"""A small stand-in for ross_shopping_list, with the same operations contract.

It exists to test the platform before the real image is ready, and to break on purpose:
FAULT_ERROR_RATE makes that share of the pages answer 500 while the probes stay healthy.
"""

import hmac
import json
import os
import random
import sys
import time
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import Counter, Histogram, generate_latest

from manage import MIGRATIONS

DATABASE_URL = os.environ["DATABASE_URL"]
METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "")
ERROR_RATE = float(os.environ.get("FAULT_ERROR_RATE", "0"))
PLATFORM_PATHS = ("/healthz", "/readyz", "/metrics")

requests = Counter("http_requests_total", "Requests", ["method", "route", "status"])
duration = Histogram("http_request_duration_seconds", "Duration", ["method", "route"])

provider = TracerProvider()
if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("stand-in")


def query(statement: str):
    with (
        tracer.start_as_current_span("db", attributes={"db.query.text": statement}),
        psycopg.connect(
            DATABASE_URL, connect_timeout=3, options="-c statement_timeout=10000"
        ) as db,
    ):
        return db.execute(statement).fetchone()


def ready() -> tuple[int, str]:
    try:
        newest = query("SELECT max(id) FROM migration")[0]
    except psycopg.Error as error:
        return 503, type(error).__name__
    return (200, "ready") if newest and newest >= max(MIGRATIONS) else (503, "migrations pending")


def visit() -> tuple[int, str]:
    if random.random() < ERROR_RATE:
        return 500, "fault injected"
    try:
        number = query("INSERT INTO visit DEFAULT VALUES RETURNING id")[0]
    except psycopg.Error as error:
        return 503, type(error).__name__
    return 200, f"visit {number}"


def respond(environ) -> tuple[int, str]:
    path = environ["PATH_INFO"]
    if path == "/healthz":
        return 200, "ok"
    if path == "/readyz":
        return ready()
    if path == "/metrics":
        expected = f"Bearer {METRICS_TOKEN}"
        if not METRICS_TOKEN:
            return 404, ""
        if not hmac.compare_digest(environ.get("HTTP_AUTHORIZATION", ""), expected):
            return 401, ""
        return 200, generate_latest().decode()
    return visit() if path == "/" else (404, "not found")


def app(environ, start_response):
    method, path = environ["REQUEST_METHOD"], environ["PATH_INFO"]
    if path in PLATFORM_PATHS:
        status, body = respond(environ)
    else:
        route = path if path == "/" else "unmatched"
        parent = TraceContextTextMapPropagator().extract(
            {"traceparent": environ.get("HTTP_TRACEPARENT", "")}
        )
        started = time.perf_counter()
        with tracer.start_as_current_span(f"{method} {route}", context=parent) as span:
            status, body = respond(environ)
            span.set_attribute("http.response.status_code", status)
            trace_id = format(span.get_span_context().trace_id, "032x")
        elapsed = time.perf_counter() - started
        requests.labels(method, route, status).inc()
        duration.labels(method, route).observe(elapsed)
        record = {
            "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": "ERROR" if status >= 500 else "INFO",
            "logger": "request",
            "message": f"{method} {route} {status}",
            "status": status,
            "duration_ms": round(elapsed * 1000, 1),
            "request_id": environ.get("HTTP_X_REQUEST_ID") or uuid4().hex,
            "trace_id": trace_id,
        }
        print(json.dumps(record), file=sys.stdout, flush=True)
    start_response(f"{status} -", [("content-type", "text/plain; charset=utf-8")])
    return [body.encode()]
