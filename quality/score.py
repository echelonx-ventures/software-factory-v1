import json, sys, os

role = sys.argv[1]
file = sys.argv[2]

rules = json.load(open("standards/rules.json"))
text = open(file).read().lower()

cfg = rules.get(role, {})
score = 10
reasons = []

for x in cfg.get("must_include", []):
    if x.lower() not in text:
        score -= 2
        reasons.append(f"missing: {x}")

for x in cfg.get("must_not_include", []):
    if x.lower() in text:
        score -= 3
        reasons.append(f"bad_pattern: {x}")

if len(text) < 200:
    score -= 2
    reasons.append("too_short")

score = max(score, 0)

report = {
    "role": role,
    "file": file,
    "score": score,
    "reasons": reasons
}

print(json.dumps(report, indent=2))
