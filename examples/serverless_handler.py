"""One serverless invocation, sealed at the boundary — `blackbox.serverless.wrap`.

    pip install "blackbox-recorder[capture] @ https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl" openai
    # (0.1.0 is on GitHub Releases, not PyPI: the PyPI name belongs to another project)
    export OPENAI_API_KEY=...
    python examples/serverless_handler.py

`serverless.wrap` turns "a process that starts, runs one request, is frozen" into a recorded run: it recovers what the
last invocation left behind, opens a tape for this invocation, installs the capture seam, and seals at return or
exception. The sealed capsule is handed to `on_capsule` — shipping it anywhere durable is that callback's job,
because `/tmp` does not survive a cold start (docs/serverless.md says what the wrapper cannot do).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

import blackbox
from blackbox import serverless


def ship(document: dict) -> None:
    """Your code owns durability after the seal: upload the capsule, or log that there is none."""
    print("capsule document:", json.dumps({k: document.get(k) for k in
                                           ("run", "capsule", "root", "completeness", "invocation_error", "error")}))


@serverless.wrap(on_capsule=ship, data_dir=os.environ.get("BLACKBOX_HOME", os.path.join(tempfile.gettempdir(), "blackbox-example")))
def handler(event, context=None):
    """A handler shaped like a Lambda: one event in, one dict out."""
    if not os.environ.get("OPENAI_API_KEY"):
        return {"skipped": "OPENAI_API_KEY is not set"}
    try:
        import openai
    except ImportError:
        return {"skipped": "`pip install openai` is not installed"}
    client = openai.OpenAI()
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": str(event.get("prompt", "Say hello."))}],
    )
    return {"text": response.choices[0].message.content}


def main() -> int:
    with blackbox.step("handle_event", route="example"):
        print("handler returned:", handler({"prompt": "Say hello in one short sentence."}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
