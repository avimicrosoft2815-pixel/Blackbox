# syntax=docker/dockerfile:1
#
# A container image for the standalone gateway, `blackbox proxy`.
#
#   docker build -f examples/docker/Dockerfile -t blackbox-proxy .
#   docker run --rm -p 127.0.0.1:8787:8787 -v blackbox-data:/data \
#       -e OPENAI_API_KEY=... blackbox-proxy
#   # then point any client at it:
#   #   OPENAI_BASE_URL=http://127.0.0.1:8787/openai/v1
#   #   ANTHROPIC_BASE_URL=http://127.0.0.1:8787/anthropic
#   #   BLACKBOX_PROXY=1
#   #   BLACKBOX_RUN_ID=<the id the gateway prints on its ready line>
#
# To serve the sealed capsules to ChatGPT instead (or as well), run the MCP endpoint from the same image:
#   docker run --rm -p 127.0.0.1:8765:8765 -v blackbox-data:/data blackbox-proxy \
#       blackbox mcp --public --host-header <your-public-host>
# The gateway command is the entrypoint default; passing a command replaces it.
#
# The image is written, not built, in the session that added it: there is no container engine on this machine, so the
# only claim is that the commands above are what a Docker host would run. `docs/deploy.md` says the same in prose.
#
# Three decisions in this file, each one deliberate:
#
# * **The port is published to the host's loopback only** (`-p 127.0.0.1:8787:8787`), because the gateway has no
#   authentication: anyone who can reach the port can spend the upstream credentials it forwards. Inside the
#   container it must bind the wildcard address — a listener on the container's own `127.0.0.1` is unreachable from
#   the host — so `--bind 0.0.0.0 --bind-unsafe` is the container's shape, and the `-p 127.0.0.1:` prefix is what
#   keeps it off the LAN. Publishing `-p 8787:8787` instead puts an unauthenticated credential-forwarding proxy on
#   every interface of the host; do not.
# * **The data directory is a volume** (`/data`). A tape is only useful if it outlives the container: capsules are
#   written under `/data/capsules/`, and the next `docker run` with the same volume sees the same directory.
# * **The package comes from the build context**, not from a registry: there is no published distribution of
#   `blackbox-recorder` yet (see `docs/deploy.md`'s "what is not published" list).
FROM python:3.12-slim

LABEL org.opencontainers.image.title="blackbox-proxy" \
      org.opencontainers.image.description="BlackBox loopback gateway: records LLM calls to a local tape and seals a capsule on stop" \
      org.opencontainers.image.version="0.1.0.dev0"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BLACKBOX_DATA_DIR=/data

WORKDIR /app

# Copy only what the build needs, so a source edit does not rebuild the wheel layer's inputs by accident.
COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir --no-deps . \
    && useradd --create-home --uid 10001 blackbox \
    && mkdir -p /data \
    && chown blackbox:blackbox /data

USER blackbox
VOLUME ["/data"]
EXPOSE 8787

# `exec` form: `blackbox` is PID 1, so the container's SIGTERM reaches it and the tape is sealed and recovered on
# `docker stop`. A shell form would swallow the signal and the capsule would never be written.
ENTRYPOINT ["blackbox", "proxy", "--port", "8787", "--bind", "0.0.0.0", "--bind-unsafe", "--data-dir", "/data"]
# `docker run … blackbox mcp --public` replaces the entrypoint only if --entrypoint is passed; a command alone is
# appended to the gateway's flags. Use: docker run --rm --entrypoint blackbox -v blackbox-data:/data \
#   -p 127.0.0.1:8765:8765 blackbox-proxy mcp --public --data-dir /data --port 8765
