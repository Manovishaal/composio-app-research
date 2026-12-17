"""Build the case study: one self-contained HTML file, readable without JavaScript. Every number is counted from data/."""
import html
import json
from collections import Counter
from pathlib import Path

from .schema import GRADED
from .score import LABEL, same

ACCESS = {"self_serve_free": "Free self-serve", "self_serve_trial": "Trial", "paid_plan": "Paid plan",
          "admin_approval": "Vendor approval", "partner_gated": "Partner or sales", "no_public_api": "No public API"}
GROUPS = [("Self-serve", ("self_serve_free", "self_serve_trial")), ("Paid plan", ("paid_plan",)),
          ("Vendor approval", ("admin_approval",)), ("Partner, sales or no API", ("partner_gated", "no_public_api"))]
AUTH = {"oauth2": "OAuth 2.0", "api_key": "API key", "basic": "Basic", "token": "Token", "other": "Other", "none": "None"}
VERDICT = {"ready": ("●", "Ready"), "ready_with_friction": ("◐", "Ready, with friction"), "blocked": ("○", "Blocked")}
BLOCKER = {"none": "None", "paid_plan": "Paid plan", "approval_or_review": "Approval or review", "partnership": "Partnership",
           "no_public_api": "No public API", "thin_docs": "Thin docs", "local_tool_needs_hosting": "Local tool, needs hosting",
           "other": "Other"}


def e(s) -> str:
    return html.escape(str(s), quote=True)


def read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def load(root: Path) -> dict:
    d = root / "data"
    key = read(d / "human_key.json", {"apps": {}})["apps"]
    apps, rows = read(d / "apps.json", []), []
    for a in apps:
        r = read(d / "final" / f"{a['id']:03}.json", None)
        rechecked = bool(r)
        if not r:  # fall back to the first pass, with the checks that need no model, and label the row
            r = read(d / "pass1" / f"{a['id']:03}.json", None)
            if not r:
                continue
            r |= read(d / "quotes" / f"{a['id']:03}.json", {"quotes": [], "open_problems": []}) | {"changed": [], "history": []}
        # The table shows the human's answer where one exists. The accuracy score still uses the agent's own answer.
        truth = {k: v for k, v in key.get(str(a["id"]), {}).items() if k in GRADED and v}
        fixed = [k for k, v in truth.items() if not same(r["finding"][k], v)]
        rows.append({**a, **r["finding"], **truth, "quotes": r["quotes"], "changed": r["changed"], "human_fixed": fixed,
                     "rechecked": rechecked, "human_checked": bool(truth),
                     "open_problems": r["open_problems"],
                     "caught": Counter(p["by"] for h in r["history"] for p in h["problems"])})
    usage = d / "usage.jsonl"
    calls = [json.loads(x) for x in usage.read_text(encoding="utf-8").splitlines()] if usage.exists() else []
    return {"rows": rows, "total": len(apps), "score": read(d / "score.json", None),
            "notes": read(d / "human_notes.json", []), "site": read(d / "site.json", {}), "calls": [c for c in calls if c["stage"] != "doctor"]}


