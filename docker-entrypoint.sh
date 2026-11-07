#!/bin/bash -e

users=$(mongosh --quiet --host mongodb lichess --eval 'db.user4.estimatedDocumentCount()') || exit 1

if [ "$users" -gt 0 ] && [ -z "$SEED_CRON" ]; then
    echo "Database already has $users users and SEED_CRON is not set, skipping seed."
else
    /app/seed.sh
fi

if [ -n "$SEED_CRON" ]; then
    echo "Re-seeding on schedule: $SEED_CRON"
    echo "$SEED_CRON /app/seed.sh" > /app/crontab
    exec supercronic -passthrough-logs /app/crontab
fi
