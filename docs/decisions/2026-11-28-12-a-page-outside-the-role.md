# A page outside the role looks like a page that does not exist

Date: 28 November 2026

## Context

Every access decision is made by the service, from the session. The interface only decides what to draw. An operator who typed the address of the portfolio got the frame of that page with a refusal inside it. Today also told an operator that no alert is open, although operators are sent no alerts.

## Decision

The interface guards each page with the permission its navigation link already uses. A page outside the role shows the same text as an address that leads nowhere, and asks the service nothing. A section whose data the role is not sent is not drawn at all, so that an empty list cannot read as all clear.

The service is unchanged: a route outside the role answers 403, a creator outside the scope answers 404, and the fault switches answer 404 to anyone but an admin in demo mode.

## Risk

The guard in the interface can drift from the matrix on the service. The service still refuses, so the worst case is a page that draws a refusal, which is where this started.
