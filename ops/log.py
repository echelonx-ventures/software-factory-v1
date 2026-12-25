from datetime import datetime
import sys, os

os.makedirs("logs", exist_ok=True)

msg = " ".join(sys.argv[1:])

with open("logs/events.log","a") as f:
    f.write(f"{datetime.now()} | {msg}\n")
