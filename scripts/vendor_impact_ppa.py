"""
Re-vendor the Impact PPA / Co-Benefits agent into this repo.

The Impact PPA repo is private and its top-level package is also named ``src``,
so it cannot be pip-installed or added as a submodule next to this app's own
``src`` package on Streamlit Community Cloud.  Instead its engine is copied into
``src/impact_ppa/`` with imports rewritten.  Re-run this script after changing
the Impact PPA repo, then run the tests and commit:

    .venv/bin/python scripts/vendor_impact_ppa.py [path/to/impact-ppa-agent]
    .venv/bin/python -m pytest tests/impact_ppa

What it copies (everything else in that repo — FastAPI, HTML frontend, single-run
CLI — is not needed by the Streamlit page):
    src/**                      -> src/impact_ppa/**
    client_profiles/*.json      -> src/impact_ppa/client_profiles/
    examples/sample_projects.csv-> src/impact_ppa/examples/
    de_pilot.py                 -> src/impact_ppa/pilot_cli.py
    batch.py                    -> src/impact_ppa/batch_cli.py (CSV loader used by the page)
    tests/fixtures.py           -> src/impact_ppa/demo_fixtures.py (demo mode uses it)
    tests/test_*.py             -> tests/impact_ppa/ (minus tests of app.py/cli.py)
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SRC = Path.home() / "Projects" / "impact-ppa-agent" / "impact-ppa-agent"
PKG = ROOT / "src" / "impact_ppa"
TESTS = ROOT / "tests" / "impact_ppa"
SKIP_TESTS = {"test_app.py", "test_cli.py"}  # standalone app.py / cli.py are not vendored

# Runtime data the engine writes (API cache, logs, audit trail) goes to data/impact_ppa/.
PATH_FIXES = {
    "profiles.py": [('os.path.join(os.path.dirname(__file__), "..", "client_profiles")',
                     'os.path.join(os.path.dirname(__file__), "client_profiles")')],
    "scope2/cobenefits.py": [('os.path.join(os.path.dirname(__file__), "..", "..", "client_profiles")',
                              'os.path.join(os.path.dirname(__file__), "..", "client_profiles")')],
    "api/cache.py": [('os.path.join(os.path.dirname(__file__), "..", "..", "data", "cache")',
                      'os.path.join(os.path.dirname(__file__), "..", "..", "..", "data", "impact_ppa", "cache")')],
    "logging_audit.py": [
        ('os.path.join(os.path.dirname(__file__), "..", "data", "logs")',
         'os.path.join(os.path.dirname(__file__), "..", "..", "data", "impact_ppa", "logs")'),
        ('os.path.join(os.path.dirname(__file__), "..", "data", "audit")',
         'os.path.join(os.path.dirname(__file__), "..", "..", "data", "impact_ppa", "audit")'),
    ],
}

_SRC_REF = re.compile(r"""(?<=from )src(?=[. ])|(?<=import )src(?=\.)|(?<=["'])src(?=\.)""")


def rewrite(text: str) -> str:
    text = _SRC_REF.sub("src.impact_ppa", text)
    text = text.replace("from tests.fixtures import", "from src.impact_ppa.demo_fixtures import")
    text = text.replace("import de_pilot\n", "from src.impact_ppa import pilot_cli as de_pilot\n")
    text = text.replace("from batch import", "from src.impact_ppa.batch_cli import")
    text = text.replace("import batch\n", "from src.impact_ppa import batch_cli as batch\n")
    text = text.replace("sys.path.insert(0, os.path.dirname(__file__))\n", "")
    text = text.replace('"examples/sample_projects.csv"', '"src/impact_ppa/examples/sample_projects.csv"')
    return text


def rewrite_test(text: str) -> str:
    """Test files sit two levels deeper relative to the vendored data files."""
    text = rewrite(text)
    text = text.replace('os.path.dirname(__file__), "..", "client_profiles"',
                        'os.path.dirname(__file__), "..", "..", "src", "impact_ppa", "client_profiles"')
    text = text.replace('os.path.dirname(__file__), "..", "examples", "sample_projects.csv"',
                        'os.path.dirname(__file__), "..", "..", "src", "impact_ppa", "examples", "sample_projects.csv"')
    return text


def copy_py(src: Path, dst: Path, fn=rewrite) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(fn(src.read_text(encoding="utf-8")), encoding="utf-8")


def main(argv: list[str]) -> None:
    source = Path(argv[1]).expanduser().resolve() if len(argv) > 1 else DEFAULT_SRC
    if not (source / "src" / "orchestrator.py").is_file():
        sys.exit(f"Not an Impact PPA checkout: {source}")

    for d in (PKG, TESTS):
        if d.exists():
            shutil.rmtree(d)

    for f in sorted((source / "src").rglob("*")):
        if "__pycache__" in f.parts or f.is_dir() or f.suffix == ".pyc":
            continue
        dst = PKG / f.relative_to(source / "src")
        if f.suffix == ".py":
            copy_py(f, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)

    for rel, fixes in PATH_FIXES.items():
        p = PKG / rel
        text = p.read_text(encoding="utf-8")
        for old, new in fixes:
            if old not in text:
                sys.exit(f"Path fix no longer applies to {rel}: {old}")
            text = text.replace(old, new)
        p.write_text(text, encoding="utf-8")

    (PKG / "client_profiles").mkdir()
    for f in sorted((source / "client_profiles").glob("*.json")):
        shutil.copy2(f, PKG / "client_profiles" / f.name)
    (PKG / "examples").mkdir()
    shutil.copy2(source / "examples" / "sample_projects.csv", PKG / "examples" / "sample_projects.csv")
    copy_py(source / "de_pilot.py", PKG / "pilot_cli.py")
    copy_py(source / "batch.py", PKG / "batch_cli.py")
    copy_py(source / "tests" / "fixtures.py", PKG / "demo_fixtures.py")

    TESTS.mkdir(parents=True)
    (TESTS / "__init__.py").write_text("", encoding="utf-8")
    for f in sorted((source / "tests").glob("test_*.py")):
        if f.name not in SKIP_TESTS:
            copy_py(f, TESTS / f.name, rewrite_test)

    leftovers = [str(p.relative_to(ROOT)) for p in list(PKG.rglob("*.py")) + list(TESTS.rglob("*.py"))
                 if re.search(r"(from|import) src\.(?!impact_ppa)|[\"']src\.(?!impact_ppa)|tests\.fixtures",
                              p.read_text(encoding="utf-8"))]
    if leftovers:
        sys.exit(f"Unrewritten imports in: {leftovers}")

    commit = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"],
                            capture_output=True, text=True).stdout.strip() or "unknown"
    dirty = subprocess.run(["git", "-C", str(source), "status", "--porcelain", "--", "src", "client_profiles",
                            "tests", "de_pilot.py", "batch.py", "examples"], capture_output=True, text=True).stdout.strip()
    (PKG / "VENDORED.md").write_text(
        "# Vendored Impact PPA engine — do not edit here\n\n"
        "Copied from https://github.com/Tosan41/impact-ppa-agent by `scripts/vendor_impact_ppa.py`.\n"
        "Make changes in that repo, then re-run the script.\n\n"
        f"Source commit: `{commit}`{' (with uncommitted changes)' if dirty else ''}\n",
        encoding="utf-8")
    print(f"Vendored {source} @ {commit[:7]} -> {PKG.relative_to(ROOT)}, {TESTS.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv)
