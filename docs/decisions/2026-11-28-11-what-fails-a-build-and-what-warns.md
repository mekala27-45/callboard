# Licences and secrets fail the build, known vulnerabilities warn

Date: 28 November 2026

## Context

Three checks look at things other than behavior: the licences of the dependencies, secrets in the history, and known vulnerabilities in the dependencies. A deploy waits for every check.

## Decision

- The licence check fails the build. Permissive licences are on an allow list. A licence with conditions (LGPL, MPL, the font licence, the data licence of the browser tables) passes only for a package named in the script, with the reason beside it.
- The secret scan fails the build. It reads every commit and not only the files as they are now, because a secret that was committed and removed again is still leaked.
- The audits for known vulnerabilities warn on the run and do not fail it.

## Why the audits only warn

On the day an advisory comes out, a failing audit would stop every deploy, the deploy of the fix included. A warning is seen on the run and blocks nothing.

## Risk

A warning can be ignored. That is the price of never blocking the fix.
