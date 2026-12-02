"""Serve the official comfy-mcp server over Streamable HTTP instead of stdio.

comfy-mcp only ships a stdio entry point (the client spawns it as a local
subprocess). To make one instance usable from other machines on the LAN we
reuse its MCPServer object and run the SDK's Streamable HTTP app, guarded by a
static bearer token because ComfyUI and comfy-mcp have no auth of their own.

Depends on comfy-mcp internals (`comfy_mcp.server.mcp` and two startup
helpers), so the package version is pinned in the Dockerfile; re-check this
file when bumping it.
"""

import asyncio
import base64
import hmac
import os
import subprocess
import sys
import threading
from pathlib import Path

import uvicorn
from comfy_mcp import server as comfy_server
from mcp.server.transport_security import TransportSecuritySettings

HOST = os.environ.get("MCP_HTTP_HOST", "0.0.0.0")
PORT = int(os.environ.get("MCP_HTTP_PORT", "8080"))
TOKEN = os.environ.get("MCP_HTTP_TOKEN", "")
# host:port of the real ComfyUI (the compose service), mirrored onto this
# container's own 127.0.0.1:<port>.
UPSTREAM = os.environ.get("COMFY_UPSTREAM", "comfy:8188")
WORKSPACE = os.environ.get("COMFY_WORKSPACE", "")
HEALTH_PATH = "/healthz"
# Only place remote clients may write files to.
SCRATCH = Path(os.environ.get("MCP_SCRATCH_DIR", "/data/work"))


@comfy_server.mcp.tool()
def put_file(name: str, content: str, is_base64: bool = False) -> dict:
    """Write a file from the CLIENT onto this server so the other tools can use it.

    This server runs on another machine: every path argument of every tool
    (workflow_path, upload_file paths, out_dir ...) is a path HERE, and files on
    your own disk are invisible to it. Use this to hand over a workflow JSON you
    wrote (then run_workflow(path)) or an input image (then upload_file([path])
    to stage it into ComfyUI's input directory).

    Args:
        name: file name, optionally with subfolders, relative to the scratch dir.
        content: the text, or base64 of the bytes when is_base64=True.
        is_base64: set True for binary files such as images.

    Returns the absolute path to pass to the other tools.
    """
    target = (SCRATCH / name).resolve()
    if not target.is_relative_to(SCRATCH.resolve()):
        raise ValueError(f"name must stay inside {SCRATCH}")
    data = base64.b64decode(content, validate=True) if is_base64 else content.encode()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {"path": str(target), "size": len(data)}


class BearerAuth:
    """Reject HTTP requests without the expected bearer token.

    Pure ASGI so the lifespan scope (which starts the MCP session manager) and
    streaming responses pass through untouched.
    """

    def __init__(self, app, token: str):
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["path"] == HEALTH_PATH:
            await self._reply(send, 200, b"ok")
            return
        supplied = dict(scope["headers"]).get(b"authorization", b"")
        if not hmac.compare_digest(supplied, self.expected):
            await self._reply(send, 401, b"unauthorized", [(b"www-authenticate", b"Bearer")])
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reply(send, status: int, body: bytes, extra_headers=()):
        headers = [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode())]
        headers.extend(extra_headers)
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


def start_loopback_forwarder() -> None:
    """Mirror the ComfyUI container onto 127.0.0.1 inside this container.

    comfy-cli treats only a loopback ComfyUI as "local" and refuses to read
    object_info from any other host (its SSRF guard), which breaks node search
    and workflow validation. Forwarding raw TCP (HTTP and WebSocket alike)
    lets every tool run in its default local mode with no remote overrides.
    """
    host, _, port = UPSTREAM.rpartition(":")

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            up_reader, up_writer = await asyncio.open_connection(host, int(port))
        except OSError:
            writer.close()
            return
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

    async def serve() -> None:
        server = await asyncio.start_server(handle, "127.0.0.1", int(port))
        async with server:
            await server.serve_forever()

    threading.Thread(target=lambda: asyncio.run(serve()), name="comfy-loopback", daemon=True).start()


def main() -> None:
    if len(TOKEN) < 16:
        sys.exit("MCP_HTTP_TOKEN must be set to a secret of at least 16 characters (see .env.example).")

    start_loopback_forwarder()
    if WORKSPACE:
        # Point comfy-cli at the mounted ComfyUI tree (stored in $HOME config).
        subprocess.run(
            [comfy_server.COMFY_BIN, "--skip-prompt", "set-default", WORKSPACE],
            stdout=subprocess.DEVNULL,
            check=False,
        )

    # Same startup work comfy-mcp's own main() does before serving stdio:
    # machine snapshot in the handshake instructions, template cache warm-up.
    # Both are best-effort upstream, so a rename there must not stop us.
    startup = getattr(comfy_server, "_apply_startup_instructions", None)
    if startup is not None:
        startup()
    warm = getattr(comfy_server, "_warm_template_gallery", None)
    if warm is not None:
        threading.Thread(target=warm, name="comfy-mcp-gallery-warm", daemon=True).start()

    app = comfy_server.mcp.streamable_http_app(
        host=HOST,
        # Clients reach us by LAN IP or mDNS name, so Host-header allowlisting
        # is impractical; the bearer token is the access control.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    uvicorn.run(BearerAuth(app, TOKEN), host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
