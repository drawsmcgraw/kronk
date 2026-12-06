"""Work item M52: scripts/config_check.py writes no bytecode into the
release directory it checks.

deploy_tag.sh runs the check against ../kronk-releases/<tag> and the live
config directory, both of which it should only read. The child interpreter
imports the release's loaders; without -B that import leaves
__pycache__/*.pyc beside them (observer audit, finding 2,
docs/incidents/INVESTIGATION_2026-12-06_observer_side_effects.md).

The test runs the check as deploy_tag.sh does (a subprocess, --code a
release-shaped copy, --dir a live-shaped copy), both copies built in
tmp_path without the repo's own __pycache__, and finds no bytecode in
either afterwards. It opens no sockets and runs no docker.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("no_network")

REPO = Path(__file__).resolve().parent.parent
NO_BYTECODE = shutil.ignore_patterns("__pycache__", "*.pyc")


def _bytecode(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.name == "__pycache__" or p.suffix == ".pyc")


def test_config_check_writes_no_bytecode_into_the_release_or_live_copy(tmp_path):
    code, live = tmp_path / "release", tmp_path / "live"
    for service in ("orchestrator", "tool_service"):
        shutil.copytree(REPO / service, code / service, ignore=NO_BYTECODE)
    shutil.copytree(REPO / "config", live, ignore=NO_BYTECODE)
    assert _bytecode(code) == [] and _bytecode(live) == []

    r = subprocess.run([sys.executable, str(REPO / "scripts" / "config_check.py"),
                        "--code", str(code), "--dir", str(live)],
                       capture_output=True, text=True, timeout=120)

    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip().splitlines()[-1] == "valid"
    assert _bytecode(code) == [], "the check wrote bytecode into the release copy"
    assert _bytecode(live) == [], "the check wrote bytecode into the live copy"
