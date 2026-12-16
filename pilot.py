"""Fixed v0.1 calibration pilot. Requires explicit authorization for paid calls."""
import argparse
import hashlib
import http.client
import json
import math
import os
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bench import ENDPOINTS, LETTERS, MODELS, ROOT, key, prompt, selected
from jev_only import DATASET, EXPECTED_SHA, timestamp

RUN = ROOT / "results/calibration-pilot-v01"
CAP = 2048
TIMEOUT = 30
SKIPPED = {
    "lyber-hy4": "catalog reports ready=false",
    "venice-qwen": "Venice authenticated rate-limits endpoint returned 401",
    "venice-deepseek": "Venice authenticated rate-limits endpoint returned 401",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def configurations():
    for original in MODELS:
        if original["id"] in SKIPPED or original["provider"] == "jev":
            continue
        model = {**original, "params": dict(original["params"])}
        if model["id"] == "or-gptoss":
            model.update(input=.09, output=.36)
        if model["id"] == "or-qwen":
            model.update(input=.024, output=.144)
        if model["id"] == "lyber-ling":
            model["params"]["reasoning_effort"] = "high"
        yield model


def request_body(model, question):
    body = {"model": model["model"], "messages": [{"role": "user", "content": prompt(question)}],
            "max_tokens": CAP, **model["params"]}
    if model["provider"] == "openrouter":
        body["provider"] = {"sort": "price", "allow_fallbacks": False, "require_parameters": True}
    if model["id"] != "or-haiku":
        body["temperature"] = 0
    return body


def score(response, question):
    try:
        choice = response["choices"][0]
        content = json.loads(choice["message"]["content"])
        letter = content["answer"]
        if type(letter) is not str or len(letter) != 1 or letter not in LETTERS:
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError):
        return dict(answer=None, confidence=None, correct=False, error="invalid_answer")
    confidence = content.get("confidence")
    if type(confidence) not in (float, int) or not 0 <= confidence <= 1:
        confidence = None
    return dict(answer=letter, confidence=confidence, correct=LETTERS.index(letter) ==
                question["correct_index"], error=None)


def attempt(opener, model, question, secret):
    provider = model["provider"]
    request = Request(ENDPOINTS[provider][0] + "/chat/completions",
                      data=json.dumps(request_body(model, question)).encode(),
                      headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"})
    response = {}
    raw = None
    status = None
    request_id = revision = error = None
    started = time.perf_counter()
    try:
        with opener.open(request, timeout=TIMEOUT) as result:
            status = result.status
            request_id = result.headers.get("x-request-id")
            revision = result.headers.get("x-lyber-revision")
            raw = result.read().decode(errors="replace")
    except HTTPError as exc:
        status = exc.code
        error = f"http_{status}"
        request_id = exc.headers.get("x-request-id")
        try:
            with exc:
                raw = exc.read().decode(errors="replace")
        except (OSError, http.client.HTTPException):
            pass
    except (OSError, http.client.HTTPException) as exc:
        error = type(exc).__name__
    latency = time.perf_counter() - started
    if raw is not None:
        try:
            body = json.loads(raw, parse_constant=str)
            if isinstance(body, dict):
                response = body
        except ValueError:
            error = error or "malformed_response"
    row = score(response if not error else {}, question)
    usage = response.get("usage") or {}
    inp, out = usage.get("prompt_tokens"), usage.get("completion_tokens")
    billed = usage.get("cost")
    reported = billed if type(billed) in (float, int) and 0 <= billed < math.inf else None
    estimate = None
    if all(type(tokens) is int and tokens >= 0 for tokens in (inp, out)):
        estimate = (inp * model["input"] + out * model["output"]) / 1_000_000
    return {**row, "error": error or row["error"], "status": status, "latency_s": latency,
            "model": response.get("model"), "upstream": response.get("provider"),
            "request_id": request_id, "revision": revision, "usage": usage,
            "reported_cost_usd": reported, "estimated_cost_usd": estimate,
            "response": response or None, "response_text": raw if not response else None}


def run():
    digest = hashlib.sha256(DATASET.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA:
        raise SystemExit("Dataset checksum mismatch")
    sample = selected("calibration", 10)
    assert len(sample) == 10 and all(q["split"] == "calibration" for q in sample)
    models = list(configurations())
    secrets = {provider: key(provider) for provider in {m["provider"] for m in models}}
    redactions = [json.dumps(secret)[1:-1] for secret in secrets.values()]
    RUN.mkdir(exist_ok=False)
    opener = build_opener(NoRedirect())
    with (RUN / "events.jsonl").open("x") as journal:
        def record(event, **values):
            line = json.dumps(dict(event=event, time_utc=timestamp(), **values))
            for secret in redactions:
                line = line.replace(secret, "[REDACTED]")
            journal.write(line + "\n")
            journal.flush()
            os.fsync(journal.fileno())

        record("start", models=models, skipped=SKIPPED, dataset_sha256=digest,
               runner_sha256=hashlib.sha256((ROOT / "pilot.py").read_bytes()).hexdigest(),
               question_ids=[q["id"] for q in sample], max_tokens=CAP, timeout_s=TIMEOUT)
        blocked = set()
        count = 0
        for model in models:
            config = model["id"]
            provider = model["provider"]
            if provider in blocked:
                record("skip", config=config, reason="provider authentication or payment failure")
                continue
            for question in sample:
                context = dict(config=config, id=question["id"], category=question["category"],
                               split=question["split"])
                record("attempt", request=request_body(model, question), **context)
                row = attempt(opener, model, question, secrets[provider])
                record("result", **context, **row)
                count += 1
                print(f"{config} {question['id']} {row['error'] or 'ok'}", flush=True)
                status = row["status"]
                if status in (401, 402):
                    blocked.add(provider)
                if status in (400, 401, 402, 403, 404, 422):
                    record("stop_config", config=config, reason=row["error"])
                    break
        record("finish", attempts=count, dataset_sha256=hashlib.sha256(DATASET.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-paid", action="store_true", required=True)
    parser.parse_args()
    run()
