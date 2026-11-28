# A deploy starts only after every check has passed

Date: 28 November 2026

## Context

The host can deploy on every push to main, or wait for the checks on that commit.

## Options

1. Deploy on push. Fast, and a red build can go live.
2. Deploy after the checks (`autoDeployTrigger: checksPass` in `render.yaml`).

## Decision

Option 2. The image job builds the container, starts it on an empty database, runs the smoke test and then the browser tests against it. Nothing reaches the live address that has not done that.

Two consequences follow. A commit with no checks at all never deploys. And the outside monitor must end green also when the live service is down, because its result is a check on the commit too. It reports a failure through an issue instead.

## Risk

A deploy starts about twelve minutes after the merge. A fix for a live fault waits that long as well. The way around it is a manual deploy from the dashboard of the host.
