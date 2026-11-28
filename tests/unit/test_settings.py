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
    assert settings.secure_cookies is True


def test_a_local_instance_on_another_port_knows_its_own_address() -> None:
    # The Origin check compares a write with this address. It has to follow the port.
    assert load_settings(BASE).public_base_url == "http://127.0.0.1:8000"
    assert load_settings({**BASE, "PORT": "8001"}).public_base_url == "http://127.0.0.1:8001"
    named = load_settings({**BASE, "PORT": "8001", "PUBLIC_BASE_URL": "http://board.test"})
    assert named.public_base_url == "http://board.test"


def test_the_processes_reach_each_other_inside_the_container() -> None:
    hosted = load_settings(
        {**BASE, "RENDER_EXTERNAL_URL": "https://callboard.example", "PORT": "10000"}
    )
    assert hosted.internal_base_url == "http://127.0.0.1:10000"
    assert hosted.upstream_base_url == "http://127.0.0.1:10000/upstream"
    assert load_settings(BASE).upstream_base_url == "http://127.0.0.1:8000/upstream"
    split = load_settings({**BASE, "INTERNAL_BASE_URL": "http://web.internal:8000/"})
    assert split.upstream_base_url == "http://web.internal:8000/upstream"
