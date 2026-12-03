#!/usr/bin/env python3
"""Compare a built checksum-mcp with an independent Python model.

The Truss tests in this directory call the message handler directly. This script
starts the finished program instead and talks to it the way a client does, over
standard input and output. Expected answers come from Python's own hashlib, zlib
and base64, so nothing here shares code with the server.

    truss build programs/checksum-mcp -o /tmp/checksum-mcp
    python3 programs/checksum-mcp/tests/check.py /tmp/checksum-mcp
"""

import argparse
import base64
import hashlib
import json
import random
import subprocess
import zlib


LINE_LIMIT = 65536
ID_LIMIT = 128
DEPTH_LIMIT = 32
VERSIONS = ["2026-07-28", "2025-11-25", "2025-06-18", "2024-11-05"]
MODERN = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
TOOLS = {
    "sha256": lambda data: hashlib.sha256(data).hexdigest(),
    "crc32": lambda data: format(zlib.crc32(data), "08x"),
    "base64_encode": lambda data: base64.b64encode(data).decode(),
}


def exchange(server, lines):
    """Send every line in one run and return the reply lines the server wrote."""
    payload = b"".join(line + b"\n" for line in lines)
    done = subprocess.run([server], input=payload, capture_output=True, timeout=300)
    assert done.returncode == 0, ("exit status", done.returncode)
    assert done.stderr == b"", done.stderr[:200]
    assert done.stdout == b"" or done.stdout.endswith(b"\n")
    return done.stdout.split(b"\n")[:-1]


def ask(server, messages):
    """Send requests with distinct ids and return their decoded replies by id."""
    replies = {}
    for line in exchange(server, [json.dumps(message).encode() for message in messages]):
        reply = json.loads(line)
        assert reply["jsonrpc"] == "2.0" and ("result" in reply) != ("error" in reply), reply
        assert reply["id"] not in replies, reply
        replies[reply["id"]] = reply
    return replies


def call(ident, tool, text, modern):
    params = {"name": tool, "arguments": {"text": text}}
    if modern:
        params["_meta"] = MODERN
    return {"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": params}


def answer(reply, modern):
    """The text of a tool reply, and whether the tool reported a failure."""
    result = reply["result"]
    assert [item["type"] for item in result["content"]] == ["text"], reply
    assert result.get("resultType") == ("complete" if modern else None), reply
    return result["content"][0]["text"], result["isError"]


def sample_texts():
    fixed = ["", "a", "hello world", "user:pass", "line\nbreak\ttab", "quote \" and \\ slash",
             "\u0000\u0001\u001f\u007f", "café 中文 \U0001f600", "x" * 5000]
    source = random.Random(20261203)
    ranges = [(0, 0x7F), (0x80, 0x7FF), (0x800, 0xD7FF), (0xE000, 0xFFFF), (0x10000, 0x10FFFF)]
    for _ in range(300):
        fixed.append("".join(chr(source.randint(*source.choice(ranges))) for _ in range(source.randint(0, 64))))
    return fixed


def check_tools(server):
    """Every tool, on every sample text, called the old way and the new way."""
    requests, expected = [], {}
    for index, text in enumerate(sample_texts()):
        data = text.encode()
        for modern in (False, True):
            for tool, model in TOOLS.items():
                ident = f"{tool}-{index}-{modern}"
                requests.append(call(ident, tool, text, modern))
                expected[ident] = (model(data), False, modern)
            ident = f"base64_decode-{index}-{modern}"
            requests.append(call(ident, "base64_decode", base64.b64encode(data).decode(), modern))
            expected[ident] = (text, False, modern)
    replies = ask(server, requests)
    assert replies.keys() == expected.keys()
    for ident, (text, failed, modern) in expected.items():
        assert answer(replies[ident], modern) == (text, failed), ident
    return len(requests)


def check_tool_failures(server):
    """A tool that cannot answer says so in an ordinary result, not a protocol error."""
    bad = ["*", "QUJD*", "QUJ", "QUJDRA", "=QUJ", "QU JD", base64.b64encode(b"\xff\xfe").decode(),
           base64.b64encode(b"\xc3").decode(), base64.b64encode(b"\xed\xa0\x80").decode()]
    requests = [call(index, "base64_decode", text, index % 2 == 0) for index, text in enumerate(bad)]
    requests.append({"jsonrpc": "2.0", "id": "number", "method": "tools/call",
                     "params": {"name": "sha256", "arguments": {"text": 5}}})
    requests.append({"jsonrpc": "2.0", "id": "absent", "method": "tools/call",
                     "params": {"name": "sha256", "arguments": {}}})
    # 48,000 control characters need six bytes each once they are written as JSON.
    requests.append(call("large", "base64_decode", "AQEB" * 16000, False))
    replies = ask(server, requests)
    assert len(replies) == len(requests)
    for ident, reply in replies.items():
        modern = isinstance(ident, int) and ident % 2 == 0
        text, failed = answer(reply, modern)
        assert failed and text, reply
    unknown = ask(server, [call(1, "md5", "a", False), call(2, "md5", "a", True)])
    assert [unknown[ident]["error"]["code"] for ident in (1, 2)] == [-32602, -32602]
    return len(requests) + 2


