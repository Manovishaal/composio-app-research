"""One structured model call, paced for a free tier. Works with any OpenAI-compatible service."""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

import openai
from pydantic import BaseModel, ValidationError

DATA = Path(__file__).parent.parent / "data"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"
MODEL = "gemini-3.5-flash-lite"
CACHE = Path(__file__).parent.parent / "cache" / "answers"
WAITS = (15, 30, 60, 120, 240)  # seconds; free tiers are often briefly overloaded
pace, log = threading.Lock(), threading.Lock()
last = 0.0


class QuotaReached(RuntimeError):
    """The service keeps refusing, most likely because today's free quota is used up."""


def client() -> openai.OpenAI:
    if not os.getenv("LLM_API_KEY"):
        raise SystemExit("LLM_API_KEY is missing. Add it to the .env file.")
    return openai.OpenAI(api_key=os.environ["LLM_API_KEY"], base_url=os.getenv("LLM_BASE_URL") or GEMINI, max_retries=0, timeout=180)


def wait_turn() -> None:
    global last
    with pace:
        gap = 60 / float(os.getenv("REQUESTS_PER_MINUTE") or 6)
        time.sleep(max(0.0, last + gap - time.monotonic()))
        last = time.monotonic()


def ask(app_id: int, stage: str, system: str, prompt: str, shape: type[BaseModel]) -> dict:
    model = (os.getenv("CRITIC_MODEL") if stage == "critic" else None) or os.getenv("MODEL") or MODEL
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    key = hashlib.sha256(json.dumps([model, messages, shape.model_json_schema()]).encode()).hexdigest()[:32]
    saved = CACHE / f"{key}.json"  # a rerun after a failure reuses every answer already paid for in quota
    if saved.exists():
        return shape.model_validate_json(saved.read_text(encoding="utf-8")).model_dump()
    failures = bad_answers = 0
    while True:
        wait_turn()
        try:
            r = client().chat.completions.create(model=model, messages=messages, response_format={
                "type": "json_schema", "json_schema": {"name": shape.__name__, "strict": True, "schema": shape.model_json_schema()}})
        except (openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError) as e:
            if failures == len(WAITS):
                if isinstance(e, openai.RateLimitError):
                    raise QuotaReached(str(e)[:300]) from e
                raise
            time.sleep(WAITS[failures])
            failures += 1
            continue
        row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "app": app_id, "stage": stage, "model": model,
               "input": r.usage.prompt_tokens if r.usage else 0, "output": r.usage.completion_tokens if r.usage else 0}
        with log, open(DATA / "usage.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        text = r.choices[0].message.content or ""
        try:
            answer = shape.model_validate_json(text).model_dump()
        except ValidationError as e:
            bad_answers += 1
            if bad_answers == 2:
                raise
            messages += [{"role": "assistant", "content": text or "(empty)"},
                         {"role": "user", "content": f"That did not match the schema. Return corrected JSON only.\n{str(e)[:1500]}"}]
            continue
        CACHE.mkdir(parents=True, exist_ok=True)
        saved.write_text(text, encoding="utf-8")
        return answer
