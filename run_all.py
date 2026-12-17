"""Run research and verification for all 100 apps unattended, retrying failures and waiting out quota resets."""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
ROUNDS, PAUSE = 40, 30 * 60


def count(stage: str) -> int:
    return len(list((ROOT / "data" / stage).glob("*.json")))


for n in range(ROUNDS):
    before = count("pass1") + count("final")
    for step in ("research", "verify"):
        subprocess.run([sys.executable, "-u", "-W", "ignore", "run.py", step], cwd=ROOT)
    now = count("pass1") + count("final")
    print(f"{time.strftime('%H:%M')} round {n + 1}: first pass {count('pass1')}, verified {count('final')} of 100", flush=True)
    if now == 200:
        break
    if n >= 3 and now == before and now >= 180:
        print("The remaining apps keep failing; stopping so a person can look.")
        break
    time.sleep(60 if now - before > 10 else PAUSE)
subprocess.run([sys.executable, "run.py", "page"], cwd=ROOT)