def check_protocol(server):
    """Both generations of the protocol, and what each one refuses."""
    names = sorted(TOOLS) + ["base64_decode"]
    meta = {"_meta": MODERN}
    replies = ask(server, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 5, "method": "server/discover", "params": meta},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/list", "params": meta},
        {"jsonrpc": "2.0", "id": 7, "method": "ping", "params": meta},
        {"jsonrpc": "2.0", "id": 8, "method": "server/discover"},
        {"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": {"_meta": {
            "io.modelcontextprotocol/protocolVersion": "2030-01-01",
            "io.modelcontextprotocol/clientCapabilities": {}}}},
        {"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {"_meta": {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28"}}},
        {"jsonrpc": "2.0", "id": 11, "method": "resources/list"},
        {"jsonrpc": "2.0", "id": 12, "result": {}},
    ])
    assert sorted(replies) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
    assert replies[1]["result"]["protocolVersion"] == "2025-06-18"
    assert replies[2]["result"]["protocolVersion"] == "2025-11-25"
    assert replies[1]["result"]["serverInfo"]["name"] == "checksum-mcp"
    assert replies[3]["result"] == {}
    for ident in (4, 6):
        tools = replies[ident]["result"]["tools"]
        assert sorted(tool["name"] for tool in tools) == sorted(names)
        assert all(tool["inputSchema"]["required"] == ["text"] for tool in tools)
    assert "ttlMs" not in replies[4]["result"] and replies[6]["result"]["cacheScope"] == "public"
    assert replies[5]["result"]["supportedVersions"] == VERSIONS
    assert replies[5]["result"]["resultType"] == "complete"
    assert replies[7]["error"]["code"] == -32601
    assert replies[8]["error"]["code"] == -32602
    assert replies[9]["error"]["code"] == -32022
    assert replies[9]["error"]["data"] == {"supported": VERSIONS, "requested": "2030-01-01"}
    assert replies[10]["error"]["code"] == -32602
    assert replies[11]["error"]["code"] == -32601
    return 13


def check_limits(server):
    """The largest inputs the server accepts, and the first ones it refuses."""
    head = len(json.dumps(call(1, "sha256", "", False), separators=(",", ":")))
    text = "y" * (LINE_LIMIT - head)
    longest = json.dumps(call(1, "sha256", text, False), separators=(",", ":")).encode()
    assert len(longest) == LINE_LIMIT

    def ping(ident, params=b"{}"):
        return b'{"jsonrpc":"2.0","id":' + ident + b',"method":"ping","params":' + params + b"}"

    def nested(depth):
        # The message itself is the first level.
        return ping(b"1", b"[" * (depth - 1) + b"]" * (depth - 1))

    lines = [
        longest,
        longest[:-2] + b' "}',
        ping(b'"' + b"i" * (ID_LIMIT - 2) + b'"'),
        ping(b'"' + b"i" * (ID_LIMIT - 1) + b'"'),
        nested(DEPTH_LIMIT),
        nested(DEPTH_LIMIT + 1),
        b"",
        b" \t\r",
        ping(b"2") + b"\r",
        b"[" + ping(b"3") + b"]",
        b"not json",
        ping(b"4")[:-1],
        ping(b"true"),
    ]
    replies = [json.loads(line) for line in exchange(server, lines)]
    assert len(replies) == 11, len(replies)
    assert replies[0]["result"]["content"][0]["text"] == hashlib.sha256(text.encode()).hexdigest()
    assert replies[1] == {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Request too large"}}
    assert replies[2] == {"jsonrpc": "2.0", "id": "i" * (ID_LIMIT - 2), "result": {}}
    assert replies[3] == {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid Request"}}
    assert replies[4] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert replies[5]["error"]["code"] == -32700 and "id" not in replies[5]
    assert replies[6] == {"jsonrpc": "2.0", "id": 2, "result": {}}
    assert [reply["error"]["code"] for reply in replies[7:]] == [-32600, -32700, -32700, -32600]

    # A last line with no newline is answered before the program ends.
    done = subprocess.run([server], input=ping(b"5"), capture_output=True, timeout=60)
    assert done.returncode == 0 and json.loads(done.stdout) == {"jsonrpc": "2.0", "id": 5, "result": {}}
    return len(lines) + 1


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("server", help="path of the built checksum-mcp program")
    server = parser.parse_args().server
    for check in (check_protocol, check_tools, check_tool_failures, check_limits):
        print(f"{check.__name__}: {check(server)} messages")
    print("checksum-mcp agrees with the Python model")


if __name__ == "__main__":
    main()
