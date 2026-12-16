"""Compare four pilot backups on Jev's low-confidence v0.1 calibration answers."""
import argparse
import hashlib
import json
import os

from bench import QUESTIONS, ROOT, key
from jev_only import DATASET, EXPECTED_SHA, timestamp
from pilot import CAP, TIMEOUT, NoRedirect, attempt, build_opener, configurations, request_body

RUN = ROOT / "results/jev-backup-targeted-v01"
BASELINE = ROOT / "results/jev-v01-single-pass/events.jsonl"
PILOT = ROOT / "results/calibration-pilot-v01/events.jsonl"
THRESHOLD = .90
BACKUPS = ("or-gptoss", "or-mistral", "or-gemini", "or-qwen")


def read_events(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def plan():
    assert hashlib.sha256(DATASET.read_bytes()).hexdigest() == EXPECTED_SHA
    baseline = read_events(BASELINE)
    assert baseline[-1]["event"] == "finish" and baseline[-1]["attempts"] == len(QUESTIONS)
    prior = [row for row in baseline if row["event"] == "result"]
    jev = {row["id"]: row for row in prior}
    assert len(jev) == len(prior) == len(QUESTIONS)
    assert baseline[0]["dataset_sha256"] == EXPECTED_SHA
    sample = [q for q in QUESTIONS if q["split"] == "calibration" and
              (jev[q["id"]]["confidence"] is None or jev[q["id"]]["confidence"] < THRESHOLD)]
    assert {q["id"] for q in sample} >= {row["id"] for row in prior
                                         if row["split"] == "calibration" and not row["correct"]}
    models = {m["id"]: m for m in configurations()}
    models = [models[name] for name in BACKUPS]
    events = read_events(PILOT)
    assert events[-1]["event"] == "finish" and events[0]["dataset_sha256"] == EXPECTED_SHA
    pairs = {(row["config"], row["id"]): row["request"] for row in events if row["event"] == "attempt"}
    reuse = {(row["config"], row["id"]): row for row in events if row["event"] == "result"}
    reuse = {(m["id"], q["id"]): reuse[m["id"], q["id"]] for m in models for q in sample
             if (m["id"], q["id"]) in reuse and pairs[m["id"], q["id"]] == request_body(m, q)}
    return sample, models, jev, reuse


def run():
    sample, models, jev, reuse = plan()
    secret = key("openrouter")
    redaction = json.dumps(secret)[1:-1]
    RUN.mkdir(exist_ok=False)
    opener = build_opener(NoRedirect())
    with (RUN / "events.jsonl").open("x") as journal:
        def record(event, **fields):
            line = json.dumps({"event": event, "time_utc": timestamp(), **fields})
            journal.write(line.replace(redaction, "[REDACTED]") + "\n")
            journal.flush()
            os.fsync(journal.fileno())

        record("start", dataset_sha256=EXPECTED_SHA, models=models,
               runner_sha256=hashlib.sha256((ROOT / "jev_backup_targeted.py").read_bytes()).hexdigest(),
               pilot_code_sha256=hashlib.sha256((ROOT / "pilot.py").read_bytes()).hexdigest(),
               baseline_sha256=hashlib.sha256(BASELINE.read_bytes()).hexdigest(),
               pilot_journal_sha256=hashlib.sha256(PILOT.read_bytes()).hexdigest(),
               threshold=THRESHOLD, split="calibration", ids=[q["id"] for q in sample],
               expected_reuse=len(reuse), max_tokens=CAP, timeout_s=TIMEOUT)
        calls = reused = 0
        stop_reason = None
        for model in models:
            config = model["id"]
            for q in sample:
                qid = q["id"]
                result = reuse.get((config, qid))
                if result is None:
                    record("attempt", config=config, id=qid, request=request_body(model, q))
                    result = attempt(opener, model, q, secret)
                    calls += 1
                    source = "targeted"
                else:
                    result = {k: v for k, v in result.items() if k not in
                              ("event", "time_utc", "config", "id", "split", "category")}
                    reused += 1
                    source = "pilot"
                record("result", config=config, id=qid, category=q["category"], family=q["family"],
                       split=q["split"], jev_correct=jev[qid]["correct"],
                       jev_confidence=jev[qid]["confidence"], source=source, **result)
                if source == "targeted" and result["status"] in (400, 401, 402, 403, 404, 422):
                    record("stop_config", config=config, reason=result["error"])
                    if result["status"] in (401, 402):
                        stop_reason = result["error"]
                    break
            print(f"{config}: {calls} new calls, {reused} reused so far", flush=True)
            if stop_reason:
                break
        record("finish", calls=calls, reused=reused, stop_reason=stop_reason,
               dataset_sha256=hashlib.sha256(DATASET.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-paid", action="store_true", required=True)
    parser.parse_args()
    run()
