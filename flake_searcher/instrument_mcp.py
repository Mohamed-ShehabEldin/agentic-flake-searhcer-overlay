"""MCP stdio adapter. No credentials, network listener or model-specific chat loop."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from contextlib import ExitStack

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def dispatch(message, instruments):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return
    if "id" not in message:
        return  # Notifications never invoke a tool.
    out = dict(jsonrpc="2.0", id=message["id"])
    method = message.get("method")
    params = message.get("params", {})
    try:
        if not isinstance(params, dict):
            raise ValueError()
        if method == "initialize":
            version = params.get("protocolVersion")
            result = dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                          capabilities=dict(tools={}), serverInfo=dict(name="flake-searcher",version="0.1"),
                          instructions="Simulated instrument only." if instruments.simulation else
                          "Connected app. Physical hardware is unverified. Treat as live. "
                          "Proposals require a separate local review.")
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = dict(tools=instruments.tools())
        elif method == "tools/call":
            result = instruments.call(params["name"], params.get("arguments", {}))
        else:
            return dict(**out, error=dict(code=-32601, message="Method unavailable"))
        return dict(**out, result=result)
    except (TypeError, KeyError, AttributeError, ValueError, RuntimeError, OverflowError, RecursionError):
        return dict(**out, error=dict(code=-32602, message="Invalid or unavailable instrument request"))


def main():
    # Keep Qt, library and application prints out of the JSON-RPC stream.
    output = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    with ExitStack() as stack:
        if sys.argv[1:] == ["--simulate"]:
            from tools.compare_agent import fixture
            from flake_searcher.instrument_tools import InstrumentTools
            folder = Path(stack.enter_context(TemporaryDirectory()))
            trial = fixture(stack, folder)
            tools = InstrumentTools(trial.p, True, (folder / "stage.png").read_bytes)
        elif len(sys.argv) == 3 and sys.argv[1] == "--connect":
            from flake_searcher.instrument_link import proxy
            proxy(sys.argv[2], output)
            return
        else:
            raise SystemExit("Choose --simulate or use the session command shown in Agent.")
        while True:
            line = sys.stdin.buffer.readline(1024 * 1024)
            if not line or not line.endswith(b"\n"):
                break
            try:
                result = dispatch(json.loads(line), tools)
            except (ValueError, RecursionError):
                result = dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="JSON parse error"))
            if result:
                output.write(json.dumps(result, allow_nan=False).encode() + b"\n")
                output.flush()


if __name__ == "__main__":
    main()
