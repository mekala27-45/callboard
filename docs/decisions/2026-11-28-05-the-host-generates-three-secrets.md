# The host generates three of the five secrets

Date: 28 November 2026

## Context

The service needs `DATABASE_URL`, `SECRET_KEY`, `WEBHOOK_SECRET`, `MACHINE_TOKEN` and, later, `ANTHROPIC_API_KEY`. The setup notes had the owner make four random values and paste five.

## Decision

The blueprint lets the host generate `SECRET_KEY`, `WEBHOOK_SECRET` and `MACHINE_TOKEN`. The owner pastes two values: the database address and the model key. `MACHINE_TOKEN` is then copied once from the host into the secrets of the repository, so the outside monitor can report its results.

Fewer values typed by hand means fewer places for a typing mistake, and no secret passes through a chat or a file on the way.

## Risk

A service created again from the blueprint gets new values. Sessions end. The stored vendor credentials can no longer be opened with the new `SECRET_KEY`. For the simulated vendors the boot step seals them again. A real vendor would need a reconnect, and the integration says so on the Systems page instead of failing quietly.
