# An account incident marks the account, and a replaced account keeps the mark

Date: 28 November 2026

## Context

An account can get a warning, a restriction or a ban from its platform, and the agency can lose its way in. The seeded accounts had a health state and an access state that nothing ever changed. Two questions needed an answer: who may do what with an incident, and what the account shows while one is open.

## Decision

- An operator may report an incident on an account they post for, and add notes. They are the first to notice. Moving an incident along is for the account manager and the operations manager.
- The account manager of the creator owns the incident, whoever reported it.
- An active incident always has a date for the next follow up, at most 30 days ahead. The database refuses an active incident without one.
- A move is checked field by field: where it may go from its state, a note that says what happened, a case number for an appeal, a date while it stays active.
- The account shows the worst of what is still against it. Recovered and closed take the mark off. Replaced does not: an account that was replaced did not recover.
- The timeline is append only, enforced by the database, like the audit log.
- Opening and moving are written to the audit log with the state of the account before and after.

## What is left out

A banned or locked account keeps its posting plan on the board for today. The board does not say yet that those posts cannot be made, so they can show as due or as missed. That needs its own state in the cadence rules, next to cannot confirm, and it is not built.

## Risk

Two managers can move the same incident in the same minute. The row is locked while a move is checked and written, so the second one is checked against the state the first one left, and is refused if that move no longer exists.
