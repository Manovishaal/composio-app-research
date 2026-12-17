"""Command line for the whole study. Run `python run.py --help`."""
import argparse
import json
import random
import sys
import threading
import time
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from pathlib import Path

from dotenv import load_dotenv

from pipeline import agent, llm, page, score, tools
from pipeline.schema import Pages

ROOT = Path(__file__).parent
DATA = ROOT / "data"
APPS = json.loads((DATA / "apps.json").read_text(encoding="utf-8"))


def save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def pick(ids: str | None) -> list[dict]:
    wanted = {int(i) for i in ids.split(",")} if ids else None
    return [a for a in APPS if wanted is None or a["id"] in wanted]


def each(apps: list[dict], stage: str, work, workers: int) -> int:
    """Run work(app) in parallel. Finished apps are skipped, so a stopped run can resume."""
    todo = [a for a in apps if not (DATA / stage / f"{a['id']:03}.json").exists()]
    print(f"{stage}: {len(todo)} to do, {len(apps) - len(todo)} already done")
    failed, stop = 0, threading.Event()

    def guarded(app):
        if stop.is_set():
            raise CancelledError
        try:
            return work(app)
        except llm.QuotaReached:
            stop.set()
            raise

    with ThreadPoolExecutor(workers) as pool:
        jobs = {pool.submit(guarded, a): a for a in todo}
        for job in as_completed(jobs):
            a = jobs[job]
            try:
                save(DATA / stage / f"{a['id']:03}.json", job.result())
                print(f"  ok    {a['id']:3} {a['name']}")
            except CancelledError:
                failed += 1
            except Exception as e:
                failed += 1
                print(f"  FAIL  {a['id']:3} {a['name']}: {type(e).__name__}: {str(e)[:200]}")
    if stop.is_set():
        print("Stopped: the free quota looks used up. Run the same command again after it resets.")
    log = DATA / "usage.jsonl"
    if log.exists():
        rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        today = sum(r["at"].startswith(time.strftime("%Y-%m-%d")) for r in rows)
        print(f"model calls answered: {len(rows)} in total, {today} today")
    return failed


def main() -> int:
    load_dotenv(ROOT / ".env")
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="check keys and Composio tools before spending anything")
    for name, text in (("research", "first pass"), ("verify", "check and correct the first pass"),
                       ("quotes", "run only the checks that need no model, for apps verify has not reached")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--ids", help="comma separated app ids; default is all 100")
        s.add_argument("--workers", type=int, default=2)
    sub.add_parser("sheet", help="write the grading sheet for the human check")
    sub.add_parser("score", help="score both passes against data/human_key.json")
    sub.add_parser("page", help="build dist/index.html")
    a = p.parse_args()

    if a.cmd == "doctor":
        print("model answers in the right shape:", llm.ask(0, "doctor", "Reply with JSON.", "Put https://example.com in urls.", Pages))
        hits = tools.search("Stripe API authentication docs")
        print(f"search works ({len(tools.links(hits))} links returned)")
        return 0
    if a.cmd == "research":
        return bool(each(pick(a.ids), "pass1", agent.research, a.workers))
    if a.cmd == "verify":
        apps = [x for x in pick(a.ids) if (DATA / "pass1" / f"{x['id']:03}.json").exists()]

        def work(app):
            first = json.loads((DATA / "pass1" / f"{app['id']:03}.json").read_text(encoding="utf-8"))
            return agent.verify(app, first)
        return bool(each(apps, "final", work, a.workers))
    if a.cmd == "quotes":
        def recheck(app):
            first = json.loads((DATA / "pass1" / f"{app['id']:03}.json").read_text(encoding="utf-8"))
            problems, quotes = agent.find_problems(app, first["finding"])
            return {"quotes": quotes, "open_problems": problems}
        return bool(each([x for x in pick(a.ids) if not (DATA / "final" / f"{x['id']:03}.json").exists()], "quotes", recheck, a.workers))
    if a.cmd == "sheet":
        path = DATA / "sample.json"
        if not path.exists():  # two per category, fixed seed, so the sample cannot be picked to flatter the agent
            rng = random.Random(2026)
            cats = list(dict.fromkeys(x["category"] for x in APPS))
            save(path, sorted(x["id"] for c in cats for x in rng.sample([y for y in APPS if y["category"] == c], 2)))
        ids = json.loads(path.read_text())
        drafts = DATA / "grading_drafts.json"
        drafts = json.loads(drafts.read_text(encoding="utf-8")) if drafts.exists() else None
        print("wrote", score.write_sheet([x for x in APPS if x["id"] in ids], ROOT / "grading_sheet.html", drafts))
        return 0
    if a.cmd == "score":
        result = score.score(DATA)
        save(DATA / "score.json", result)
        print(json.dumps({k: v for k, v in result.items() if k != "misses"}, indent=1))
        return 0
    if (DATA / "human_key.json").exists():  # keep the score in step with the results
        save(DATA / "score.json", score.score(DATA))
    print("wrote", page.build(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
