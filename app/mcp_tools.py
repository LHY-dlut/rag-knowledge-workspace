"""Short-lived MCP stdio client for the two bundled, side-effect-free tools."""

import asyncio
import json
import os
import sys
from contextlib import suppress
from pathlib import Path

from app.tools import CalculatorArguments, ClockArguments

PROTOCOL_VERSION = "2025-11-25"
ARGUMENTS = {"calculator": CalculatorArguments, "current_time": ClockArguments}
_TIMEOUT = 5.0


async def _send(process, method, params, request_id=None):
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if request_id is not None:
        message["id"] = request_id
    process.stdin.write(json.dumps(message).encode() + b"\n")
    await process.stdin.drain()
    if request_id is None:
        return
    line = await process.stdout.readline()
    if not line:
        raise RuntimeError("MCP 服务提前退出")
    response = json.loads(line.decode("utf-8"))
    if (
        not isinstance(response, dict)
        or response.get("jsonrpc") != "2.0"
        or type(response.get("id")) is not int
        or response["id"] != request_id
        or "error" in response
        or not isinstance(response.get("result"), dict)
    ):
        raise RuntimeError("MCP 服务返回无效响应或协议错误")
    return response["result"]


async def _exchange(process, name, arguments):
    info = await _send(
        process,
        "initialize",
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "inkseek-rag", "version": "0.1.0"},
        },
        1,
    )
    capabilities = info.get("capabilities")
    if (
        info.get("protocolVersion") != PROTOCOL_VERSION
        or not isinstance(capabilities, dict)
        or not isinstance(capabilities.get("tools"), dict)
    ):
        raise RuntimeError("MCP 服务协议版本或工具能力不匹配")
    await _send(process, "notifications/initialized", {})
    tools = (await _send(process, "tools/list", {}, 2)).get("tools")
    if not isinstance(tools, list) or not any(
        isinstance(tool, dict) and tool.get("name") == name for tool in tools
    ):
        raise RuntimeError("MCP 服务未提供指定工具")
    result = await _send(process, "tools/call", {"name": name, "arguments": arguments}, 3)
    if result.get("isError") is True:
        raise ValueError("MCP 工具执行失败")
    content = result.get("content")
    if (
        result.get("isError", False) is not False
        or not isinstance(content, list)
        or len(content) != 1
        or not isinstance(content[0], dict)
        or content[0].get("type") != "text"
        or not isinstance(content[0].get("text"), str)
    ):
        raise RuntimeError("MCP 工具返回无效结果")
    return content[0]["text"]


async def _close(process):
    process.stdin.close()
    try:
        async with asyncio.timeout(0.5):
            await process.wait()
    except TimeoutError:
        pass
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


async def call_mcp_tool(name: str, arguments: dict) -> str:
    """Validate locally before launching the fixed module with a clean environment."""
    if not isinstance(name, str) or name not in ARGUMENTS:
        raise ValueError("未注册的 MCP 工具")
    arguments = ARGUMENTS[name].model_validate(arguments).model_dump()
    # Windows needs SystemRoot to launch the interpreter in a virtual environment.
    env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
    process = None
    try:
        async with asyncio.timeout(_TIMEOUT):
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-E",
                "-s",
                "-B",
                "-X",
                "utf8",
                "-m",
                "app.mcp_server",
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            return await _exchange(process, name, arguments)
    except TimeoutError:
        raise TimeoutError("MCP 工具调用超时") from None
    except (OSError, json.JSONDecodeError, UnicodeError):
        raise RuntimeError("MCP 服务通信失败") from None
    finally:
        if process is not None:
            await _close(process)
