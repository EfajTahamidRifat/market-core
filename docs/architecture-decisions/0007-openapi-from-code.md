# ADR 0007: OpenAPI generated from route metadata

Status: accepted

## Decision
Every API view uses the `endpoint` decorator, which records summary, tags, request and
response Pydantic models, status code and required permission. `app/modules/docs/openapi.py`
builds an OpenAPI 3.1 document from the URL map at `/api/v1/openapi.json`.

## Why
The documentation cannot drift from the code. A test fails if any `/api/v1` route is
missing from the document, and another test calls every permission-protected route as a
customer and expects 403.