def patterns(rows: list[dict]) -> dict:
    n = len(rows)
    cats = {}
    for r in rows:
        group = next(i for i, (_, v) in enumerate(GROUPS) if r["access"] in v)
        cats.setdefault(r["category"], [0] * len(GROUPS))[group] += 1
    auth = Counter(a for r in rows for a in set(r["auth_methods"]))
    block = Counter(r["main_blocker"] for r in rows if r["main_blocker"] != "none")
    ready = [r for r in rows if r["verdict"] == "ready"]
    easy = sorted((r for r in ready if r["api_breadth"] in ("broad", "moderate") and not r["needs_human"] and not r["open_problems"]
                   and (r["rechecked"] or r["human_checked"])),
                  key=lambda r: (r["mcp"] == "official", r["api_breadth"] != "broad", r["id"]))
    reach = [r for r in rows if r["access"] in ("admin_approval", "partner_gated")]
    order = sorted(cats, key=lambda c: (-cats[c][0] / sum(cats[c]), c))
    lines = []
    if n:
        alone = sum(c[0] for c in cats.values())
        lines.append((f"{len(ready)} of {n} apps look ready to become a toolkit today",
                      f"The agent found that a developer can get working credentials alone for {alone} of {n}."))
        top = auth.most_common(2)
        both = sum({"oauth2", "api_key"} <= set(r["auth_methods"]) for r in rows)
        second = f"{AUTH[top[1][0]]} follows on {top[1][1]}. " if len(top) > 1 else ""
        lines.append((f"{AUTH[top[0][0]]} is the most common auth method, on {top[0][1]} of {n} apps",
                      f"{second}{both} support both OAuth 2.0 and API keys."))
        if len(order) > 1:
            a, b = order[0], order[-1]
            def tied(c):
                return " and ".join(x for x in order if cats[x][0] / sum(cats[x]) == cats[c][0] / sum(cats[c]))
            lines.append((f"Most open: {tied(a)}. Most gated: {tied(b)}",
                          f"Self-serve: {cats[a][0]} of {sum(cats[a])} apps against {cats[b][0]} of {sum(cats[b])}."))
        if block:
            b, c = block.most_common(1)[0]
            lines.append((f"The most common blocker is: {BLOCKER[b].lower()}",
                          f"It is the main obstacle for {c} of the {sum(block.values())} apps where one was named."))
        official = sum(r["mcp"] == "official" for r in rows)
        lines.append((f"{official} of {n} vendors already publish an MCP server",
                      f"{sum(r['mcp'] != 'official' for r in easy)} of the {len(easy)} easy wins below have no official one yet."))
    return {"n": n, "lines": lines, "cats": cats, "order": order, "auth": auth, "block": block, "easy": easy, "reach": reach}


def bars(counter: Counter, names: dict, n: int) -> str:
    return "".join(f'<div class="bar" title="{e(names[k])}: {c} of {n}"><span>{e(names[k])}</span>'
                   f'<i><b style="width:{100 * c / n:.1f}%"></b></i><em>{c}</em></div>' for k, c in counter.most_common())


def stacked(p: dict) -> str:
    out = ['<div class="legend">' + "".join(f'<span><i class="k s{i}"></i>{e(g)}</span>' for i, (g, _) in enumerate(GROUPS)) + "</div>"]
    for c in p["order"]:
        v = p["cats"][c]
        seg = "".join(f'<b class="s{i}" style="flex:{x}" title="{e(c)}, {e(GROUPS[i][0])}: {x} of {sum(v)}">{x}</b>'
                      for i, x in enumerate(v) if x)
        out.append(f'<div class="stack"><span>{e(c)}</span><div>{seg}</div></div>')
    return "".join(out)


def show(v) -> str:
    names = ACCESS | AUTH | {k: x[1] for k, x in VERDICT.items()}
    return ", ".join(names.get(x, x.replace("_", " ")) for x in (v if isinstance(v, list) else [v]))


