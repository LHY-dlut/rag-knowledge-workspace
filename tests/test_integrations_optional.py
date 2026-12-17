import asyncio
import base64
import json
import re
import sys
from datetime import datetime, timedelta

import httpx
import pytest

from app import mcp_server, mcp_tools, observability


async def test_real_mcp_stdio(monkeypatch):
    spawn = asyncio.create_subprocess_exec
    children = []

    async def observe_spawn(*args, **kwargs):
        assert args[0] == sys.executable and args[-2:] == ("-m", "app.mcp_server")
        assert set(kwargs["env"]) <= {"SystemRoot"}
        child = await spawn(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setenv("MCP_TEST_CREDENTIAL", "never-forward")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", observe_spawn)
    call = mcp_tools.call_mcp_tool
    assert await call("calculator", {"expression": "(3+4)*6"}) == "42"
    utc = datetime.fromisoformat(await call("current_time", {"timezone": "UTC"}))
    assert utc.utcoffset() == timedelta(0)
    with pytest.raises(ValueError, match="工具执行失败"):
        await call("calculator", {"expression": "1/0"})
    assert len(children) == 3 and all(child.returncode == 0 for child in children)


async def test_mcp_rejects_unknown_and_invalid_arguments_before_spawn(monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("invalid arguments reached subprocess")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", unexpected)
    for name, arguments in (
        ("search_knowledge", {}),
        ("shell", {"command": "invalid"}),
        ("current_time", {"timezone": "Europe/London"}),
        ("calculator", {"expression": "2+2", "extra": True}),
    ):
        with pytest.raises(ValueError):
            await mcp_tools.call_mcp_tool(name, arguments)


async def test_mcp_timeout_reaps_child(monkeypatch):
    children = []

    async def stalled(process, name, arguments):
        children.append(process)
        await asyncio.Event().wait()

    monkeypatch.setattr(mcp_tools, "_exchange", stalled)
    monkeypatch.setattr(mcp_tools, "_TIMEOUT", 0.5)
    with pytest.raises(TimeoutError, match="MCP"):
        await mcp_tools.call_mcp_tool("current_time", {})
    assert children and children[0].returncode is not None


def test_mcp_protocol_and_server_side_validation():
    session = mcp_server._Session()

    def rpc(idx, method, **params):
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        if idx is not None:
            request["id"] = idx
        return session.handle(json.dumps(request).encode())

    assert session.handle(b"{")["error"]["code"] == -32700
    init = rpc(
        "init",
        "initialize",
        protocolVersion="2025-11-25",
        clientInfo={"name": "test", "version": "1"},
        capabilities={},
    )
    assert init["id"] == "init" and init["result"]["protocolVersion"] == "2025-11-25"
    assert "error" in rpc(1, "tools/list")
    assert rpc(None, "notifications/initialized") is None
    tools = rpc(2, "tools/list")["result"]["tools"]
    assert {tool["name"] for tool in tools} == {
        "calculator",
        "current_time",
        "days_between",
        "convert_unit",
    }
    assert all(not tool["inputSchema"]["additionalProperties"] for tool in tools)
    assert rpc(3, "unknown")["error"]["code"] == -32601
    assert rpc(4, "tools/call", name="shell")["error"]["code"] == -32602
    invalid = rpc(5, "tools/call", name="current_time", arguments={"timezone": "private"})
    assert invalid["result"]["isError"] and "private" not in str(invalid)
    bad = rpc(6, "tools/call", name="calculator", arguments={"expression": "sum([1])"})
    assert bad["result"]["isError"]


@pytest.fixture
def langfuse(monkeypatch):
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://telemetry.test/")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-secret")
    requests = []
    client = httpx.AsyncClient

    def respond(request):
        requests.append(request)
        if request.url.host == "localhost":
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json={})

    def mock_client(**kwargs):
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        assert 0 < kwargs["timeout"] <= 1
        return client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    return requests


async def _export(**changes):
    fields = dict(
        run_id="private-run", node="supervisor", ordinal=1, elapsed_ms=12, status="completed"
    )
    await observability.record_span(**(fields | changes))


async def test_langfuse_otlp_trace_and_data_minimization(langfuse):
    await _export()
    await _export(ordinal=2, node="authorize", status="failed")
    await _export(run_id="different-run")
    assert len(langfuse) == 3
    spans = []
    for request in langfuse:
        assert request.method == "POST"
        assert request.url == "https://telemetry.test/api/public/otel/v1/traces"
        assert request.headers["x-langfuse-ingestion-version"] == "4"
        assert request.headers["authorization"] == (
            "Basic " + base64.b64encode(b"test-public:test-secret").decode()
        )
        assert not any(
            term in request.content
            for term in (b"test-public", b"test-secret", b"private-run", b"input", b"output")
        )
        scope = json.loads(request.content)["resourceSpans"][0]["scopeSpans"][0]
        span = scope["spans"][0]
        assert re.fullmatch("[0-9a-f]{32}", span["traceId"])
        assert re.fullmatch("[0-9a-f]{16}", span["spanId"])
        assert int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"]) == 12_000_000
        spans.append(span)
    first, second, third = spans
    assert first["traceId"] == second["traceId"] != third["traceId"]
    assert first["spanId"] == second["parentSpanId"] != second["spanId"]
    assert first["status"]["code"] == 1 and second["status"]["code"] == 2
    assert second["name"] == "authorize"
    assert {a["key"]: a["value"]["stringValue"] for a in second["attributes"]} == {
        "langfuse.observation.metadata.ordinal": "2",
        "langfuse.observation.metadata.elapsed_ms": "12",
        "langfuse.observation.metadata.status": "failed",
    }


async def test_langfuse_disabled_on_missing_config_or_untrusted_input(langfuse, monkeypatch):
    for key in ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        with monkeypatch.context() as temporary:
            temporary.delenv(key)
            await _export()
    await _export(status="private exception")
    await _export(node="private user input")
    for url in ("http://remote.test", "https://user:pass@remote.test", "https://[invalid"):
        monkeypatch.setenv("LANGFUSE_BASE_URL", url)
        await _export()
    assert not langfuse


async def test_langfuse_local_transport_failure_is_nonfatal(langfuse, monkeypatch):
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://localhost:3000")
    await _export()
    assert len(langfuse) == 1


async def test_langfuse_timeout_preserves_cancellation(langfuse, monkeypatch):
    started = asyncio.Event()

    async def stalled(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(httpx.MockTransport, "handle_async_request", stalled)
    monkeypatch.setattr(observability, "_TIMEOUT", 0.05)
    await asyncio.wait_for(_export(), timeout=1)
    assert started.is_set()
    started.clear()
    task = asyncio.create_task(_export())
    await asyncio.wait_for(started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
