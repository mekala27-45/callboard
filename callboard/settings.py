from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

AGENCY_TZ = "America/New_York"

REQUIRED = ("DATABASE_URL", "SECRET_KEY", "WEBHOOK_SECRET", "MACHINE_TOKEN")


class SettingsError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str
    secret_key: str
    webhook_secret: str
    machine_token: str
    public_base_url: str
    internal_base_url: str
    demo_mode: bool
    environment: str
    commit: str
    webhook_target: str | None = None
    anthropic_api_key: str | None = None
    alert_webhook_url: str | None = None
    static_dir: str | None = None
    sheet_file: str = "/tmp/callboard/agency-sheet.xlsx"
    model_daily_budget_cents: int = 50
    morning_report_file: str = "/tmp/callboard/morning_report.csv"

    @property
    def upstream_base_url(self) -> str:
        """Where the connectors find the vendors. The simulator is mounted in the web process,
        so the worker reaches it inside the container, not out through the public edge."""
        return self.internal_base_url + "/upstream"

    @property
    def secure_cookies(self) -> bool:
        return self.public_base_url.startswith("https://")


HOST_NAME = re.compile(r"^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)$")


def check_database_address(rest: str) -> None:
    """Refuses an address that cannot be right, before anything tries to connect with it.

    `rest` is the address after the scheme. No message here quotes any part of it. The first
    deploy is why: the password held an @, the address split there, and the driver then
    printed the tail of the password in the host log as if it were a host name.
    """
    if any(sign.isspace() for sign in rest):
        raise SettingsError(
            "DATABASE_URL holds a space or a line break. It must be one line with no spaces."
        )
    if "[your-password]" in rest.lower():
        raise SettingsError(
            "DATABASE_URL still holds the placeholder for the password. Put the password in "
            "its place, without the square brackets."
        )
    credentials, at, after = rest.partition("@")
    location = after if at else credentials
    if location.startswith("["):
        host = location[: location.find("]") + 1]
    else:
        host = re.split(r"[/:?]", location, maxsplit=1)[0]
    if not at and not host:
        return  # a local socket, with no host and no password to get wrong
    if not HOST_NAME.match(host):
        raise SettingsError(
            "DATABASE_URL does not read as an address. Where the host name should be there "
            "is a sign that no host name has. A password with an @ in it splits the address "
            "at that sign. Use a password of letters and digits, or write the sign in its "
            "percent form, which is %40 for an @."
        )


def normalize_database_url(url: str) -> str:
    """Hosts hand out postgres:// or postgresql:// strings. SQLAlchemy needs the driver named."""
    for prefix in ("postgresql+psycopg://", "postgres://", "postgresql://"):
        if url.startswith(prefix):
            rest = url[len(prefix) :]
            check_database_address(rest)
            return "postgresql+psycopg://" + rest
    raise SettingsError("DATABASE_URL must be a Postgres connection string.")


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    missing = [name for name in REQUIRED if not env.get(name)]
    if missing:
        raise SettingsError(
            "Missing environment values: " + ", ".join(missing) + ". See docs/environments.md."
        )
    # With no address given, both are this machine on the port the web process listens on.
    # A fixed 8000 here once refused every sign in on a second local instance: the Origin
    # of the browser did not match the address the service believed it had.
    local = f"http://127.0.0.1:{env.get('PORT') or '8000'}"
    public = env.get("PUBLIC_BASE_URL") or env.get("RENDER_EXTERNAL_URL") or local
    internal = env.get("INTERNAL_BASE_URL") or local
    return Settings(
        database_url=normalize_database_url(env["DATABASE_URL"]),
        secret_key=env["SECRET_KEY"],
        webhook_secret=env["WEBHOOK_SECRET"],
        machine_token=env["MACHINE_TOKEN"],
        public_base_url=public.rstrip("/"),
        internal_base_url=internal.rstrip("/"),
        demo_mode=env.get("DEMO_MODE", "0") == "1",
        environment=env.get("ENVIRONMENT", "local"),
        commit=env.get("RENDER_GIT_COMMIT") or env.get("CALLBOARD_COMMIT") or "unknown",
        webhook_target=env.get("WEBHOOK_TARGET") or None,
        anthropic_api_key=env.get("ANTHROPIC_API_KEY") or None,
        alert_webhook_url=env.get("ALERT_WEBHOOK_URL") or None,
        static_dir=env.get("STATIC_DIR") or None,
        sheet_file=env.get("SHEET_FILE") or "/tmp/callboard/agency-sheet.xlsx",
        model_daily_budget_cents=int(env.get("MODEL_DAILY_BUDGET_CENTS") or 50),
        morning_report_file=env.get("MORNING_REPORT_FILE") or "/tmp/callboard/morning_report.csv",
    )
