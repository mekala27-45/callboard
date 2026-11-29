"""Download the newest statement through the partner portal, check it, and hand it in.

The subscription platform publishes a statement behind a page a person signs in to. This job
is that person. It signs in with the service login, finds the newest statement, downloads it,
checks the trailer line of the file against its rows, and only then hands the file to the
console. It finds every control by its role and its label, so it reads the page the way a
person and a screen reader do.

When anything is not as expected the job stops, says at which step, keeps a screenshot and a
trace, and reports the failure to the console, where an alert opens. It never hands in a file
it could not check.

No trace is running while the password is typed and sent. The password is the machine token,
and a trace records what is typed and what goes over the wire.

Usage: MACHINE_TOKEN=... uv run python scripts/statement_job.py --base-url https://...
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Page, sync_playwright
from playwright.sync_api import TimeoutError as NotFound

from callboard.ingest.payloads import UnknownShape
from callboard.ingest.statement import ParsedStatement, StatementCorrupt, parse_statement
from callboard.settings import AGENCY_TZ

LINK = re.compile(r"^Download the statement for (\d{4}-\d{2}-\d{2})$")
MISSING = {
    "sign in": "The sign in page does not show the fields Login and Password and the button "
    "Sign in, or the portal did not accept the service login.",
    "find the statement": "The page lists no link named Download the statement for a day.",
    "download": "The download did not start.",
}


class Stopped(Exception):
    """The job cannot go on. The message is one a person can act on."""


def post(base: str, path: str, token: str, body: dict[str, Any]) -> tuple[int, str]:
    """A plain request, outside the browser, so the token is in no trace."""
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, str(json.loads(answer.read()).get("message", ""))
    except urllib.error.HTTPError as refused:
        try:
            said = json.loads(refused.read())
            fields = said.get("fields") or {}
            message = "; ".join(str(value) for value in fields.values()) or said.get("message", "")
        except ValueError:
            message = ""
        return refused.code, str(message)


def sign_in(page: Page, context: BrowserContext, token: str, artifacts: Path) -> None:
    """Sign in with the service login. Returns with the trace running again.

    A trace records what is typed and what is sent, so it is stopped and thrown away before
    the password is typed, and a new one starts after the form has gone. Stopping a part of
    a trace is not enough: the first version of this job did that, and its trace still held
    the request that carried the password.
    """
    context.tracing.start(screenshots=True, snapshots=True)
    try:
        page.goto("/upstream/portal")
        page.get_by_label("Login", exact=True).fill("service")
        password = page.get_by_label("Password", exact=True)
        button = page.get_by_role("button", name="Sign in", exact=True)
        password.wait_for()
        button.wait_for()
    except NotFound:
        context.tracing.stop(path=artifacts / "trace.zip")
        raise
    context.tracing.stop()
    try:
        password.fill(token)
        button.click()
        page.get_by_role("heading", name="Statements", exact=True).wait_for()
    finally:
        context.tracing.start(screenshots=True, snapshots=True)


def download(page: Page) -> tuple[date, str]:
    link = page.get_by_role("link", name=LINK).first
    link.wait_for()
    found = LINK.match(link.inner_text().strip())
    if found is None:
        raise Stopped(MISSING["find the statement"])
    with page.expect_download() as waiting:
        link.click()
    path = waiting.value.path()
    return date.fromisoformat(found.group(1)), Path(path).read_text(encoding="utf-8")


def run(base: str, token: str, artifacts: Path, timeout: float) -> int:
    step = "sign in"
    day: date | None = None
    parsed: ParsedStatement | None = None
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("STATEMENT_JOB_CHANNEL"))
        context = browser.new_context(base_url=base, accept_downloads=True)
        context.set_default_timeout(timeout * 1000)
        page = context.new_page()
        try:
            sign_in(page, context, token, artifacts)
            step = "find the statement"
            page.get_by_role("link", name=LINK).first.wait_for()
            step = "download"
            day, text = download(page)
            step = "check"
            parsed = parse_statement(text, expected_day=day, expected_tz=AGENCY_TZ)
            step = "upload"
            status, said = post(
                base, "/api/ops/statement", token, {"day": day.isoformat(), "body": text}
            )
            if status != 200:
                raise Stopped(f"The console answered {status}. {said}".strip())
        except (NotFound, Stopped, StatementCorrupt, UnknownShape) as failed:
            if isinstance(failed, NotFound):
                detail = MISSING.get(step, "The page did not show what this step looks for.")
            elif isinstance(failed, StatementCorrupt | UnknownShape):
                detail = f"{failed} Nothing was handed in."
            else:
                detail = str(failed)
            page.screenshot(path=artifacts / "failure.png", full_page=True)
            if not (artifacts / "trace.zip").exists():
                context.tracing.stop(path=artifacts / "trace.zip")
            browser.close()
            post(
                base,
                "/api/ops/statement-job",
                token,
                {
                    "ok": False,
                    "step": step,
                    "detail": detail[:400],
                    "day": str(day) if day else None,
                },
            )
            print(f"FAILED at the step {step}: {detail}")
            print(f"Kept {artifacts / 'failure.png'} and {artifacts / 'trace.zip'}.")
            return 1
        context.tracing.stop()
        browser.close()
    rows = len(parsed.lines)
    post(
        base,
        "/api/ops/statement-job",
        token,
        {"ok": True, "step": "handed in", "detail": said, "day": day.isoformat(), "rows": rows},
    )
    print(f"handed in: the statement of {day}, {rows} rows. {said}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Hand in the newest statement from the portal.")
    parser.add_argument("--base-url", default=os.environ.get("LIVE_URL"), help="or set LIVE_URL")
    parser.add_argument("--artifacts", type=Path, default=Path("statement-job"))
    parser.add_argument("--timeout", type=float, default=15.0, help="seconds to wait for a control")
    args = parser.parse_args()
    token = os.environ.get("MACHINE_TOKEN", "")
    if not args.base_url or not token:
        print("Give --base-url or set LIVE_URL, and set MACHINE_TOKEN.")
        return 2
    args.artifacts.mkdir(parents=True, exist_ok=True)
    return run(args.base_url.rstrip("/"), token, args.artifacts, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
