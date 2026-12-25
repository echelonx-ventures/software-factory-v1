import json
from pathlib import Path

pricing = json.loads(Path("revenue/pricing.json").read_text())

print("AI Production OS CEO Snapshot")
print("=" * 40)

for p in pricing["plans"]:
    print(f'{p["name"]}: ${p["monthly_usd"]}/mo')

print("\nTargets")
print("- 100 Starter = $2,900 MRR")
print("- 100 Growth = $14,900 MRR")
print("- 50 Scale = $39,950 MRR")
print("- 10 Enterprise = $49,990 MRR")
