"""Compare ChatGPT's blind answers in data/chatgpt with the agent's. This measures agreement between two models, not accuracy."""
import json
from pathlib import Path

DATA = Path(__file__).parent / "data"
FIELDS = ("auth_methods", "access", "api_types", "api_breadth", "mcp", "verdict")
answers = {}
for path in sorted((DATA / "chatgpt").glob("reply_*.json")):
    answers.update(json.loads(path.read_text(encoding="utf-8")))

for stage in ("pass1", "final"):
    agree, apps = dict.fromkeys(FIELDS, 0), 0
    print(f"\n{stage}")
    for app, theirs in answers.items():
        path = DATA / stage / f"{int(app):03}.json"
        if not path.exists():
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        apps += 1
        for field in FIELDS:
            ours, other = record["finding"][field], theirs[field]
            if (set(ours) == set(other)) if isinstance(ours, list) else ours == other:
                agree[field] += 1
            else:
                print(f"  {record['app']['name']:14} {field:13} agent {ours} | ChatGPT {other}")
    print(f"  {apps} of {len(answers)} apps ready; {sum(agree.values())} of {apps * len(FIELDS)} answers agree; by field {agree}")