def accuracy(s: dict | None) -> str:
    if not s or not (s["total"]["n"] or s["first"]["apps"]):
        return '<p class="warn">The human accuracy check has not been done yet, so this page makes no accuracy claim.</p>'
    t, one = s["total"], s["first"]
    whole = one["apps"] == s["apps_graded"]  # every graded app has been through both passes

    def part(x, n):
        return f"{x} of {n} ({100 * x / n:.0f}%)"

    rows = "".join(f"<tr><td>{LABEL[f]}</td><td>{part(v['pass1'], v['n'])}</td><td>{part(v['final'], v['n'])}</td></tr>"
                   for f, v in s["by_field"].items() if v["n"])
    miss = "".join(f"<tr><td>{e(m['app'])}</td><td>{LABEL[m['field']]}</td><td>{e(show(m['pass1'])) or 'Left empty'}</td><td>{e(show(m['final'])) if m['final'] is not None else 'Not rechecked'}</td>"
                   f"<td>{e(show(m['truth']))}</td><td>{'Found by the human check' if m['final'] is None else 'Fixed by the checks' if m['fixed'] else 'Still wrong'}</td></tr>" for m in s["misses"])
    who = f" by {e(s['graded_by'])}" if s["graded_by"] else ""
    if s.get("drafted"):
        how = (f"The answers for {one['apps']} apps were drafted by Claude from the vendors' docs, separately from the research agent and "
               f"without seeing its answers, then checked{who} against the same pages. {s['drafts_changed']} drafted answers were changed. "
               f"That makes {sum(v['n'] for v in one['by_field'].values())} answers in all.")
    else:
        how = f"{one['apps']} apps were graded by hand{who} from the vendors' docs, without seeing the agent's answers."
    if not whole:
        n1, r1 = (sum(v[k] for v in one["by_field"].values()) for k in ("n", "right"))
        body = "".join(f"<tr><td>{LABEL[f]}</td><td>{part(v['right'], v['n'])}</td></tr>" for f, v in one["by_field"].items() if v["n"])
        out = (f'<div class="big"><div><b>{100 * r1 / n1:.0f}%</b>of first-pass answers right, on {one["apps"]} graded apps</div></div>'
               f"<p>{how} The sample was drawn at random, two apps per category. A partly right answer counts as wrong.</p>"
               f'<div class="scroll"><table><tr><th>Question</th><th>First pass</th></tr>{body}</table></div>'
               "<h3>Did the second pass help?</h3>")
        if t["n"]:
            gain = t["final"] - t["pass1"]
            verdict = ("It has not improved accuracy on this small sample" if gain == 0 else
                       f"It {'gained' if gain > 0 else 'lost'} {abs(gain)} answers on this small sample")
            out += (f"<p><b>{verdict}.</b> The free model quota ran out before the second pass reached every app. On the {s['apps_graded']} graded "
                    f"apps that had both passes, the first got {part(t['pass1'], t['n'])} right and the second {part(t['final'], t['n'])}. "
                    f"It broke {s['regressions']} answers that were right at first.</p>")
        else:
            out += "<p>No graded app has been through the second pass yet.</p>"
    else:
        out = (f'<div class="big"><div><b>{100 * t["pass1"] / t["n"]:.0f}%</b>first pass</div>'
               f'<div><b>{100 * t["final"] / t["n"]:.0f}%</b>after the checks</div></div>'
               f"<p>{how} The sample was drawn at random, two apps per category. A partly right answer counts as wrong. The checks broke "
               f"{s['regressions']} answers that were right at first.</p>"
               f'<div class="scroll"><table><tr><th>Question</th><th>First pass</th><th>After the checks</th></tr>{rows}</table></div>')
    if one["access_wrong"]:
        out += (f"<p><b>The errors lean one way.</b> The first pass got access wrong for {one['access_wrong']} graded apps, and "
                f"{one['access_too_open']} of those made the app look easier to get into than it is. Read the self-serve and ready counts on this "
                "page as optimistic.</p>")
    if miss:
        out += (f'<details><summary><b>Every miss in the sample ({len(s["misses"])})</b></summary><div class="scroll"><table><tr><th>App</th><th>Question</th><th>First pass</th><th>Final</th>'
                f"<th>Checked answer</th><th>Result</th></tr>{miss}</table></div></details>")
    return out


def matrix(rows: list[dict]) -> str:
    out = []
    for r in rows:
        icon, label = VERDICT[r["verdict"]]
        links = []
        for q in r["quotes"]:
            if q["url"].startswith(("http://", "https://")):
                mark = {"found": "✓", "not_found": "✗", "unreachable": "?"}[q["status"]]
                links.append(f'<li>{mark} {e(q["field"])}: <a href="{e(q["url"])}" rel="noopener noreferrer" target="_blank">'
                             f'{e(q["url"][:90])}</a><br><q>{e(q["quote"])}</q></li>')
        notes = (("Auth", "auth_note"), ("Access", "access_note"), ("API", "api_note"), ("MCP", "mcp_note"),
                 ("Verdict", "verdict_note"), ("Unclear", "human_reason"))
        detail = "".join(f"<p><b>{t}:</b> {e(r[k])}</p>" for t, k in notes if r[k])
        flags = [BLOCKER[r["main_blocker"]]] if r["main_blocker"] != "none" else []
        flags += ["Corrected by a human"] if r["human_fixed"] else ["Checked by a human"] if r["human_checked"] else []
        flags += [] if r["rechecked"] else ["First pass only"]
        flags += ["Needs a human look"] if r["needs_human"] or r["open_problems"] else []
        out.append(f'<tr data-c="{e(r["category"])}" data-a="{e(r["access"])}" data-v="{e(r["verdict"])}"><td>{r["id"]}</td>'
                   f'<td><b>{e(r["name"])}</b><br><small>{e(r["category"])}</small><details><summary>{e(r["one_liner"])}</summary>'
                   f'{detail}<ul>{"".join(links)}</ul></details></td><td>{e(show(r["auth_methods"]))}</td><td>{e(ACCESS[r["access"]])}</td>'
                   f'<td>{e(show(r["api_types"]))}<br><small>{e(r["api_breadth"])}</small></td><td>{e(show(r["mcp"]))}</td>'
                   f'<td>{icon} {label}{"".join(f"<br><small>{e(x)}</small>" for x in flags)}</td></tr>')
    return "".join(out)


