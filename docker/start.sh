#!/bin/sh
# Bring the database schema up to date, then serve the app.
set -e

cd /app/backend

if [ -z "$DATABASE_URL" ]; then
  echo "DATABASE_URL is not set. Point it at a Postgres database with the pgvector extension." >&2
  exit 1
fi

# The database may still be starting (docker compose, or a free host that
# sleeps); try the migration a few times before giving up.
tries=0
until alembic upgrade head; do
  tries=$((tries + 1))
  if [ "$tries" -ge 10 ]; then
    echo "Could not reach the database after $tries tries." >&2
    exit 1
  fi
  echo "Database not ready, trying again in 3 seconds..."
  sleep 3
done

exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*"
