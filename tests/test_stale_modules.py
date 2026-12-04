"""src/stale_modules.py — pages must not run against modules from a previous deploy."""
import importlib
import os
import sys
import time

import pytest

from src import stale_modules as sm


@pytest.fixture
def pkg(tmp_path, monkeypatch):
    """A throwaway package `fakepkg` under tmp_path, imported, with a fresh registry."""
    (tmp_path / "fakepkg").mkdir()
    (tmp_path / "fakepkg" / "__init__.py").write_text("")
    mod = tmp_path / "fakepkg" / "consts.py"
    mod.write_text("OLD = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delattr(sys, sm._REGISTRY_ATTR, raising=False)
    old = os.path.getmtime(mod) - 100
    os.utime(mod, (old, old))
    importlib.import_module("fakepkg.consts")
    yield tmp_path, mod
    for name in ("fakepkg", "fakepkg.consts"):
        sys.modules.pop(name, None)
    if hasattr(sys, sm._REGISTRY_ATTR):
        delattr(sys, sm._REGISTRY_ATTR)


def _update(mod, text):
    """Simulate a deploy: new content, newer mtime."""
    time.sleep(0.01)
    mod.write_text(text)
    t = time.time()
    os.utime(mod, (t, t))
    time.sleep(0.01)


def test_unchanged_sources_are_kept(pkg):
    root, _ = pkg
    assert sm.purge_stale_modules(str(root), started=time.time()) == []
    assert sm.purge_stale_modules(str(root)) == []
    assert "fakepkg.consts" in sys.modules


def test_change_after_import_reloads_new_code(pkg):
    """The f52889f deploy failure: new page, stale module without the new constant."""
    root, mod = pkg
    sm.purge_stale_modules(str(root), started=time.time())       # records the import
    _update(mod, "OLD = 1\nBIDDING_ZONE_DE = 'DE-LU'\n")
    assert not hasattr(sys.modules["fakepkg.consts"], "BIDDING_ZONE_DE")   # stale in memory
    dropped = sm.purge_stale_modules(str(root))
    assert set(dropped) == {"fakepkg", "fakepkg.consts"}
    assert importlib.import_module("fakepkg.consts").BIDDING_ZONE_DE == "DE-LU"
    assert sm.purge_stale_modules(str(root)) == []                 # once, not every run


def test_first_check_catches_a_pull_before_the_guard_existed(pkg):
    """The live process imported the module, then a pull (which brings in this guard)
    updated the files: the first check compares against process start."""
    root, mod = pkg
    started = time.time()
    _update(mod, "NEW = 2\n")
    assert sm.purge_stale_modules(str(root), started=started)
    assert importlib.import_module("fakepkg.consts").NEW == 2


def test_module_imported_between_checks_then_changed(pkg):
    root, mod = pkg
    sys.modules.pop("fakepkg.consts")
    sm.purge_stale_modules(str(root), started=time.time())         # not imported yet
    importlib.import_module("fakepkg.consts")                      # imported by a page run
    _update(mod, "NEW = 3\n")                                      # then a pull
    assert sm.purge_stale_modules(str(root))
    assert importlib.import_module("fakepkg.consts").NEW == 3


def test_third_party_modules_untouched(pkg):
    root, mod = pkg
    sm.purge_stale_modules(str(root), started=time.time())
    _update(mod, "X = 1\n")
    sm.purge_stale_modules(str(root))
    assert "pytest" in sys.modules and "importlib" in sys.modules


def test_process_start_time_is_in_the_past():
    assert sm.process_start_time() <= time.time()


_DEPLOY_SCRIPT = r'''
import os, sys, time
sys.path.insert(0, ROOT)
from streamlit.testing.v1 import AppTest
at = AppTest.from_file(os.path.join(ROOT, "app_decarb.py"), default_timeout=300)
at.switch_page("views/impact_ppa.py").run()
assert not at.exception, at.exception
import src.impact_ppa_ui as ui
del ui.BIDDING_ZONE_DE                       # the previous deploy's module, still in memory
f = os.path.join(ROOT, "src", "impact_ppa_ui.py")
st0 = os.stat(f)
try:
    t = time.time(); os.utime(f, (t, t))     # the pull updates the file on disk
    time.sleep(0.05)
    at.switch_page("views/impact_ppa.py").run()   # plain run() would re-run the default page
    print("EXC", [e.value for e in at.exception])
finally:
    os.utime(f, ns=(st0.st_atime_ns, st0.st_mtime_ns))
'''


def test_app_recovers_from_a_stale_module_after_a_deploy():
    """Reproduces the f52889f Cloud failure: views/impact_ppa.py (re-read from disk) needs
    ui.BIDDING_ZONE_DE, but the process still holds a src.impact_ppa_ui without it."""
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, "-c", f"ROOT = {root!r}\n" + _DEPLOY_SCRIPT],
                         capture_output=True, text=True, timeout=300, cwd=root)
    assert "EXC []" in out.stdout, out.stdout + out.stderr[-2000:]
