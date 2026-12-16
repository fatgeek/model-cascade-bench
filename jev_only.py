"""One fixed, journaled Jev pass on the frozen v0.1 dataset."""
import argparse
import hashlib
import http.client
import json
import os
import pwd
import socket
import time
from datetime import datetime, timezone
from pathlib import Path

from bench import QUESTIONS, ROOT, validate

RUN = ROOT / "results/jev-v01-single-pass"
DATASET = ROOT / "data/questions.jsonl"
EXPECTED_SHA = "97e85f9f55b6f6bca287d9e097bb8f8c6b1407ef9f826886925151d24fc0bdf7"
HOST = "api.typesafe.ai"
ENDPOINT = "/v1/systemone"
MODEL = "jev-latest"
INSTRUCTIONS = "Select exactly one criterion that best answers the question in state."
RATE_PER_MILLION = 0.042
TIMEOUT = 15


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def payload(question):
    return {
        "model": MODEL,
        "state": {"clue": question["question"]},
        "questions": {"a": {"type": "choice", "instructions": INSTRUCTIONS,
                            "criteria": dict.fromkeys(question["choices"])}},
    }


def object_or_empty(value):
    return value if isinstance(value, dict) else {}


def score(question, response):
    data = object_or_empty(response)
    answers = object_or_empty(data.get("answers"))
    answer = object_or_empty(answers.get("a"))
    text = answer.get("choice")
    choices = question["choices"]
    index = choices.index(text) if isinstance(text, str) and text in choices else None
    confidence = answer.get("confidence")
    # The range check also excludes NaN and either infinity.
    valid_confidence = type(confidence) in (float, int) and 0 <= confidence <= 1
    usage = object_or_empty(data.get("usage"))
    tokens = usage.get("input_tokens")
    cost = usage.get("cost", data.get("cost"))
    return {
        "chosen_text": text if isinstance(text, str) else None,
        "chosen_index": index,
        "confidence": confidence if valid_confidence else None,
        "confidence_status": ("valid" if valid_confidence else
                              "missing" if confidence is None else "invalid"),
        "correct": index == question["correct_index"],
        "error": None if index is not None else "invalid_choice" if answer else "response_schema",
        "usage": usage or None,
        "reported_cost_usd": cost if type(cost) in (int, float) and 0 <= cost < float("inf") else None,
        "estimated_cost_usd": tokens * RATE_PER_MILLION / 1_000_000
        if type(tokens) is int and tokens >= 0 else None,
        "returned_model": data.get("model"),
        "resolved_model": data.get("model") if data.get("model") != MODEL else None,
    }


def attempt(connection, question, key):
    body = json.dumps(payload(question), ensure_ascii=False).encode()
    status = None
    raw = None
    response = None
    error = None
    reconnect = connection.sock is None
    started = time.perf_counter()
    try:
        connection.request("POST", ENDPOINT, body, {
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        })
        result = connection.getresponse()
        status = result.status
        raw = result.read().decode(errors="replace")
    except (OSError, http.client.HTTPException) as exc:
        error = type(exc).__name__
        connection.close()
    latency = time.perf_counter() - started
    if raw is not None:
        try:
            response = json.loads(raw, parse_constant=str)
        except ValueError:
            error = "malformed_json"
        if status != 200:
            error = f"http_{status}"
    row = score(question, response if error is None else None)
    if error is not None:
        row["error"] = error
    extra = {"response": response, "response_text": raw if response is None else None,
             "http_status": status, "latency_s": latency, "new_connection": reconnect}
    return {**row, **extra}


def run():
    validate()
    digest = hashlib.sha256(DATASET.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA:
        raise SystemExit("Unexpected dataset checksum")
    key = Path(os.environ["JEV_KEY_FILE"]).read_text().strip()
    if not key:
        raise SystemExit("Empty Jev key file")
    # Exclusive creation prevents both overwrites and concurrent starts.
    RUN.mkdir(exist_ok=False)
    connection = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
    with (RUN / "events.jsonl").open("x", encoding="utf-8") as journal:
        def record(event, **fields):
            line = json.dumps({"event": event, "time_utc": timestamp(), **fields})
            escaped_key = json.dumps(key)[1:-1]
            journal.write(line.replace(escaped_key, "[REDACTED]") + "\n")
            journal.flush()
            os.fsync(journal.fileno())

        record("start", run_id=RUN.name, dataset_sha256=digest, count=len(QUESTIONS),
               code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               host=HOST, endpoint=ENDPOINT, requested_model=MODEL,
               prompt_template=payload({"question": "<question>", "choices": ["<choice texts>"]}),
               timeout_s=TIMEOUT, input_rate_usd_per_million=RATE_PER_MILLION,
               mode="serial HTTPS keep-alive, dataset order, no warmup, retries or fallback",
               user=pwd.getpwuid(os.getuid()).pw_name, hostname=socket.gethostname())
        valid = correct = 0
        stop_reason = None
        try:
            for number, question in enumerate(QUESTIONS, 1):
                meta = {field: question[field] for field in ("id", "category", "family", "split")}
                record("attempt", number=number, **meta)
                row = attempt(connection, question, key)
                record("result", number=number, requested_model=MODEL, **meta, **row)
                valid += row["chosen_index"] is not None
                correct += row["correct"]
                if number == 1 or number % 100 == 0:
                    print(f"{number}/{len(QUESTIONS)} attempted, {valid} valid, {correct} correct",
                          flush=True)
                if ((number == 1 and row["error"]) or
                        row["http_status"] in (400, 401, 402, 403, 404, 405, 422)):
                    stop_reason = row["error"]
                    print(f"Stopped after attempt {number}: {stop_reason}", flush=True)
                    break
            record("finish", attempts=number, valid=valid, correct=correct, stop_reason=stop_reason,
                   dataset_sha256=hashlib.sha256(DATASET.read_bytes()).hexdigest())
        finally:
            connection.close()
    return int(stop_reason is not None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-paid", action="store_true", required=True)
    parser.parse_args()
    raise SystemExit(run())
