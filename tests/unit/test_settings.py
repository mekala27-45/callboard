from __future__ import annotations

import pytest

from callboard.settings import SettingsError, load_settings, normalize_database_url

BASE = {
    "DATABASE_URL": "postgresql://u:p@db.example:5432/app",
    "SECRET_KEY": "k",
    "WEBHOOK_SECRET": "w",
    "MACHINE_TOKEN": "m",
}


@pytest.mark.parametrize(
    "given",
    ["postgres://u:p@h/db", "postgresql://u:p@h/db", "postgresql+psycopg://u:p@h/db"],
)
def test_any_postgres_url_is_given_the_driver(given: str) -> None:
    assert normalize_database_url(given) == "postgresql+psycopg://u:p@h/db"


def test_a_url_for_another_database_is_refused() -> None:
    with pytest.raises(SettingsError):
        normalize_database_url("sqlite:///agency.db")


def test_missing_values_are_named_in_the_error() -> None:
    with pytest.raises(SettingsError, match="WEBHOOK_SECRET, MACHINE_TOKEN"):
        load_settings({"DATABASE_URL": BASE["DATABASE_URL"], "SECRET_KEY": "k"})


def test_demo_mode_is_off_unless_asked_for() -> None:
    assert load_settings(BASE).demo_mode is False
    assert load_settings({**BASE, "DEMO_MODE": "1"}).demo_mode is True


def test_the_host_address_is_used_when_no_address_is_set() -> None:
    settings = load_settings({**BASE, "RENDER_EXTERNAL_URL": "https://callboard.example/"})
    assert settings.public_base_url == "https://callboard.example"
    assert settings.upstream_base_url == "https://callboard.example/upstream"
    assert settings.secure_cookies is True
