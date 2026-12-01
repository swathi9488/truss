# Checksum MCP server

`checksum-mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) server that runs on your own machine. An MCP client such as a coding agent starts it as a subprocess, writes one JSON-RPC message per line to its standard input, and reads replies from its standard output. It offers four tools, each taking one string argument named `text`.

| Tool | Result |
| --- | --- |
| `sha256` | The SHA-256 digest of the text as 64 lowercase hexadecimal digits. |
| `crc32` | The CRC-32 checksum of the text, with the IEEE polynomial that zlib and gzip use, as 8 lowercase hexadecimal digits. |
| `base64_encode` | The text in standard padded Base64. [RFC 4648](https://www.rfc-editor.org/rfc/rfc4648.html) |
| `base64_decode` | The text that standard padded Base64 decodes to. It fails when the input is not valid Base64 or the decoded bytes are not UTF-8. |

Text is hashed and encoded as its UTF-8 bytes. The server reads no files, opens no connections, and keeps nothing between messages.

## Build and try it

Run these from the repository root with the installed toolchain. The `-o` flag chooses where the executable goes.

```sh
truss build programs/checksum-mcp -o "$HOME/checksum-mcp"
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"sha256","arguments":{"text":"hello world"}}}' | "$HOME/checksum-mcp"
printf 'hello world' | shasum -a 256
```

The reply carries `b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9`, and `shasum` prints the same digest.

## Connect a client

Give the client the absolute path of the executable. The server takes no arguments and needs no environment variables.

```sh
claude mcp add checksum -- "$HOME/checksum-mcp"
codex mcp add checksum -- "$HOME/checksum-mcp"
```

For Claude Desktop, add the server to `claude_desktop_config.json` with the path that `echo "$HOME/checksum-mcp"` prints, then restart the app.

```json
{
  "mcpServers": {
    "checksum": { "command": "/absolute/path/to/checksum-mcp", "args": [] }
  }
}
```

Then ask for something a model cannot compute reliably by itself, such as "What is the SHA-256 of `hello world`?"

## What the compiler checks

The claims below hold for every input, and both compilers check them.

- **The handler is pure.** `respond` in [`server.truss`](server.truss) declares `effects { read(line), write(output) }`. Every function it calls, including the library's JSON, SHA-256, CRC-32, Base64, hex and UTF-8 providers, has to fit inside those two effects. A handler that touches a file, a socket, a clock or a standard stream does not compile. The [`stray-write`](tests/stray-write/main.truss) case checks that rejection.
- **The handler always returns.** `respond` and everything under it are marked `terminates`. For any bytes on the line, the handler finishes without a bounds failure, an arithmetic overflow or an endless loop.
- **A reply stays in its buffer.** `respond` ensures `result <= output.len`, and the reply writer `put` never writes past the end. A reply that does not fit is replaced with an error.

Only [`main.truss`](main.truss) performs I/O. It reads standard input and writes standard output through the `Files` contract, so it declares `host_io`.

## What is not checked

- No proof ties a reply to the protocol. The session case, the client run and the reference comparison below cover that by example.
- The SHA-256 and CRC-32 results rest on the library providers' own contracts. [SHA-256](../../library/crypto/sha256/README.md) · [CRC-32](../../library/hash/crc32/README.md)
- `main.truss` has no termination claim, since it loops until its input closes. Its buffer indexing is checked when it runs.

## Protocol coverage

The server answers both generations of MCP clients on the same process and decides per request.

- A request that carries `io.modelcontextprotocol/protocolVersion` in `params._meta` is served under revision 2026-07-28: `server/discover`, `tools/list` and `tools/call`, with `resultType` and caching hints in the results. Another version gets `UnsupportedProtocolVersionError` (-32022), and a missing `clientCapabilities` gets -32602. [Versioning](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)
- Any other request is served the way revisions 2025-11-25, 2025-06-18 and 2024-11-05 expect: `initialize`, `ping`, `tools/list` and `tools/call`. An `initialize` naming another version is answered with 2025-11-25.
- Notifications and replies get no answer. JSON-RPC batches are rejected.
- A tool that cannot do what was asked returns a result with `isError` set, so the model can read why. An unknown tool is a protocol error (-32602).

## Limits

- A message is at most 65,536 bytes. A longer line gets a -32600 reply without an id.
- A reply is at most 131,072 bytes. A tool result that would exceed it comes back as a tool error.
- JSON nesting is at most 32 levels, and a deeper message gets -32700. An id is at most 128 bytes, and a longer one gets -32600.

## Tests

```sh
truss test programs/checksum-mcp
```

`session` runs `respond` on 29 fixed requests and compares each reply byte for byte, including the byte after the reply. `session-replay` replays its proof receipt. `stray-write` checks that a handler writing to standard output is rejected with `source.undeclared-effect`.

Outside the suite, the same build was driven by the official MCP Python SDK client (2.3.0) in its `legacy`, `auto` and `2026-07-28` modes, with every tool result compared against Python's `hashlib`, `zlib` and `base64`. It also answered 20,000 malformed and random lines with well-formed replies and a clean exit. These runs used x86-64 Linux. The package passes `truss check` for `aarch64-apple-darwin` and `aarch64-unknown-linux-gnu`, and those executables have not been run.

## Reading order

| File | What it holds |
| --- | --- |
| [`main.truss`](main.truss) | The read loop: split standard input into lines, answer each, write the reply. |
| [`server.truss`](server.truss) | `respond` and `dispatch`: decide what a message is and build its reply. |
| [`request.truss`](request.truss) | Walk the JSON tokens of one message and note where its fields are. |
| [`tools.truss`](tools.truss) | The four tools, and undoing JSON string escapes. |
| [`reply.truss`](reply.truss) | Write bytes and JSON strings into the reply buffer. |

## Notes for maintainers

- `main.truss` uses `Files.read_input` because the `read_byte` built-in is rejected for `x86_64-unknown-linux-gnu` with "unsupported checked core operation or ABI". With `read_byte` and `write_byte`, `main` could declare `read_stdin` and `write_stdout` in place of `host_io`.
- A record field named `version` and a record of 16 or more scalar slots are both rejected with "invalid or recursive aggregate layout". `Request` is sized to fit.
- Small wrappers such as `next_token` and `text_step` restate the few facts a caller needs from a large library postcondition. Without them the callers exhaust the proof-search budget.
