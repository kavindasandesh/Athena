"""Kill switch handling via workspace/STOP file and Ctrl+C (SIGINT)."""

from __future__ import annotations

import signal
from pathlib import Path
from types import FrameType


class KillSwitch:
    """Checks for workspace/STOP or SIGINT before every step."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.stop_file = self.workspace_dir / "STOP"
        self.sigint_received = False
        self._prev_handler = None

    def install_signal_handler(self) -> None:
        """Register SIGINT handler while preserving previous handler."""
        try:
            self._prev_handler = signal.getsignal(signal.SIGINT)
            signal.signal(signal.SIGINT, self._handle_sigint)
        except ValueError:
            # Not in main thread (e.g. some test runners); STOP file still works.
            self._prev_handler = None

    def restore_signal_handler(self) -> None:
        """Restore previous SIGINT handler."""
        if self._prev_handler is not None:
            try:
                signal.signal(signal.SIGINT, self._prev_handler)
            except ValueError:
                pass

    def _handle_sigint(self, signum: int, frame: FrameType | None) -> None:
        self.sigint_received = True

    def is_triggered(self) -> tuple[bool, str]:
        """Return (triggered, reason) if STOP file exists or Ctrl+C was pressed."""
        if self.stop_file.exists():
            rel_stop = self.stop_file.relative_to(self.workspace_dir).as_posix()
            return True, f"STOP file detected at {rel_stop}"
        if self.sigint_received:
            return True, "SIGINT (Ctrl+C) received"
        return False, ""
