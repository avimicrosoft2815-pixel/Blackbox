"""BlackBox — local-first flight recorder for programs that call an LLM.

Two ways in, one sentence each:

* **In-process** — `import blackbox; blackbox.install()` opens a tape and puts the capture seam on this process's
  HTTP clients (`openai`, `anthropic`, or plain `httpx`), and `blackbox.shutdown()` closes it. `blackbox.agent`,
  `blackbox.tool`, `blackbox.retrieval`, `blackbox.workflow` and `with blackbox.step(...)` label the work; `mark`
  and `freeze` are the annotations a review reads.
* **Out of process** — `blackbox run -- cmd` or the standalone `blackbox proxy` records a program in any language
  through a loopback proxy, and `blackbox ingest` folds a coding agent's hook events into a tape.

Every name in `__all__` below `__version__` is resolved **lazily** from `blackbox.api` by the module's `__getattr__`
(PEP 562), on the rule that `import blackbox` must stay free of the capture layer's modules — and of the window
toolkit the desktop shell may need — while the documented `blackbox.install()` is still a real call on the package
root. The object you get back is the function itself, with its own signature and docstring (`blackbox.api` is where
they live). The plan's §11.1 surface is: `install`, `uninstall`, `shutdown`, `recording`, `install_capture`,
`run`, `step`, `workflow`, `agent`, `tool`, `retrieval`, `mark`, `freeze`, `current`, `capture`, `handled_error`,
`emit`, `enabled`, `disabled`.

The tape format and every guarantee are in `docs/` — start at `docs/format.md`, `docs/integrate.md` and
`docs/guarantees.md`.
"""
from __future__ import annotations

from typing import Any

__version__ = "0.1.0.dev0"

#: The package-root entry points, each one an attribute of `blackbox.api` (resolved on first use).
_LAZY_API = (
    "install", "uninstall", "shutdown", "enabled", "disabled", "recording", "install_capture", "capture_status",
    "emit", "mark", "freeze", "current", "capture", "handled_error",
    "run", "step", "workflow", "agent", "tool", "retrieval",
)

__all__ = ["__version__", *_LAZY_API]


def __getattr__(name: str) -> Any:
    """Resolve a `blackbox.<entry point>` from `blackbox.api` on first use.

    Called only for names not already in this module's globals, so `__version__` never takes this path. An unknown
    name raises `AttributeError` naming this module, which is what `from blackbox import nothing` and tooling expect.
    """
    if name in _LAZY_API:
        from blackbox import api

        return getattr(api, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_API))
