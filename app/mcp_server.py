"""Local MCP service. Run with python -m app.mcp_server."""

import json
import sys

from app.mcp_tools import ARGUMENTS, PROTOCOL_VERSION
from app.tools import CALCULATOR_TOOL, CLOCK_TOOL, calculate, current_time

_HANDLERS = {"calculator": calculate, "current_time": current_time}
_TOOLS = [
    {
        "name": spec["name"],
        "description": spec["description"],
        "inputSchema": ARGUMENTS[spec["name"]].model_json_schema(),
    }
    for spec in (CALCULATOR_TOOL["function"], CLOCK_TOOL["function"])
]
_MAX_LINE = 65536


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _call(name, arguments):
    try:
        validated = ARGUMENTS[name].model_validate(arguments)
        text = _HANDLERS[name](**validated.model_dump())
        failed = False
    except (ValueError, SyntaxError, ArithmeticError):
        text = "工具参数或算式无效，请检查输入和取值范围。"
        failed = True
    return {"content": [{"type": "text", "text": text}], "isError": failed}


class _Session:
    def __init__(self):
        self.initialized = False
        self.ready = False
        self.remaining_calls = 64

    def handle(self, line: bytes):
        try:
            request = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            return _error(None, -32700, "Parse error")
        if (
            not isinstance(request, dict)
            or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
        ):
            return _error(None, -32600, "Invalid request")
        method = request["method"]
        params = request.get("params", {})
        if "id" not in request:
            if method == "notifications/initialized" and isinstance(params, dict):
                self.ready = self.initialized
            return None
        request_id = request["id"]
        if type(request_id) not in (int, str):
            return _error(None, -32600, "Invalid request id")
        if not isinstance(params, dict):
            return _error(request_id, -32602, "Invalid params")

        if method == "initialize":
            if self.initialized:
                return _error(request_id, -32600, "Already initialized")
            client = params.get("clientInfo")
            if (
                not isinstance(params.get("protocolVersion"), str)
                or not isinstance(params.get("capabilities"), dict)
                or not isinstance(client, dict)
                or not isinstance(client.get("name"), str)
                or not isinstance(client.get("version"), str)
            ):
                return _error(request_id, -32602, "Invalid initialize params")
            self.initialized = True
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "inkseek-tools", "version": "0.1.0"},
            }
        elif method == "ping":
            result = {}
        elif not self.ready:
            return _error(request_id, -32002, "Not initialized")
        elif method == "tools/list":
            result = {"tools": _TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or name not in _HANDLERS:
                return _error(request_id, -32602, "Unknown tool")
            if not isinstance(arguments, dict):
                return _error(request_id, -32602, "Invalid arguments")
            if not self.remaining_calls:
                return _error(request_id, -32001, "Session call limit reached")
            self.remaining_calls -= 1
            result = _call(name, arguments)
        else:
            return _error(request_id, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main():
    session = _Session()
    while line := sys.stdin.buffer.readline(_MAX_LINE + 1):
        if len(line) > _MAX_LINE:
            print(json.dumps(_error(None, -32600, "Request too large")), flush=True)
            break
        response = session.handle(line)
        if response is not None:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
