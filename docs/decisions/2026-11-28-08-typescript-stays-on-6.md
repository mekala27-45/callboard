# TypeScript stays on 6.0

Date: 28 November 2026

## Context

typescript-eslint 8 refuses TypeScript 7: its peer range ends below 6.1. Without the linter the strict rules on the interface are not enforced.

## Decision

TypeScript is pinned to 6.0.x. The pin goes when typescript-eslint accepts 7.

## Risk

None for the behavior of the interface. The pin has to be lifted by hand.