def select(name: str, label: str, opts) -> str:
    items = "".join(f'<option value="{e(k)}">{e(v)}</option>' for k, v in opts)
    return f'<select id="{name}" aria-label="{label}"><option value="">{label}</option>{items}</select>'


def warning(rows: list[dict], s: dict | None) -> str:
    second = sum(r["rechecked"] for r in rows)
    if second == len(rows):
        return ""
    text = (f"<b>What is finished:</b> all {len(rows)} apps have a first pass. {second} also had the second, model-based check before the free "
            "quota ran out. The rest are marked “First pass only”.")
    if s and s["first"]["access_wrong"]:
        text += (f" On the {s['first']['apps']} graded apps, {s['first']['access_too_open']} of {s['first']['access_wrong']} access errors made an app "
                 "look more open than it is, so treat the counts below as optimistic.")
    return f'<p class="warn">{text}</p>'


def build(root: Path) -> Path:
    d = load(root)
    rows, site = d["rows"], d["site"]
    p = patterns(rows)
    n = p["n"]
    head, sub = p["lines"][0] if n else ("No results yet", "Run the pipeline, then build this page again.")
    caught = sum((r["caught"] for r in rows), Counter())
    quotes = Counter(q["status"] for r in rows for q in r["quotes"])
    links = " ".join(f'<a href="{e(site[k])}">{t}</a>' for k, t in (("live_url", "Live page"), ("repo_url", "Source code")) if site.get(k))
    notes = "".join(f"<li><b>{e(x['what'])}</b> {e(x['why'])}</li>" for x in d["notes"])
    public = [{k: v for k, v in r.items() if k != "caught"} for r in rows]

    def names(xs):
        return ", ".join(e(r["name"]) for r in xs) or "None"

    second = sum(r["rechecked"] for r in rows)
    values = {
        "SECOND": f"{second} of {n}",
        "AUTHOR": f"By {e(site['author'])}. " if site.get("author") else "",
        "LINKS": links,
        "PARTIAL": warning(rows, d["score"]) if n == d["total"] else f'<p class="warn">Draft: {n} of {d["total"]} apps researched so far.</p>',
        "HEAD": e(head), "SUB": e(sub),
        "LINES": "".join(f"<li><b>{e(a)}.</b> {e(b)}</li>" for a, b in p["lines"][1:]),
        "STACK": stacked(p),
        "AUTHBARS": bars(p["auth"], AUTH, n or 1), "BLOCKBARS": bars(p["block"], BLOCKER, n or 1),
        "EASY": names(p["easy"][:15]), "EASYN": len(p["easy"]),
        "REACH": names(p["reach"]), "REACHN": len(p["reach"]),
        "ACCURACY": accuracy(d["score"]),
        "CAUGHT": "".join(f"<li>{e(k[0].upper() + k[1:])}: {v}</li>" for k, v in caught.most_common()) or "<li>None yet</li>",
        "QUOTES": f"{quotes['found']} of {sum(quotes.values())}",
        "OPEN": sum(bool(r["open_problems"] or r["needs_human"]) for r in rows),
        "CHANGED": sum(bool(r["changed"]) for r in rows),
        "CALLS": len(d["calls"]), "MODELS": e(", ".join(sorted({c["model"] for c in d["calls"]})) or "no model yet"),
        "NOTES": f"<h3>Where a human stepped in</h3><ul>{notes}</ul>" if notes else "",
        "FILTERS": select("fc", "All categories", [(c, c) for c in dict.fromkeys(r["category"] for r in rows)])
        + select("fa", "All access types", ACCESS.items()) + select("fv", "All verdicts", [(k, v[1]) for k, v in VERDICT.items()]),
        "ROWS": matrix(rows), "N": n,
        "DATA": json.dumps({"apps": public, "score": d["score"]}, ensure_ascii=False).replace("<", "\\u003c"),
    }
    first, *parts = (Path(__file__).parent / "template.html").read_text(encoding="utf-8").split("{{")
    out = [first]
    for part in parts:  # a single pass, so text inside the data is never treated as a placeholder
        name, rest = part.split("}}", 1)
        out += [str(values[name]), rest]
    path = root / "dist" / "index.html"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(out), encoding="utf-8")
    return path
