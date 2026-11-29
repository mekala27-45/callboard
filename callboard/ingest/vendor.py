"""One integration's road to its vendor: the token, one refresh on 401, and plain outcomes."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx2
from sqlalchemy import select

from callboard.context import Context
from callboard.db import models as m
from callboard.domain.terms import IntegrationState, proper
from callboard.ingest import integrations
from callboard.ingest.payloads import TokenGrant, guard
from callboard.ingest.vault import VaultError, seal, unseal

DEFAULT_WAIT = timedelta(seconds=30)
TOKEN_MARGIN = timedelta(seconds=30)


class VendorUnavailable(Exception):
    """A 5xx or a network failure. Worth another attempt after a backoff."""


class VendorThrottled(Exception):
    def __init__(self, wait: timedelta) -> None:
        super().__init__(f"The vendor asked us to wait {int(wait.total_seconds())} seconds.")
        self.wait = wait


class NeedsReconnect(Exception):
    """The vendor refused our credentials. A person has to reconnect the integration."""


class Vendor:
    def __init__(self, ctx: Context, kind: str) -> None:
        self.ctx = ctx
        self.kind = kind
        self._token: str | None = None
        self._token_expires_at = ctx.clock.now()

    def get(self, path: str, params: dict[str, Any] | None = None) -> httpx2.Response:
        return self._send("GET", path, params=params)

    def post(self, path: str, json: dict[str, Any]) -> httpx2.Response:
        return self._send("POST", path, json=json)

    def reconnect(self) -> None:
        """Ask for a new token with the stored credentials. Raises NeedsReconnect if refused."""
        self._grant()
        integrations.mark_connected(self.ctx, self.kind)

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        token = self._current_token()
        response = self._call(method, path, token, **kwargs)
        if response.status_code == 401:
            # Refresh once. A second refusal is not a token problem any more.
            token = self._grant()
            response = self._call(method, path, token, **kwargs)
            if response.status_code == 401:
                integrations.note_reconnect_needed(
                    self.ctx, self.kind, "The vendor refused a fresh token."
                )
                raise NeedsReconnect(f"{proper(self.kind)} refused a fresh token.")
        self._raise_for(response)
        return response

    def _current_token(self) -> str:
        """The stored token while it lasts. Read from the database once per job."""
        now = self.ctx.clock.now()
        if self._token and self._token_expires_at > now + TOKEN_MARGIN:
            return self._token
        with self.ctx.sessions() as db:
            row = db.scalars(select(m.Integration).where(m.Integration.kind == self.kind)).one()
            state, cipher, expires_at = row.state, row.token_cipher, row.token_expires_at
        if state in (IntegrationState.NEEDS_RECONNECT, IntegrationState.PAUSED):
            # Do not keep knocking on a door that was closed on us.
            waits_for = (
                "needs to be reconnected" if state != IntegrationState.PAUSED else "is paused"
            )
            raise NeedsReconnect(f"{proper(self.kind)} {waits_for}.")
        if cipher and expires_at and expires_at > now + TOKEN_MARGIN:
            try:
                self._token = unseal(self.ctx.settings.secret_key, cipher)
            except VaultError:
                return self._grant()  # a token we cannot open is a token we do not have
            self._token_expires_at = expires_at
            return self._token
        return self._grant()

    def _grant(self) -> str:
        with self.ctx.sessions() as db:
            row = db.scalars(select(m.Integration).where(m.Integration.kind == self.kind)).one()
            cipher = row.credential_cipher
        try:
            secret = unseal(self.ctx.settings.secret_key, cipher)
        except VaultError as exc:
            reason = "The stored credentials cannot be opened. SECRET_KEY has probably changed."
            integrations.note_reconnect_needed(self.ctx, self.kind, reason)
            raise NeedsReconnect(
                f"{proper(self.kind)}: the stored credentials cannot be opened."
            ) from exc
        try:
            response = self.ctx.upstream.post(
                "/oauth/token",
                json={
                    "grant_type": "client_credentials",
                    "client_id": self.kind,
                    "client_secret": secret,
                },
            )
        except httpx2.HTTPError as exc:
            integrations.note_failure(
                self.ctx, self.kind, f"Token request failed: {type(exc).__name__}"
            )
            raise VendorUnavailable(f"{self.kind} token request failed.") from exc
        if response.status_code in (400, 401, 403):
            integrations.note_reconnect_needed(
                self.ctx, self.kind, "The vendor refused the stored credentials."
            )
            raise NeedsReconnect(f"{proper(self.kind)} refused the stored credentials.")
        self._raise_for(response)
        grant = guard(TokenGrant, response.json(), f"{self.kind} token grant")
        self._token = grant.access_token
        self._token_expires_at = self.ctx.clock.now() + timedelta(seconds=grant.expires_in)
        integrations.store_token(
            self.ctx,
            self.kind,
            seal(self.ctx.settings.secret_key, grant.access_token),
            self._token_expires_at,
        )
        return grant.access_token

    def _call(self, method: str, path: str, token: str, **kwargs: Any) -> httpx2.Response:
        try:
            return self.ctx.upstream.request(
                method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs
            )
        except httpx2.HTTPError as exc:
            integrations.note_failure(self.ctx, self.kind, f"Request failed: {type(exc).__name__}")
            raise VendorUnavailable(f"{self.kind} could not be reached.") from exc

    def _raise_for(self, response: httpx2.Response) -> None:
        if response.status_code == 429:
            wait = DEFAULT_WAIT
            header = response.headers.get("Retry-After", "")
            if header.isdigit():
                wait = timedelta(seconds=int(header))
            integrations.note_throttled(self.ctx, self.kind, self.ctx.clock.now() + wait)
            raise VendorThrottled(wait)
        if response.status_code >= 500:
            integrations.note_failure(
                self.ctx, self.kind, f"The vendor answered {response.status_code}."
            )
            raise VendorUnavailable(f"{self.kind} answered {response.status_code}.")
