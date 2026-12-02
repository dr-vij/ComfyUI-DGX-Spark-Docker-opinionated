# Connecting to the ComfyUI MCP server

Short how-to for hooking Claude Code (or another MCP client) on any machine in the LAN to this ComfyUI. Background and design notes are in [README.md](README.md#mcp-server-claude-and-other-agents).

## 1. Where the settings live

Everything is in `.env` in the repo root on the ComfyUI host (not committed):

| Variable | Meaning |
|---|---|
| `MCP_HTTP_TOKEN` | Bearer token every client must send. The service refuses to start without it. |
| `MCP_PORT` | Published port, default `8189`. |
| `COMFY_API_KEY` | Comfy key for paid partner nodes (optional). |

Print the token on the host:

```bash
grep '^MCP_HTTP_TOKEN=' .env | cut -d= -f2
```

To create or rotate it, put a new value in `.env` and restart the service:

```bash
openssl rand -hex 32          # paste the output as MCP_HTTP_TOKEN=...
docker compose up -d comfy-mcp
```

## 2. Start the server (on the host)

```bash
docker compose up -d --build comfy-mcp
docker compose ps comfy-mcp   # should be "healthy"
```

Endpoint: `http://spark-ae29.local:8189/mcp` (or `http://192.168.18.107:8189/mcp`).

## 3. Connect a client (on any machine)

Claude Code:

```bash
claude mcp add --transport http --scope user comfy http://spark-ae29.local:8189/mcp \
  --header "Authorization: Bearer <MCP_HTTP_TOKEN>"
```

Then run `/mcp` inside Claude Code: `comfy` should be listed as connected.

Other clients (`.mcp.json` style):

```json
{
  "mcpServers": {
    "comfy": {
      "type": "http",
      "url": "http://spark-ae29.local:8189/mcp",
      "headers": { "Authorization": "Bearer <MCP_HTTP_TOKEN>" }
    }
  }
}
```

Quick check without a client (`200` = server is up, `401` on `/mcp` without the token is expected):

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://spark-ae29.local:8189/healthz
```

## 4. Running jobs

All path arguments are paths **on the server**, not on your machine.

1. `server_info` — check ComfyUI is up.
2. Get a workflow onto the server, one of:
   - `put_file("my.json", <workflow JSON>)` — returns a path under `/data/work`;
   - a workflow saved in the web UI: `/workspace/ComfyUI/user/default/workflows/<name>.json`;
   - `fetch_template(name, "/data/work/t.json")`, or skip files with `generate_image` / `run_template`.
3. Input images: `put_file("in.png", <base64>, is_base64=True)`, then `upload_file([path])`.
4. `validate_workflow(path)`, then `run_workflow(path)`. For long jobs use `wait=False` and poll `job(action="status", prompt_id=...)`.
5. `fetch_outputs(prompt_id, out_dir="/data/out", inline_images=True)` — images come back inline. Videos are path-only: take them from `../ComfyData/output` or the web UI.

Paid partner nodes need `confirm_spend=True` on the run.

## Troubleshooting

- `401` — wrong or missing token header.
- Connection refused — service is down (`docker compose logs comfy-mcp`) or port `8189` is blocked on the host firewall.
- `spark-ae29.local` does not resolve — use the IP.
- Tools report ComfyUI not running — the `comfy` service is still starting; check `docker compose ps`.
