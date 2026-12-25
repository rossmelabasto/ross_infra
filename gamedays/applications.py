"""The two images the platform runs, and the traffic each one gets."""

import json
import subprocess
import uuid

from load import Client, Request, Sample


class StandIn:
    """Every page of the stand-in writes a row."""

    table, column = "visit", "id"
    # Makes a query that every request needs take 600 ms more.
    slow = """
        CREATE FUNCTION gameday_slow() RETURNS trigger LANGUAGE plpgsql AS
          $$ BEGIN PERFORM pg_sleep(0.6); RETURN NEW; END $$;
        CREATE TRIGGER gameday_slow BEFORE INSERT ON visit
          FOR EACH ROW EXECUTE FUNCTION gameday_slow()"""
    fast = "DROP FUNCTION gameday_slow CASCADE"

    def __init__(self, client: Client, env: dict[str, str]):
        self.client = client

    def next(self, number: int) -> Request:
        return Request("/")

    def lost_writes(self, samples: list[Sample]) -> int | None:
        return None


class ShoppingList:
    """Reads a household four times out of five, and adds an item the fifth."""

    table, column = "shopping_item", "text"
    slow = """
        CREATE FUNCTION gameday_slow() RETURNS boolean LANGUAGE plpgsql AS
          $$ BEGIN PERFORM pg_sleep(0.6); RETURN true; END $$;
        ALTER TABLE shopping_member ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY;
        CREATE POLICY gameday_slow ON shopping_member USING ((SELECT gameday_slow()))"""
    fast = """
        ALTER TABLE shopping_member DISABLE ROW LEVEL SECURITY, NO FORCE ROW LEVEL SECURITY;
        DROP POLICY gameday_slow ON shopping_member;
        DROP FUNCTION gameday_slow"""

    def __init__(self, client: Client, env: dict[str, str]):
        self.client, self.env = client, env
        self.headers = {"Content-Type": "application/json"}
        user, password = f"gameday-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
        create = (
            "import sys; from django.contrib.auth import get_user_model as m; "
            f"m().objects.create_user('{user}', password=sys.stdin.readline().strip())"
        )
        self.manage(create, password)
        login = {"username": user, "password": password, "device_name": "gameday"}
        self.headers["Authorization"] = f"Bearer {self.post('auth/tokens', login)['token']}"
        household = self.post("households", {"name": "Game day"})
        self.household = f"/api/v1/households/{household['id']}"

    def manage(self, code: str, stdin: str) -> None:
        command = ["kubectl", "--namespace", "shop", "exec", "-i", "deployment/shop", "--"]
        done = subprocess.run(
            [*command, "python", "manage.py", "shell", "--no-imports", "--command", code],
            input=stdin,
            env=self.env,
            capture_output=True,
            text=True,
        )
        if done.returncode:
            raise RuntimeError(done.stderr)

    def post(self, path: str, body: dict) -> dict:
        request = Request(f"/api/v1/{path}", "POST", self.headers, json.dumps(body))
        status, answer = self.client.send(request)
        if status != 201:
            raise RuntimeError(f"POST {path}: {status} {answer.decode()}")
        return json.loads(answer)

    def next(self, number: int) -> Request:
        if number % 5:
            return Request(f"{self.household}/items?limit=20", headers=self.headers)
        identifier = str(uuid.uuid4())
        body = json.dumps({"id": identifier, "text": f"item {number}"})
        return Request(f"{self.household}/items", "POST", self.headers, body, identifier)

    def lost_writes(self, samples: list[Sample]) -> int:
        """Items the application confirmed and the database does not have."""
        query = ["psql", "-U", "postgres", "-d", "shop", "-Atc", "SELECT id FROM shopping_item"]
        command = ["kubectl", "--namespace", "shop", "exec", "postgres-0", "--", *query]
        done = subprocess.run(command, env=self.env, capture_output=True, text=True, check=True)
        stored = set(done.stdout.split())
        return sum(s.write_id not in stored for s in samples if s.write_id and not s.failed)
