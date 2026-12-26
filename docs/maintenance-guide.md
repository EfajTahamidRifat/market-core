# Maintenance guide

## Routine
| Task | How often | Command or place |
|---|---|---|
| Check backups and restore test | monthly | `backup-and-recovery.md` |
| Dependency updates | monthly | edit `requirements.txt`, run CI; `pip-audit -r requirements.txt` |
| Review audit log for unusual staff actions | weekly | `GET /api/v1/admin/audit-logs` |
| Review low stock | daily | `GET /api/v1/admin/inventory?low_stock=true` |
| Review refunds waiting for a decision | daily | `GET /api/v1/admin/refunds?status=requested` |
| Failed notifications | weekly | `notifications` rows with `status = 'failed'` |

Expired tokens are deleted daily by the `purge_expired_tokens` job.

## Changing the schema
1. Edit the models.
2. `flask db migrate -m "describe the change"` and read the generated file.
3. `flask db upgrade` locally, then `flask db check` must say no changes.
4. Commit the model change and migration together.

## Adding an endpoint
Use the `endpoint` decorator with request and response models and the right `auth`
value, then run `flask export-openapi` and commit `docs/openapi.json`. The access-control
and OpenAPI tests pick the new route up automatically.

## Adding a staff permission
Add it to `PERMISSIONS` and the roles in `app/modules/identity/permissions.py`, then run
`flask seed-roles` on each environment.
