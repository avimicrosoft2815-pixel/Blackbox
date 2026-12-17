"""Record one OpenAI call from a Python program, with no launcher and no wrapper command.

    pip install "blackbox-recorder[capture] @ https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl" openai
    # (0.1.0 is on GitHub Releases, not PyPI: the PyPI name belongs to another project)
    export OPENAI_API_KEY=...
    python examples/openai_python.py

`blackbox.install()` opens a tape under `$BLACKBOX_HOME` (or `.blackbox`), puts the capture seam on this process's
OpenAI client, and `blackbox.shutdown()` writes `RUN_END` and closes the tape. A tape becomes a capsule when
something recovers it: `blackbox run` recovers every tape of its run, `blackbox proxy` recovers its own on stop, and
for a plain script you recover it yourself with the public call below (or run the script as
`blackbox run -- python examples/openai_python.py`, which installs the seam for you and leaves a capsule behind).

Without `openai` or `OPENAI_API_KEY` this script prints what it skipped and exits 0: it is an example, not a test.
"""
from __future__ import annotations

import os
import sys

import blackbox

DATA_DIR = os.environ.get("BLACKBOX_HOME", ".blackbox")


def main() -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print("skipped: OPENAI_API_KEY is not set")
        return 0
    try:
        import openai
    except ImportError:
        print("skipped: `pip install openai` is not installed")
        return 0

    print("install:", blackbox.install(data_dir=DATA_DIR)["enabled"])
    try:
        client = openai.OpenAI()
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": "Say hello in one short sentence."}],
        )
        print("model said:", response.choices[0].message.content)
    finally:
        print("shutdown:", blackbox.shutdown())

    # The tape is written and closed; recover it into a capsule. This is the same call the launcher and the gateway
    # make, and it is idempotent: tapping it twice reports the existing archive rather than sealing a second capsule.
    from blackbox.rec import recovery

    result = recovery.recover(DATA_DIR)
    print("capsule:", result.capsule_path, "run:", result.run_id, "status:", result.run_status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
