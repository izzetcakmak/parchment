"""Shared fixtures for Parchment direct-mode tests.

The contract pins the GenVM runner py-genlayer:1jb45... (the runner used in the
GenLayer docs and project boilerplate). Direct-mode tests load that exact file
with genlayer-test 0.29.x against the GenVM release that ships the runner,
v0.2.16 by default. Override it with PARCHMENT_GENVM_VERSION.
"""

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = str(ROOT / "contracts" / "parchment.py")
GENVM_VERSION = os.environ.get("PARCHMENT_GENVM_VERSION", "v0.2.16")

if sys.platform == "win32":
    # genlayer-test unlinks a temp file while it is still open as fd 0, which
    # Windows refuses. Tolerate that one failure; the file is removed at exit.
    import atexit

    from gltest.direct import loader as _loader

    _leftovers: list[str] = []
    _original_inject = _loader._inject_message_to_fd0

    def _inject_message_to_fd0_windows(vm):
        real_unlink = os.unlink

        def tolerant_unlink(path, *args, **kwargs):
            try:
                real_unlink(path, *args, **kwargs)
            except PermissionError:
                _leftovers.append(path)

        os.unlink = tolerant_unlink
        try:
            _original_inject(vm)
        finally:
            os.unlink = real_unlink

    @atexit.register
    def _cleanup_leftovers():
        for path in _leftovers:
            try:
                os.unlink(path)
            except OSError:
                pass

    _loader._inject_message_to_fd0 = _inject_message_to_fd0_windows


@pytest.fixture
def deploy(direct_deploy):
    def _deploy(owner: str = ""):
        return direct_deploy(CONTRACT, owner, sdk_version=GENVM_VERSION)

    return _deploy


@pytest.fixture
def notary(direct_vm, deploy, direct_owner):
    direct_vm.check_pickling = True
    direct_vm.warp("2026-12-08T12:00:00+00:00")
    direct_vm.sender = direct_owner
    return deploy("")


PAGE_URL = "https://example.org/announcements/mainnet"
PAGE_TEXT = (
    "Example Network - Announcements. "
    "Mainnet launch: The Example Network mainnet goes live on 16 September 2026 at 14:00 UTC. "
    "Validators must upgrade to v2.1 before the launch. "
    "The team confirmed that transaction fees will be paid in USDC."
)


def mock_page(vm, text: str = PAGE_TEXT, pattern: str = r"example\.org/announcements/mainnet") -> None:
    vm.mock_web(pattern, {"status": 200, "body": text})


def mock_judgement(vm, verdict: str, quote: str = "", reason: str = "test reason") -> None:
    vm.mock_llm(
        r"careful notary clerk",
        json.dumps({"verdict": verdict, "quote": quote, "reason": reason}),
    )
