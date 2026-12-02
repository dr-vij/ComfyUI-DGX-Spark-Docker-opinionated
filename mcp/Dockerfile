# Sidecar image: official Comfy MCP server (comfy-mcp) exposed over Streamable HTTP.
# Deliberately separate from the heavy CUDA image so MCP changes never touch its layer cache.
FROM python:3.12-slim

# comfy-cli shells out to git for some verbs (and GitPython wants the binary present).
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# comfy-mcp wraps the `comfy` binary and intentionally does not depend on comfy-cli, so pin both.
# serve.py relies on comfy-mcp internals: re-check it when bumping COMFY_MCP_VERSION.
ARG COMFY_MCP_VERSION=0.11.0
ARG COMFY_CLI_VERSION=1.29.0
RUN pip install --no-cache-dir \
        "comfy-mcp==${COMFY_MCP_VERSION}" \
        "comfy-cli==${COMFY_CLI_VERSION}"

# The container runs as an arbitrary UID:GID, so HOME must be a writable mount
# (comfy-cli config/cache and comfy-mcp's failure log live there).
ENV HOME=/data \
    PYTHONUNBUFFERED=1
WORKDIR /data

COPY serve.py /app/serve.py

EXPOSE 8080
ENTRYPOINT ["python", "/app/serve.py"]
