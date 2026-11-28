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


# Made up values. The shape is the one a hosted pooler hands out.
SPLIT = (
    "postgresql://postgres.abcdefgh:Kestrel@Lane77@aws-0-us-east-1.pooler.example.com:5432/postgres"
)


def test_a_password_with_an_at_sign_is_refused_and_no_part_of_the_address_is_quoted() -> None:
    with pytest.raises(SettingsError) as refused:
        normalize_database_url(SPLIT)
    message = str(refused.value)
    assert "password with an @" in message and "%40" in message
    for part in ("Kestrel", "Lane77", "pooler", "abcdefgh", "5432"):
        assert part not in message


def test_the_same_password_in_percent_form_is_accepted() -> None:
    written = SPLIT.replace("Kestrel@Lane77", "Kestrel%40Lane77")
    assert normalize_database_url(written) == written.replace(
        "postgresql://", "postgresql+psycopg://"
    )


@pytest.mark.parametrize(
    ("address", "says"),
    [
        ("postgresql://u:[YOUR-PASSWORD]@db.example:5432/app", "placeholder for the password"),
        ("postgresql://u:p@db.example:5432/app\n", "a space or a line break"),
        ("postgresql://u: p@db.example:5432/app", "a space or a line break"),
        ("postgresql://u:p@db.exa#mple:5432/app", "does not read as an address"),
        ("postgresql://u:p@@db.example/app", "does not read as an address"),
    ],
)
def test_an_address_that_cannot_be_right_is_refused_before_anything_connects(
    address: str, says: str
) -> None:
    with pytest.raises(SettingsError, match=says):
        normalize_database_url(address)


@pytest.mark.parametrize(
    "address",
    [
        "postgresql://u:p@127.0.0.1:5432/app",
        "postgresql://u:p@[::1]:5432/app",
        "postgresql://u:p/with/slashes@db.example/app",
        "postgresql://localhost/app",
        "postgresql:///app",
        "postgresql://u:p@db.example:5432/app?sslmode=require",
    ],
)
def test_an_ordinary_address_passes(address: str) -> None:
    assert normalize_database_url(address).endswith(address.split("://", 1)[1])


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
