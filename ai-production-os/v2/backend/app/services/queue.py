
import json

import redis

r = redis.Redis(host="localhost", port=6380, decode_responses=True)

def enqueue_project(project_id: int):

    payload = {"project_id": project_id}

    r.rpush("project_jobs", json.dumps(payload))

