# A budget for database connections

Date: 28 November 2026

## Context

The hosted Postgres is reached through a pooler that allows 15 sessions on the free plan. During a deploy two containers run side by side for about a minute. Each container has three processes with their own pools.

## Decision

| Process | Pool | Overflow |
|---|---|---|
| web | 2 | 3 |
| worker | 3 | 2 |
| emitter | 1 | 1 |
| boot | 1 | 1 |

One container idles at six connections, two at twelve. The web process serves at most eight requests at a time. The boot step waits up to two minutes for the database. When no connection can be had, the service answers 503 with `Retry-After: 5`, and the interface tries again.

## Risk

Two containers under load at the same moment can ask for more than 15. A request then gets the 503 and is tried again. The numbers are constants in each entry module. They become settings the day the plan of the database changes.
