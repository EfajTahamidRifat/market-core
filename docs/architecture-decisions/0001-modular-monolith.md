# ADR 0001: Modular monolith

Status: accepted

## Context
One store, one team, one database. Orders, payments and inventory must change together
in single transactions.

## Decision
Build one Flask application with a module per business domain and a shared PostgreSQL
database. Background work runs in Celery workers from the same codebase.

## Consequences
- Cross-domain operations (checkout reserves stock, counts a coupon and creates an order)
  are plain database transactions, not distributed sagas.
- One deploy unit and one set of tests.
- Module boundaries are a convention enforced by review, not by the runtime. If a module
  ever needs to scale separately, its service layer is the seam to split on.
- Microservices were rejected: no requirement needs independent scaling or deployment.
