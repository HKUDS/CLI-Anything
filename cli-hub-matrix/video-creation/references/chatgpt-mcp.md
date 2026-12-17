# ChatGPT MCP Recipe — Scoped Video Preview

Use this reference when exposing the existing video-creation matrix's FFmpeg
pre/post-processing boundary as a scoped Model Context Protocol (MCP) tool for
ChatGPT. It does **not** add another renderer, installer, or generic
command-execution interface. It renders one synthetic, preselected clip as a
1080×1920 vertical preview and keeps both the fixture and output disposable.

## Scope

This recipe is intentionally narrow:

- One typed MCP tool renders a synthetic, preselected clip as a 1080×1920
  vertical preview.
- No model-supplied filesystem paths, URLs, or shell arguments. Every input is
  a fixed, bundled fixture referenced by name only.
- Verification covers dimensions, playback, audio presence, duration, and the
  original fixture hash.
- Fixture and output are disposable; nothing is promoted or persisted for user
  data.
- Two transport checks: stdio for local Codex and Streamable HTTP for an HTTP
  transport test.
- A real ChatGPT deployment still needs a supported HTTPS or tunnel configuration
  and proper auth/access controls before handling user data.
- Do not publish a service through this proposal.

## MCP Tool Contract

Name: `cli_matrix.video.preview`

Input (all fixed schema values, never supplied by the model):

| Field | Type | Example | Notes |
|-------|------|---------|-------|
| `clip` | string | `"vertical_preselect_01"` | Name of a bundled fixture only. No paths, URLs, or shell args. |

Output (JSON):

| Field | Type | Example | Notes |
|-------|------|---------|-------|
| `width` | integer | 1080 | |
| `height` | integer | 1920 | |
| `duration_sec` | number | 6.0 | |
| `has_audio` | boolean | true | |
| `playable` | boolean | true | FFmpeg full-decode passed |
| `sha256` | string | "..." | Original fixture file hash |
| `preview_path` | string | ".../preview_vertical_preselect_01.mp4" | Disposable output path |

The tool:

1. Resolves `clip` to a fixed bundled fixture path inside the repository.
   The model never supplies a path.
2. Verifies the fixture SHA-256 against an embedded expected hash before use.
3. Renders the fixture to a 1080×1920 vertical preview using FFmpeg with
   fixed filter arguments only (no model-controlled strings).
4. Verifies dimensions (1080×1920), playback (full decode), audio presence,
   and duration via ffprobe.
5. Returns the JSON result.

FFmpeg filter chain is fixed:

```bash
ffmpeg -y -i <fixture> \
  -vf "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1" \
  -c:v libx264 -crf 16 -preset medium -pix_fmt yuv420p -c:a copy \
  <disposable_output.mp4>
```

Audio is carried through via `-c:a copy` (fixed stream copy, no model-controlled strings). The model never constructs this command.

## Transport Tests

The `cli-hub matrix mcp ...` commands shown below are **proposed commands requiring implementation**; `cli-hub matrix --help` currently lists only `doctor`, `info`, `install`, `list`, `preflight`, `recipes`, and `search`, so running these commands returns `Error: No such command 'mcp'.` with exit code 2 until an MCP launcher/server is added to the CLI.

Local Codex (stdio):

Run the MCP server over stdio using the bundled CLI harness wrapper:

```bash
cli-hub matrix mcp video-creation --transport stdio --server cli_matrix.video.preview
```

HTTP transport test:

Run the same server over Streamable HTTP and call the tool once:

```bash
cli-hub matrix mcp video-creation --transport streamable-http --port 8765 --server cli_matrix.video.preview
```

Then POST to `http://localhost:8765/mcp` with the MCP JSON-RPC payload:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {
    "name": "cli_matrix.video.preview",
    "arguments": { "clip": "vertical_preselect_01" }
  }
}
```

Expected response includes `width: 1080`, `height: 1920`, `has_audio: true`,
`playable: true`, a nonzero `duration_sec`, and the fixture `sha256`.

## Deployment Notes

Do not expose this tool to user-facing ChatGPT without:

- A supported HTTPS endpoint or tunnel configuration (e.g. Cloudflare Tunnel,
  ngrok with TLS, or a reverse proxy terminating HTTPS). Plaintext Streamable
  HTTP is for local transport testing only.
- Proper auth/access controls so the MCP server cannot be invoked by untrusted
  callers.
- The fixture-only, disposable design preserved — no user-supplied paths,
  URLs, or shell arguments ever reach FFmpeg.

This recipe does not publish, host, or serve a service. It documents how to
reuse the existing video matrix boundary behind ChatGPT MCP safely.

## Disposal

Treat the preview output as temporary. Delete it after verification. Never
persist fixture outputs as user deliverables.