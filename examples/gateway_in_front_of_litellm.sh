#!/bin/sh
# The standalone gateway in front of a gateway you already run (the plan's "either direction" row).
#
#   litellm --config examples/litellm_proxy.yaml --port 4000 &
#   sh examples/gateway_in_front_of_litellm.sh
#
# Your application keeps calling LiteLLM — only its base URL changes, to the BlackBox listener, which records every
# call and then forwards it, byte for byte, to LiteLLM at `127.0.0.1:4000`. Nothing in LiteLLM is modified, and
# BlackBox needs no plugin: it is an HTTP hop.
#
# The other direction (BlackBox first, an existing gateway in front) is the same command with the two ports swapped:
# the application points at the existing gateway, and the existing gateway's upstream is BlackBox's listener.
set -eu

LITELLM_PORT="${LITELLM_PORT:-4000}"
GATEWAY_PORT="${GATEWAY_PORT:-8787}"
DATA_DIR="${BLACKBOX_GATEWAY_DATA:-./data-litellm}"

exec blackbox proxy \
  --port "${GATEWAY_PORT}" \
  --data-dir "${DATA_DIR}" \
  --no-defaults \
  --upstream "litellm=http://127.0.0.1:${LITELLM_PORT}@/litellm" \
  "$@"

# The ready line prints:
#   export OPENAI_BASE_URL=http://127.0.0.1:8787/litellm/v1
#   export BLACKBOX_PROXY=1
#   export BLACKBOX_PROXY_URL=http://127.0.0.1:8787
#   export BLACKBOX_RUN_ID=r_...
# Point your application's OpenAI client at OPENAI_BASE_URL. Stop the gateway with Ctrl-C (or SIGTERM) and it writes
# RUN_END, closes its tape, and prints one line per sealed capsule:
#   blackbox proxy: sealed run r_... -> ./data-litellm/capsules/c_....bbx
