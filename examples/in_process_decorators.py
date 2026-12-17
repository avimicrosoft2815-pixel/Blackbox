"""Label the work in a Python program: `@blackbox.agent`, `@blackbox.tool`, `with blackbox.step(...)`, `mark`.

    python examples/in_process_decorators.py

No model call and no API key: this example shows the *shape* of a recorded program — which nodes appear in the
capsule's graph and the timeline — with the model call stubbed out. Replace `fake_model` with a real client call and
the same nodes surround it (`docs/integrate.md` shows the OpenAI and Anthropic versions).

`blackbox.install()` is idempotent and fail-open; every decorator degrades to a plain call when recording is off
(`BLACKBOX_DISABLED=1`), so the code is safe to leave in a production process.
"""
from __future__ import annotations

import os
import sys
import time

import blackbox

DATA_DIR = os.environ.get("BLACKBOX_HOME", ".blackbox")


@blackbox.agent(name="triage")
def triage(question: str) -> str:
    with blackbox.step("classify"):
        category = "billing" if "invoice" in question else "general"
        blackbox.mark("classified", category=category)
    return fake_model(category, question)


@blackbox.tool(name="lookup_invoice")
def lookup_invoice(customer_id: str) -> dict:
    with blackbox.step("db_query"):
        return {"customer": customer_id, "open_invoices": 2}


@blackbox.retrieval(name="kb")
def search_kb(query: str) -> list[str]:
    return [f"doc:{query.split()[0]}"]


def fake_model(category: str, question: str) -> str:
    """Stand-in for a model call — the node labels are what this example is about."""
    with blackbox.step("model_call", provider="stub", model="stub-1", category=category):
        time.sleep(0.01)
        return f"[{category}] answer to: {question}"


def main() -> int:
    print("install:", blackbox.install(data_dir=DATA_DIR)["enabled"])
    try:
        with blackbox.run("refund_question"):
            answer = triage("where is my invoice?")
            invoice = lookup_invoice("cust_42")
            docs = search_kb("refund policy")
            blackbox.mark("answered", docs=len(docs))
        print("answer:", answer, "| invoice:", invoice, "| docs:", docs)
    finally:
        print("shutdown:", blackbox.shutdown())

    from blackbox.rec import recovery

    result = recovery.recover(DATA_DIR)
    print("capsule:", result.capsule_path, "run:", result.run_id, "status:", result.run_status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
