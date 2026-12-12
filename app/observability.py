"""Opt-in Langfuse OTLP/HTTP export of graph timing metadata only."""

import asyncio
import hashlib
import os
import time

import httpx

_NODES = {
    "route",
    "supervisor",
    "authorize",
    "rewrite",
    "retrieve",
    "grade",
    "generate",
    "check",
    "fallback",
    "tool",
}
_TIMEOUT = 0.5


def _endpoint(base_url: str) -> httpx.URL | None:
    base = httpx.URL(base_url)
    if not base.host or "%" in base.host or base.userinfo or base.query or base.fragment:
        return None
    local = base.host in {"localhost", "127.0.0.1", "::1"}
    if base.scheme != "https" and not (local and base.scheme == "http"):
        return None
    return base.copy_with(path=base.path.rstrip("/") + "/api/public/otel/v1/traces")


def _payload(run_id: str, node: str, ordinal: int, elapsed_ms: int, status: str) -> dict:
    # Stable identifiers allow one request per node without retaining run state.
    trace_id = hashlib.sha256(run_id.encode()).hexdigest()[:32]

    def span_id(index: int) -> str:
        return hashlib.sha256(f"{trace_id}:{index}".encode()).hexdigest()[:16]

    end = time.time_ns()
    metadata = {"ordinal": ordinal, "elapsed_ms": elapsed_ms, "status": status}
    span = {
        "traceId": trace_id,
        "spanId": span_id(ordinal),
        "name": node,
        "kind": 1,
        "startTimeUnixNano": str(end - elapsed_ms * 1_000_000),
        "endTimeUnixNano": str(end),
        "status": {"code": 1 if status == "completed" else 2},
        "attributes": [
            {"key": f"langfuse.observation.metadata.{key}", "value": {"stringValue": str(value)}}
            for key, value in metadata.items()
        ],
    }
    if ordinal > 1:
        span["parentSpanId"] = span_id(1)
    scope = {"scope": {"name": "inkseek-rag"}, "spans": [span]}
    return {"resourceSpans": [{"resource": {}, "scopeSpans": [scope]}]}


async def record_span(
    *, run_id: str, node: str, ordinal: int, elapsed_ms: int, status: str
) -> None:
    """Best-effort export. No free-form graph inputs, outputs or exception details."""
    try:
        base = os.getenv("LANGFUSE_BASE_URL", "").strip()
        public = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
        secret = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
        if not (base and public and secret and run_id):
            return
        endpoint = _endpoint(base)
        if (
            not endpoint
            or node not in _NODES
            or status not in {"completed", "failed"}
            or type(ordinal) is not int
            or ordinal < 1
            or type(elapsed_ms) is not int
            or elapsed_ms < 0
        ):
            return
        body = _payload(run_id, node, ordinal, elapsed_ms, status)
        async with (
            asyncio.timeout(_TIMEOUT),
            httpx.AsyncClient(timeout=_TIMEOUT, trust_env=False, follow_redirects=False) as client,
        ):
            response = await client.post(
                endpoint,
                auth=(public, secret),
                headers={"x-langfuse-ingestion-version": "4"},
                json=body,
            )
            response.raise_for_status()
    except Exception:
        # Telemetry failures must never replace a graph result or the original error.
        return
