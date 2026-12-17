# Can 100 apps become agent toolkits?

Live page: https://manovishaal.github.io/composio-app-research/

An agent that researches how 100 apps handle API access, checks its own answers, and builds a one-page case study.

## Status

All 100 apps have a first pass. The second, model-based pass stopped part way when the free Gemini quota ran out; rows without it are marked
"First pass only" on the page. `python run.py verify` continues from there, and `python run.py page` rescores and rebuilds.

## Run it

Needs Python 3.11+ and Google Chrome. On Windows, keep the project in a short path: a browser library fails to load from very long ones.

```
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # then add your free Gemini key and your Composio key

python run.py doctor              # checks keys and tools (one model call, one Composio search)
python run.py sheet               # draws the random sample, writes grading_sheet.html (with data/grading_drafts.json if present)
python run.py research --ids 81   # try one app first
python run.py verify --ids 81
python run_all.py                  # all 100, unattended; or run the two steps yourself:
python run.py research            # all 100; finished apps are skipped, so after a quota stop run it again
python run.py verify
python run.py score               # needs data/human_key.json from the grading sheet
python run.py page                # writes dist/index.html
python -m pytest -q               # offline tests
```

## How it works

| Step | File | What happens |
|---|---|---|
| Research | `pipeline/agent.py`, `pipeline/tools.py` | Code searches through Composio, the model picks up to 7 pages, then returns fixed-choice answers with links and exact quotes |
| Quote check | `pipeline/fetch.py` | Code reopens each link, in Chrome if needed, and looks for the quote |
| Rule check | `pipeline/schema.py` | Code flags answers that contradict each other |
| Known mistakes | `pipeline/schema.py` | Code challenges trial-only access called free, and keys that only buy an OAuth token |
| Catalog check | `pipeline/tools.py` | Auth answers are compared with Composio's own toolkit list |
| Critic and revise | `pipeline/agent.py` | A second model pass, given pages from new searches, tries to disprove the answers; failures are researched again, up to twice |
| Human check | `pipeline/score.py` | For 20 random apps, Claude drafted answers from the vendor docs without seeing the agent's. A person checks and corrects them, and both passes are scored against the result |
| Page | `pipeline/page.py` | Every number is counted from the files in `data/` |

`data/pass1/` is never edited after the first pass, so any change in accuracy can be measured.

## Files you write

- `data/human_key.json`: downloaded from the grading sheet.
- `data/human_notes.json`: where you stepped in, as `[{"what": "...", "why": "..."}]`.
- `data/site.json`: `{"author": "...", "live_url": "...", "repo_url": "..."}`.

## Composio setup

Search uses Serper through Composio Instant. Turn on Instant Toolkits in the project settings. It bills the Composio wallet, at a
listed $0.001 per search credit, about 5 searches per app. Results are cached, and `MAX_SEARCHES` in `pipeline/tools.py` caps the total.

## Limits

- Quotes prove that a page says something, not that the answer drawn from it is right. The critic and the human check cover that.
- The first pass and the critic use the same model unless `CRITIC_MODEL` is set, so they can share blind spots.
- Long pages are cut to the passages about auth, access and API surface, so a detail elsewhere can be missed.
- Google may use free-tier Gemini prompts to improve its products. Only public web pages are sent.

## Other free models

Any OpenAI-compatible service works through `LLM_BASE_URL` and `MODEL` in `.env`. For a local Ollama model, use
`http://localhost:11434/v1/`, the model's name, and any text as the key. Each app takes 4 to 6 model calls.
