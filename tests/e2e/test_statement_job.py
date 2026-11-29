"""The statement job, run as it runs every morning, against the running service."""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import BASE_URL, SignIn, settle

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
TOKEN = os.environ.get("MACHINE_TOKEN", "")
WITHIN_TWO_CHECKS = 150_000
OURS = {"Origin": BASE_URL}


def job(folder: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "statement_job.py"),
            "--base-url",
            BASE_URL,
            "--artifacts",
            str(folder),
            "--timeout",
            "6",
        ],
        cwd=ROOT,
        env={
            **os.environ,
            "MACHINE_TOKEN": TOKEN,
            "STATEMENT_JOB_CHANNEL": os.environ.get("E2E_BROWSER_CHANNEL", ""),
        },
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def holds_the_token(archive: Path) -> bool:
    """Whether any file inside the trace holds the machine token. Takes no secret as an
    argument, so a failing assertion prints the path and not the token."""
    with zipfile.ZipFile(archive) as trace:
        return any(TOKEN.encode() in trace.read(name) for name in trace.namelist())


@pytest.fixture
def admin(sign_in: SignIn) -> Iterator[Page]:
    """An admin, and a portal that behaves again afterwards, also when the test fails."""
    page = sign_in("admin")
    yield page
    for fault in page.request.get("/upstream/admin/faults").json()["faults"]:
        if fault["active"]:
            page.request.delete(f"/upstream/admin/faults/{fault['id']}", headers=OURS)


def portal_fault(page: Page, strength: int) -> int:
    made = page.request.post(
        "/upstream/admin/faults",
        headers=OURS,
        data={
            "integration": "subscriptions",
            "kind": "portal_change",
            "strength": strength,
            "minutes": 10,
        },
    )
    assert made.status == 201, made.text()
    return int(made.json()["id"])


@pytest.mark.skipif(not TOKEN, reason="needs the MACHINE_TOKEN of the running service")
def test_the_job_hands_in_the_statement_and_fails_loudly_when_the_portal_changes(
    admin: Page, tmp_path: Path
) -> None:
    page = admin
    # A normal morning.
    good = job(tmp_path / "good")
    assert good.returncode == 0, good.stdout + good.stderr
    assert "handed in: the statement of" in good.stdout
    assert not (tmp_path / "good" / "failure.png").exists()

    # The page was redesigned overnight. The job stops at the first control it cannot find.
    redesign = portal_fault(page, 2)
    changed = job(tmp_path / "changed")
    assert changed.returncode == 1
    assert "FAILED at the step sign in" in changed.stdout
    assert (tmp_path / "changed" / "failure.png").stat().st_size > 1000
    assert not holds_the_token(tmp_path / "changed" / "trace.zip")
    page.goto("/alerts")
    alert = page.locator("tbody tr").filter(
        has=page.get_by_role("rowheader", name="The statement job failed at the step: sign in")
    )
    expect(alert).to_be_visible(timeout=WITHIN_TWO_CHECKS)
    alert.get_by_role("link", name="Open the runbook").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("The statement job failed")
    page.request.delete(f"/upstream/admin/faults/{redesign}", headers=OURS)

    # Another morning the page is fine and the download arrives cut off. Nothing is handed in.
    portal_fault(page, 1)
    cut = job(tmp_path / "cut")
    assert cut.returncode == 1
    assert "FAILED at the step check" in cut.stdout and "Nothing was handed in." in cut.stdout
    assert not holds_the_token(tmp_path / "cut" / "trace.zip")
    for fault in page.request.get("/upstream/admin/faults").json()["faults"]:
        if fault["active"]:
            page.request.delete(f"/upstream/admin/faults/{fault['id']}", headers=OURS)

    # The portal behaves again, the job runs, and the alert clears itself.
    again = job(tmp_path / "again")
    assert again.returncode == 0, again.stdout + again.stderr
    page.goto("/alerts")
    settle(page)
    expect(
        page.get_by_role("rowheader", name="The statement job failed at the step: check")
    ).to_have_count(0, timeout=WITHIN_TWO_CHECKS)
