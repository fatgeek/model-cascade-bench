"""Evaluate the frozen Jev-first routes on flagged v0.1 test questions."""
import argparse
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

from bench import QUESTIONS, ROOT, key
from jev_backup_targeted import BASELINE, read_events
from jev_only import DATASET, EXPECTED_SHA, timestamp
from pilot import CAP, TIMEOUT, NoRedirect, attempt, build_opener, request_body

RUN = ROOT / "results/jev-backup-heldout-v01"
CALIBRATION = ROOT / "results/jev-backup-targeted-v01/events.jsonl"
BACKUPS = ("or-gptoss", "or-gemini")
THRESHOLD = .90


def plan():
    assert hashlib.sha256(DATASET.read_bytes()).hexdigest() == EXPECTED_SHA
    baseline = read_events(BASELINE)
    assert baseline[0]["dataset_sha256"] == EXPECTED_SHA
    assert baseline[-1]["event"] == "finish" and baseline[-1]["attempts"] == len(QUESTIONS)
    results = [r for r in baseline if r["event"] == "result"]
    assert [r["id"] for r in results] == [q["id"] for q in QUESTIONS]
    jev = {r["id"]: r for r in results}
    assert len(jev) == len(results) and all(jev[q["id"]]["split"] == q["split"] for q in QUESTIONS)
    sample = [q for q in QUESTIONS if q["split"] == "test" and
              (jev[q["id"]]["confidence"] is None or jev[q["id"]]["confidence"] < THRESHOLD)]
    calibration = read_events(CALIBRATION)
    frozen = calibration[0]
    assert frozen["threshold"] == THRESHOLD and frozen["dataset_sha256"] == EXPECTED_SHA
    assert frozen["baseline_sha256"] == hashlib.sha256(BASELINE.read_bytes()).hexdigest()
    assert frozen["pilot_code_sha256"] == hashlib.sha256((ROOT / "pilot.py").read_bytes()).hexdigest()
    assert frozen["max_tokens"] == CAP and frozen["timeout_s"] == TIMEOUT
    assert calibration[-1]["event"] == "finish" and not calibration[-1]["stop_reason"]
    models = {m["id"]: m for m in frozen["models"]}
    return sample, [models[name] for name in BACKUPS], jev


def run():
    sample, models, jev = plan()
    secret = key("openrouter")
    redaction = json.dumps(secret)[1:-1]
    RUN.mkdir(exist_ok=False)
    journal_lock = Lock()
    blocked = Event()
    with (RUN / "events.jsonl").open("x") as journal:
        def record(event, **fields):
            with journal_lock:
                line = json.dumps({"event": event, "time_utc": timestamp(), **fields})
                journal.write(line.replace(redaction, "[REDACTED]") + "\n")
                journal.flush()
                os.fsync(journal.fileno())

        def lane(model):
            config = model["id"]
            opener = build_opener(NoRedirect())
            count = 0
            for question in sample:
                if blocked.is_set():
                    break
                qid = question["id"]
                record("attempt", config=config, id=qid, request=request_body(model, question))
                result = attempt(opener, model, question, secret)
                count += 1
                record("result", config=config, id=qid, category=question["category"],
                       family=question["family"], split=question["split"],
                       jev_correct=jev[qid]["correct"], jev_confidence=jev[qid]["confidence"], **result)
                if count == 1 or count % 25 == 0 or count == len(sample):
                    print(f"{config}: {count}/{len(sample)} attempted", flush=True)
                status = result["status"]
                if status in (401, 402):
                    blocked.set()
                if status in (400, 401, 402, 403, 404, 422):
                    record("stop_config", config=config, reason=result["error"])
                    break
            return count

        record("start", dataset_sha256=EXPECTED_SHA, models=models, threshold=THRESHOLD,
               split="test", ids=[q["id"] for q in sample], max_tokens=CAP, timeout_s=TIMEOUT,
               mode="one serial lane per configuration, lanes concurrent, no retries",
               runner_sha256=hashlib.sha256((ROOT / "jev_backup_heldout.py").read_bytes()).hexdigest(),
               baseline_sha256=hashlib.sha256(BASELINE.read_bytes()).hexdigest(),
               calibration_sha256=hashlib.sha256(CALIBRATION.read_bytes()).hexdigest())
        with ThreadPoolExecutor(max_workers=len(models)) as executor:
            counts = dict(zip(BACKUPS, executor.map(lane, models)))
        record("finish", calls=counts, dataset_sha256=hashlib.sha256(DATASET.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-paid", action="store_true", required=True)
    parser.parse_args()
    run()
