"""The human check: a grading sheet, and scoring of both passes against what the human found."""
import html
import json
import typing
from pathlib import Path

from .schema import DEFINITIONS, GRADED, Finding

BLANK = {"one_liner": "", "auth_note": "", "access_note": "", "api_breadth": "none", "api_note": "", "mcp_note": "", "main_blocker": "none",
         "verdict_note": "", "evidence": [], "needs_human": False, "human_reason": ""}
LABEL = {"auth_methods": "Auth methods", "access": "Access", "api_types": "API types", "mcp": "MCP server", "verdict": "Verdict"}


INTRO = """<p><b>How to use this:</b> Claude looked up each app in the vendor's docs, separately from the research agent and without seeing
its answers. Open the pages, decide whether you agree, then fill in the draft and change anything that is wrong. The results page will
say that the answers were drafted by Claude and checked by you, and how many you changed.</p>"""


def options(field: str) -> tuple[list[str], bool]:
    t = Finding.model_fields[field].annotation
    many = typing.get_origin(t) is list
    return list(typing.get_args(typing.get_args(t)[0] if many else t)), many


def write_sheet(apps: list[dict], path: Path, drafts: dict | None = None) -> Path:
    """The sheet never shows the agent's answers, so they cannot influence the grader.

    drafts are answers Claude looked up separately in the vendors' docs. Nothing is filled in until the person accepts it, and the
    downloaded file records that drafts were shown, so the page can say so."""
    drafts = drafts or {}
    for i, d in drafts.items():
        Finding.model_validate_json(json.dumps({**BLANK, **{f: d[f] for f in GRADED}}))
    cards = []
    for a in apps:
        rows = []
        for f in GRADED:
            opts, many = options(f)
            kind = "checkbox" if many else "radio"
            boxes = "".join(f'<label><input type="{kind}" name="{a["id"]}|{f}" value="{o}"> {o}</label>' for o in opts)
            rows.append(f"<div class=q><b>{LABEL[f]}</b><span>{boxes}</span></div>")
        d, help_ = drafts.get(str(a["id"])), ""
        if d:
            links = "".join(f'<li><a href="{html.escape(u)}" target=_blank rel=noopener>{html.escape(u)}</a></li>' for u in d["urls"])
            draft = "".join(f"<li>{LABEL[f]}: <b>{html.escape(', '.join(d[f]) if isinstance(d[f], list) else d[f])}</b></li>" for f in GRADED)
            check = f"<p class=check><b>Check this:</b> {html.escape(d['check'])}</p>" if d["check"] else ""
            help_ = (f"<div class=draft><p>{html.escape(d['why'])}</p>{check}<b>Open these pages</b><ul>{links}</ul><b>Claude's draft</b><ul>{draft}</ul>"
                     "<button type=button class=use>I checked the pages: fill in this draft</button></div>")
        cards.append(f'<section data-id="{a["id"]}"><h2>{a["id"]}. {html.escape(a["name"])}</h2><p>Hint: {html.escape(a["hint"])}</p>'
                     + help_ + "".join(rows) + '<input class=w data-k=source placeholder="Docs URLs you used">'
                     '<input class=w data-k=note placeholder="Note (optional)"></section>')
    path.write_text(f"""<!doctype html><meta charset=utf-8><title>Grading sheet</title>
<style>body{{font:15px/1.5 system-ui;max-width:860px;margin:2rem auto;padding:0 1rem}}section{{border-top:1px solid #ccc;padding:1rem 0}}
.q{{display:flex;gap:1rem;margin:.4rem 0}}.q b{{width:110px;flex:none}}label{{margin-right:.9rem;display:inline-block}}
.w{{width:100%;margin:.3rem 0;padding:.4rem;box-sizing:border-box}}pre{{white-space:pre-wrap;background:#f4f4f4;padding:1rem}}
.draft{{background:#f3f6fb;padding:.6rem 1rem;margin:.6rem 0}}.check{{background:#fff3cd;padding:.4rem .6rem}}a{{overflow-wrap:anywhere}}
header{{position:sticky;top:0;background:#fff;padding:.6rem 0}}</style>
<h1>Grading sheet</h1>
{INTRO if drafts else ""}<p>Answer from the vendor's own docs, before looking at the agent's answers. Leave a question empty if you cannot settle it; it
will not be scored. Progress is kept in this browser. When done, download the file and save it as data/human_key.json.</p>
<details><summary>Definitions</summary><pre>{html.escape(DEFINITIONS)}</pre></details>
<header><input id=who placeholder="Your name"> <button id=dl>Download human_key.json</button> <span id=n></span></header>
{"".join(cards)}
<script>
const D={json.dumps({i: {f: d[f] for f in GRADED} for i, d in drafts.items()})};
const S='grading-v1', all=()=>[...document.querySelectorAll('input')];
const id=(e,i)=>e.id||(e.name?e.name+'='+e.value:'t'+i);
let saved={{}};try{{saved=JSON.parse(localStorage.getItem(S)||'{{}}')}}catch{{}}  // storage is blocked in some previews
all().forEach((e,i)=>{{const v=saved[id(e,i)];if(v!==undefined){{if(e.name)e.checked=v;else e.value=v}}}});
function read(){{const o={{graded_by:who.value,drafted:Object.keys(D).length>0,apps:{{}}}};document.querySelectorAll('section').forEach(s=>{{const r={{}};
 s.querySelectorAll('input:checked').forEach(e=>{{const f=e.name.split('|')[1];if(e.type=='checkbox')(r[f]??=[]).push(e.value);else r[f]=e.value}});
 s.querySelectorAll('.w').forEach(e=>{{if(e.value)r[e.dataset.k]=e.value}});if(Object.keys(r).length)o.apps[s.dataset.id]=r}});return o}}
function save(){{const o={{}};all().forEach((e,i)=>o[id(e,i)]=e.name?e.checked:e.value);try{{localStorage.setItem(S,JSON.stringify(o));}}catch{{}}
 n.textContent=Object.keys(read().apps).length+' of {len(apps)} started'}}
document.querySelectorAll('.use').forEach(b=>b.onclick=()=>{{const s=b.closest('section'),d=D[s.dataset.id];
 s.querySelectorAll('input[name]').forEach(e=>{{e.checked=[].concat(d[e.name.split('|')[1]]).includes(e.value)}});save()}});
document.addEventListener('input',save);save();
dl.onclick=()=>{{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(read(),null,1)]));a.download='human_key.json';a.click()}};
</script>""", encoding="utf-8")
    return path


