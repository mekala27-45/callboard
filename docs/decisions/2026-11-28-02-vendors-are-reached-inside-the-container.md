# The service reaches the simulated vendors inside the container

Date: 28 November 2026

## Context

The plan had the connectors call the simulated vendors at the public address of the service, and the vendors deliver their webhooks to the public address too. During a deploy the public address still points at the old container for a while. A new container that pulls through it talks to the old simulator, or to nothing.

## Options

1. The public address for both directions, as planned.
2. The loopback address inside the container (`127.0.0.1` and the port), with a setting to point either direction somewhere else.

## Decision

Option 2. `INTERNAL_BASE_URL` and `WEBHOOK_TARGET` default to the loopback address. The requests are still real HTTP with real signatures, so the connectors do not know the difference.

## Risk

The path through the proxy of the host is not used by the pulls. The outside monitor covers that path: it runs the smoke test against the public address every 15 minutes.
