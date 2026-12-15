"""File stability checks: Linux open-write-handle detection and consecutive size/mtime tracking."""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("movarr")


def has_open_write_handle(target: Path) -> bool:
    """Return True if any local Linux process holds an open write handle on target (or inside target dir)."""
    proc = Path("/proc")
    if not proc.is_dir():
        return False

    try:
        resolved = str(target.resolve())
    except OSError:
        resolved = str(target)
    dir_prefix = resolved.rstrip("/") + "/"

    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return False

    for pid in pids:
        fd_dir = f"/proc/{pid}/fd"
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                link = os.readlink(f"{fd_dir}/{fd}")
            except OSError:
                continue
            if link != resolved and not link.startswith(dir_prefix):
                continue
            # Inspect /proc/<pid>/fdinfo/<fd> flags (octal): low 2 bits 1=O_WRONLY, 2=O_RDWR
            try:
                with open(f"/proc/{pid}/fdinfo/{fd}", "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if line.startswith("flags:"):
                            flags = int(line.split(":", 1)[1].strip(), 8)
                            if (flags & 0o3) in (1, 2):
                                return True
                            break
            except (OSError, ValueError):
                continue
    return False


def compute_item_signature(target: Path) -> tuple[int, int, int] | None:
    """Return (file_count, total_bytes, max_mtime_ns) for a file or directory tree."""
    try:
        if target.is_file():
            st = target.stat()
            return (1, st.st_size, st.st_mtime_ns)
        if not target.is_dir():
            return None
        file_count = 0
        total_bytes = 0
        max_mtime_ns = target.stat().st_mtime_ns
        for root, _dirs, files in os.walk(target):
            for fn in files:
                try:
                    st = os.stat(os.path.join(root, fn))
                except OSError:
                    continue
                file_count += 1
                total_bytes += st.st_size
                if st.st_mtime_ns > max_mtime_ns:
                    max_mtime_ns = st.st_mtime_ns
        return (file_count, total_bytes, max_mtime_ns)
    except OSError:
        return None


class ItemStabilityTracker:
    """Tracks consecutive unchanged scan observations per inbox item."""

    def __init__(self) -> None:
        # Map item name -> (last_signature, consecutive_stable_count)
        self._records: dict[str, tuple[tuple[int, int, int], int]] = {}

    def check_ready(self, path: Path, required_scans: int) -> tuple[bool, str]:
        """Return (is_ready, detail) after checking open write handles and consecutive size/mtime stability."""
        name = path.name
        if has_open_write_handle(path):
            sig = compute_item_signature(path)
            if sig is not None:
                self._records[name] = (sig, 0)
            return False, "open write handle detected"

        if required_scans <= 0:
            return True, "immediate (stability scans disabled)"

        sig = compute_item_signature(path)
        if sig is None:
            self._records.pop(name, None)
            return False, "unreadable item"

        prev = self._records.get(name)
        if prev is None or prev[0] != sig:
            self._records[name] = (sig, 0)
            return False, f"changed/new (0/{required_scans})"

        count = prev[1] + 1
        self._records[name] = (sig, count)
        if count >= required_scans:
            return True, f"stable ({count}/{required_scans})"
        return False, f"stabilizing ({count}/{required_scans})"

    def forget(self, name: str) -> None:
        self._records.pop(name, None)

    def prune(self, present_names: set[str]) -> None:
        stale = [k for k in self._records if k not in present_names]
        for k in stale:
            del self._records[k]
