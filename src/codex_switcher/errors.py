"""Shared error types and atomic file helpers."""

import os
from pathlib import Path
from typing import Union


class SwitcherError(Exception):
    """User-facing error with clean CLI message and exit code."""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


def write_text_atomic(path: Union[str, Path], content: str, mode: int = 0o600) -> None:
    """Atomically write UTF-8 text via a temporary sibling file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.codex-switcher-tmp.{os.getpid()}")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        if os.name != "nt":
            os.chmod(tmp, mode)
        os.replace(tmp, target)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
