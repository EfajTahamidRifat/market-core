# ADR 0006: Opaque bearer tokens for the API

Status: accepted

## Decision
Sign-in returns a random 32-byte token. Only its SHA-256 is stored in `access_tokens`
with an expiry (12 hours by default) and a revoked flag. Clients send
`Authorization: Bearer <token>`.

## Why
- Revocation is immediate (logout, password change, role change, disabling a customer).
- No signing keys to rotate, no JWT algorithm pitfalls.
- Browsers never attach the header automatically, so the JSON API needs no CSRF tokens.

## Consequences
One indexed lookup per request. When the server-rendered UI is built it will use
cookie sessions with CSRF protection; that is a separate decision for that phase.
