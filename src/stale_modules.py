"""
Drop project modules whose source changed after they were imported.

Streamlit re-reads page scripts from disk on every run, but modules those pages
import stay cached in ``sys.modules`` for the life of the server process. When
Streamlit Community Cloud pulls a new commit into a running app, the new page can
call into the previous commit's module, e.g. ``AttributeError: module
'src.impact_ppa_ui' has no attribute 'BIDDING_ZONE_DE'`` after f52889f.

The router (app_decarb.py) calls ``purge_stale_modules`` before any page runs. If
any project module's file is newer than its import, every project module is
dropped, so the pages re-import one consistent version of the code. Third-party
packages are never touched.

"Newer than its import": a module recorded on an earlier call counts as changed when
its file's modification time differs from the recorded one. A module not yet recorded
(imported since the last call) counts as changed if its file was modified after that
call; for the first call in a process, after the process started.

Objects already held in a session (e.g. a roadmap built before the update) keep
the old classes; reloading the browser tab starts a fresh session.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Iterator, Optional

_REGISTRY_ATTR = "_veridis_module_mtimes"   # stored on ``sys`` so it outlives page reruns
_LAST_CHECK = "__last_check__"


def process_start_time() -> float:
    """Epoch seconds when this process started (Linux /proc); now, elsewhere."""
    try:
        with open("/proc/self/stat") as fh:
            start_ticks = int(fh.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/stat") as fh:
            boot = next(int(line.split()[1]) for line in fh if line.startswith("btime"))
        return boot + start_ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration):
        return time.time()


def _project_modules(root: str) -> Iterator[tuple[str, str]]:
    prefix = os.path.abspath(root) + os.sep
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None) or ""
        if f.startswith(prefix) and "site-packages" not in f and os.path.isfile(f):
            yield name, f


def purge_stale_modules(root: str, started: Optional[float] = None) -> list[str]:
    """Drop every project module under ``root`` if any changed since import.
    Returns the names dropped (empty when nothing changed)."""
    registry = getattr(sys, _REGISTRY_ATTR, None)
    if registry is None:
        registry = {_LAST_CHECK: process_start_time() if started is None else started}
        setattr(sys, _REGISTRY_ATTR, registry)
    last_check = registry[_LAST_CHECK]
    now = time.time()

    mods = list(_project_modules(root))
    changed = False
    for name, f in mods:
        try:
            m = os.path.getmtime(f)
        except OSError:
            continue
        seen = registry.get(name)
        # Not recorded yet: imported since the last check, so a file changed after that
        # check may be newer than the module in memory. Recorded: any change counts.
        if (m > last_check) if seen is None else (m != seen):
            changed = True
            break

    registry[_LAST_CHECK] = now
    if changed:
        for name, _ in mods:
            sys.modules.pop(name, None)
        for k in [k for k in registry if k != _LAST_CHECK]:
            del registry[k]
        return [name for name, _ in mods]

    for name, f in mods:
        try:
            registry.setdefault(name, os.path.getmtime(f))
        except OSError:
            pass
    return []
