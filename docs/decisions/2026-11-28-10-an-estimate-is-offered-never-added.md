# An estimate is offered beside a total, never added to it

Date: 28 November 2026

## Context

A total counts verified cells only and says how many it leaves out. People still ask what the number would be with the rest.

## Options

1. Show nothing but the verified part.
2. Add the cells that are not verified and mark the total.
3. Keep the total as it is and offer the other number beside it, labeled as an estimate.

## Decision

Option 3. The panel of a number shows what it would be with the cells that are left out, and says that this part is not verified. The portfolio has a switch that shows the estimate under each total. The address keeps the switch (`?estimates=1`), and it is off unless someone turns it on.

## Risk

An estimate copied out of the page loses its label. The exports planned for the next phase carry the status of every number for that reason.