def same(a, b) -> bool:
    return set(a) == set(b) if isinstance(a, list) else a == b


def score(data: Path) -> dict:
    """Exact match per field. A partly right list counts as wrong."""
    key = json.loads((data / "human_key.json").read_text(encoding="utf-8"))
    sample = json.loads((data / "sample.json").read_text(encoding="utf-8"))
    tally = {f: {"n": 0, "pass1": 0, "final": 0} for f in GRADED}
    misses, regressions, apps = [], 0, 0
    # The first pass is also scored on every graded app, including those the second pass has not reached.
    first = {"apps": 0, "by_field": {f: {"n": 0, "right": 0} for f in GRADED}, "access_wrong": 0, "access_too_open": 0}
    openness = options("access")[0]  # listed from most open to most closed
    for i in sample:
        truth = key["apps"].get(str(i))
        files = [data / stage / f"{i:03}.json" for stage in ("pass1", "final")]
        if not truth or not files[0].exists():
            continue
        one = json.loads(files[0].read_text(encoding="utf-8"))
        first["apps"] += 1
        for f in GRADED:
            if not truth.get(f):
                continue
            ok = same(one["finding"][f], truth[f])
            first["by_field"][f]["n"] += 1
            first["by_field"][f]["right"] += ok
            if f == "access" and not ok:
                first["access_wrong"] += 1
                first["access_too_open"] += openness.index(one["finding"][f]) < openness.index(truth[f])
            if not ok and not files[1].exists():
                misses.append({"app": one["app"]["name"], "field": f, "truth": truth[f], "pass1": one["finding"][f], "final": None,
                               "fixed": False})
        if not files[1].exists():
            continue
        two = json.loads(files[1].read_text(encoding="utf-8"))
        apps += 1
        for f in GRADED:
            if not truth.get(f):
                continue
            a, b = same(one["finding"][f], truth[f]), same(two["finding"][f], truth[f])
            tally[f]["n"] += 1
            tally[f]["pass1"] += a
            tally[f]["final"] += b
            regressions += a and not b
            if not (a and b):
                misses.append({"app": one["app"]["name"], "field": f, "truth": truth[f], "pass1": one["finding"][f],
                               "final": two["finding"][f], "fixed": b})
    total = {k: sum(t[k] for t in tally.values()) for k in ("n", "pass1", "final")}
    changed = None
    if key.get("drafted"):
        drafts = json.loads((data / "grading_drafts.json").read_text(encoding="utf-8"))
        changed = sum(not same(drafts[str(i)][f], key["apps"][str(i)][f]) for i in sample if str(i) in drafts
                      for f in GRADED if key["apps"].get(str(i), {}).get(f))
    return {"graded_by": key.get("graded_by", ""), "drafted": bool(key.get("drafted")), "drafts_changed": changed, "apps_graded": apps, "sample_size": len(sample), "total": total,
            "by_field": tally, "first": first, "regressions": regressions, "misses": misses}
