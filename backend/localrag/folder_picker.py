"""Native OS folder picker run in a child Python process (keeps Tk off server threads)."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

_SCRIPT = """
import tkinter as tk
from tkinter import filedialog

root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
path = filedialog.askdirectory(title="Choose a vault folder", mustexist=True)
root.destroy()
if path:
    print(path, end="")
"""


class FolderPickerUnavailable(Exception):
    """The OS folder dialog could not be opened or did not finish."""


def pick_folder() -> str | None:
    """Open the system folder dialog and return the normalized path, or None if cancelled."""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": 600,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.run([sys.executable, "-c", _SCRIPT], **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise FolderPickerUnavailable(
            "Folder dialog timed out. Paste the folder path directly instead."
        ) from exc
    except OSError as exc:
        raise FolderPickerUnavailable(
            f"Could not open the folder dialog ({exc}). Paste the folder path directly instead."
        ) from exc

    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        hint = f" ({detail[-1]})" if detail else ""
        raise FolderPickerUnavailable(
            f"Folder dialog is unavailable{hint}. Paste the folder path directly instead."
        )

    chosen = (proc.stdout or "").strip()
    if not chosen:
        return None
    return os.path.normpath(chosen)
