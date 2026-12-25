import json, sys

role = sys.argv[1]

with open("config/models.json") as f:
    data = json.load(f)

matches = []

for m in data["models"]:
    if m["enabled"] and role in m["roles"]:
        matches.append(m)

matches = sorted(matches, key=lambda x: x["priority"], reverse=True)

if matches:
    print(matches[0]["name"])
else:
    print("phi4")
