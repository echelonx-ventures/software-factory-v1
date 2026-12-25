
import json

import time

import redis

from sqlalchemy import create_engine, text

REDIS = redis.Redis(host="localhost", port=6380, decode_responses=True)

DATABASE_URL = "postgresql://app:app@localhost:5435/ai_factory"

engine = create_engine(DATABASE_URL)

def set_status(project_id, status, output=None):

    with engine.begin() as conn:

        if output is None:

            conn.execute(

                text("update projects set status=:s where id=:id"),

                {"s": status, "id": project_id}

            )

        else:

            conn.execute(

                text("""

                    update projects

                    set status=:s, output=:o

                    where id=:id

                """),

                {"s": status, "o": output, "id": project_id}

            )

while True:

    item = REDIS.blpop("project_jobs", timeout=5)

    if not item:

        continue

    _, raw = item

    job = json.loads(raw)

    pid = job["project_id"]

    print("START", pid)

    set_status(pid, "running")

    time.sleep(5)

    output = f"AI completed project {pid}. Deliverables generated."

    set_status(pid, "done", output)

    print("DONE", pid)

