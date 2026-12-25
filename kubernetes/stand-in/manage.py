"""Honours the migration command of ross_shopping_list: python manage.py migrate --noinput"""

import os
import sys

import psycopg

MIGRATIONS = {
    1: "CREATE TABLE visit (id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now())",
}

if __name__ == "__main__":
    if sys.argv[1:2] != ["migrate"]:
        raise SystemExit("Only the migrate command exists.")
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        db.execute("CREATE TABLE IF NOT EXISTS migration (id int PRIMARY KEY)")
        db.execute("LOCK TABLE migration")
        applied = {row[0] for row in db.execute("SELECT id FROM migration")}
        for number, statement in MIGRATIONS.items():
            if number not in applied:
                db.execute(statement)
                db.execute("INSERT INTO migration VALUES (%s)", (number,))
                print(f"applied {number}")
