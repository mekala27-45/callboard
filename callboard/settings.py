from __future__ import annotations

import os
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

    @property
    def upstream_base_url(self) -> str:
        """Where the connectors find the vendors. The simulator is mounted in the web process,
        so the worker reaches it inside the container, not out through the public edge."""
        return self.internal_base_url + "/upstream"

    @property
    def secure_cookies(self) -> bool:
        return self.public_base_url.startswith("https://")


def normalize_database_url(url: str) -> str:
    """Hosts hand out postgres:// or postgresql:// strings. SQLAlchemy needs the driver named."""
    for prefix in ("postgresql+psycopg://", "postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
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
    )
