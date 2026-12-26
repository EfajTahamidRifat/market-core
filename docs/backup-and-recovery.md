# Backup and recovery

What needs backing up: the PostgreSQL database and the `uploads` volume (product images).
Redis holds only queues and rate-limit counters; pending emails are also stored in
PostgreSQL and re-queued by the retry job, so Redis does not need backups.

## Daily database backup
```bash
mkdir -p /var/backups/market
docker compose exec -T db pg_dump -U market -Fc market > /var/backups/market/market-$(date +%F).dump
find /var/backups/market -name '*.dump' -mtime +14 -delete
```
Run it from cron, copy the files off the server (for example to object storage), and
keep at least 14 days.

## Uploads
```bash
docker run --rm -v market-core_uploads:/data -v /var/backups/market:/backup alpine \
  tar czf /backup/uploads-$(date +%F).tgz -C /data .
```

## Restore
```bash
docker compose stop web worker beat
docker compose exec -T db dropdb -U market market
docker compose exec -T db createdb -U market market
docker compose exec -T db pg_restore -U market -d market < /var/backups/market/market-YYYY-MM-DD.dump
docker compose up -d
```

## Verify backups
Once a month, restore the latest dump into a scratch database and check it:
```bash
docker compose exec -T db createdb -U market restore_check
docker compose exec -T db pg_restore -U market -d restore_check < latest.dump
docker compose exec -T db psql -U market -d restore_check -c "select count(*) from orders"
docker compose exec -T db dropdb -U market restore_check
```

## After a restore
Payments made after the backup exist in Stripe but not in the database. Compare Stripe's
payments list for that period with the `payments` table and contact affected customers.
Provider idempotency keys include the order number, so restored orders do not collide
with new ones.

Status: these procedures are documented but have not been rehearsed on a server yet.
