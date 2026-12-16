"""Build the four-model aggregate exports from recorded runs without inference."""
import argparse
import csv
import json
import random
from dataclasses import asdict
from pathlib import Path

import release_format as fmt
import release_replay as replay

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "release-candidate"
MODELS = {
    "jev": "Jev",
    "or-gptoss": "GPT-OSS 120B",
    "or-mistral": "Mistral Small",
    "or-haiku": "Claude Haiku",
}


def write_json(path, value):
    with path.open("x") as output:
        json.dump(value, output, indent=2, allow_nan=False)
        output.write("\n")


def export_csv(name, output, include):
    with (SOURCE / name).open(newline="") as source, (output / name).open("x", newline="") as target:
        reader = csv.DictReader(source)
        writer = csv.DictWriter(target, reader.fieldnames)
        rows = [row for row in reader if include(row)]
        writer.writeheader()
        writer.writerows(rows)
    return rows


def draw_chart(output, scores, pairs, finalists, names=MODELS):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1440, 880), "#111925")
    draw = ImageDraw.Draw(image)
    fonts = Path("/usr/share/fonts/truetype/liberation")

    def label(x, y, value, size=23, color="#dce7f3", *, bold=False, anchor="la"):
        style = "Bold" if bold else "Regular"
        font = ImageFont.truetype(str(fonts / f"LiberationSans-{style}.ttf"), size)
        draw.text((x, y), value, font=font, fill=color, anchor=anchor)

    left, top, right, bottom = 133, 199, 1310, 693
    blue, gray, gold = "#83c6ff", "#8799b2", "#ffcb72"

    min_cent = 0 if len(names) > 4 else 1

    def point(usd, accuracy):
        assert min_cent/100 <= usd <= 0.07 and 0.7 <= accuracy <= 1
        return (left + (right-left) * (100*usd-min_cent)/(7-min_cent),
                bottom - (bottom-top) * (accuracy*100-70)/30)

    label(84, 53, "Accuracy and inference cost", 43, bold=True)
    label(86, 121, "800 held-out decisions per configuration or route", 24, "#aabed3")
    for pct in range(70, 101, 5):
        _, y = point(0.01, pct/100)
        draw.line((left, y, right, y), fill="#314156", width=1)
        label(left-17, y, f"{pct}%", 19, anchor="rm")
    for cents in range(min_cent, 8):
        x, _ = point(cents/100, 0.7)
        draw.line((x, top, x, bottom), fill="#314156", width=1)
        label(x, bottom+27, f"${cents/100:.2f}", 19, anchor="mt")
    label(left, top-22, "Correct (%)", 19, anchor="lb")
    label((left+right)//2, bottom+65, "Inference cost across 800 decisions (USD)", 21, anchor="mt")

    for row in pairs:
        x, y = point(row["test"]["usd"], row["test"]["accuracy"])
        draw.ellipse((x-6, y-6, x+6, y+6), fill=gray)
    offsets = {"jev": (15, -16), "or-gptoss": (-12, 21), "or-mistral": (15, 12), "or-haiku": (16, -10)}
    for key, row in scores.items():
        x, y = point(row["usd"], row["accuracy"])
        if len(names) > 4:
            offsets.update({"or-qwen": (19, 3), "or-gemini": (16, 12), "or-haiku": (15, 17),
                            "or-gptoss": (-16, 16), "or-mistral": (16, 0)})
        dx, dy = offsets[key]
        draw.rectangle((x-7, y-7, x+7, y+7), fill=blue)
        label(x+dx, y+dy, names[key], 19, blue, bold=True, anchor="rm" if dx < 0 else "lm")
    for key, row in finalists.items():
        m = row["test"]
        x, y = point(m["usd"], m["accuracy"])
        draw.polygon(((x, y-10), (x+10, y), (x, y+10), (x-10, y)), fill=gold)
        if key == "cheapest":
            label(x+16, y-16, "Jev → Haiku below 0.70", 19, gold, bold=True, anchor="lm")
        else:
            label(x+41, y+26, "Haiku → Jev on invalid reply", 19, gold, bold=True, anchor="lm")

    for x, color, caption in ((133, blue, "Standalone configurations"),
                              (510, gray, "Other ordered pairs"),
                              (835, gold, "Calibration-selected finalists")):
        if color == gray:
            draw.ellipse((x, 810, x+12, 822), fill=color)
        elif color == gold:
            draw.polygon(((x+6, 808), (x+14, 816), (x+6, 824), (x-2, 816)), fill=color)
        else:
            draw.rectangle((x, 810, x+12, 822), fill=color)
        label(x+24, 816, caption, 20, anchor="lm")
    image.save(output)


def build(output):
    if not __debug__:
        raise RuntimeError("Export checks require Python without optimization")
    original = json.loads((SOURCE / "metrics.json").read_text())
    rows = replay.read(replay.acquisition.REVISED)
    questions = {row["id"]: row for row in rows}
    calibration = [row["id"] for row in rows if row["split"] == "calibration"]
    test = [row["id"] for row in rows if row["split"] == "test"]
    all_models, transport, manifest = replay.load_matrix(rows)
    matrix = {key: all_models[key] for key in MODELS}
    leading, floor, cal_scores, selected, finalists = replay.select(matrix, calibration)
    single = {key: replay.score(replay.standalone(journal, test)) for key, journal in matrix.items()}
    pairs = [dict(policy=asdict(policy), calibration=score, test=replay.score(replay.replay(policy, matrix, test)))
             for policy, score in selected]
    assert len(pairs) == 12
    assert leading == original["calibration_baseline"]
    assert pairs == [row for row in original["ordered_pairs"]
                     if {row["policy"]["primary"], row["policy"]["backup"]} <= MODELS.keys()]

    comparison = replay.standalone(matrix[leading], test)
    finalist_data = {}
    for name, (policy, _) in finalists.items():
        decisions = replay.replay(policy, matrix, test)
        expected = original["finalists"][name]
        assert expected["policy"] == asdict(policy)
        assert expected["test"] == replay.score(decisions)
        assert expected["paired_accuracy_delta_ci_pp"] == replay.cluster_ci(decisions, comparison, questions, test)
        finalist_data[name] = expected

    cheapest = finalists["cheapest"][0]
    probability = replay.random_probability(cheapest, matrix, calibration)
    rng = random.Random(replay.SEED)
    random_flags = {qid for qid in test if rng.random() < probability}
    controls = {
        "random": replay.score(replay.replay(cheapest, matrix, test, random_flags=random_flags)),
        "eager": replay.score(replay.replay(cheapest, matrix, test, eager=True)),
    }
    assert controls == original["controls"]
    recovered, parsed = fmt.recover(replay.acquisition.RUN, matrix, rows)
    heldout_format = fmt.format_scores(matrix, recovered, parsed, test,
                                      {name: policy for name, (policy, _) in finalists.items()})

    frozen = {
        "calibration_n": len(calibration), "accuracy_floor": floor, "calibration_baseline": leading,
        "candidates": {name: dict(policy=asdict(policy), calibration=score, qualifies=replay.qualifies(score, floor))
                       for name, (policy, score) in finalists.items()},
        "random_probability": probability,
    }
    assert frozen == json.loads((SOURCE / "frozen-policies.json").read_text())
    audit = original["audit"]
    assert all({entry["policy"]["primary"], entry["policy"]["backup"]} <= MODELS.keys()
               for entry in audit["finalists"].values())
    assert audit["standalone"].keys() <= MODELS.keys()

    policy_file = output / "frozen-policies.json"
    with policy_file.open("xb") as out:
        out.write((SOURCE / "frozen-policies.json").read_bytes())
    if replay.digest(policy_file) != audit["frozen_policy_sha256"]:
        raise ValueError("Frozen policy digest mismatch")
    write_json(output / "metrics.json", {
        "standalone": single, "calibration": cal_scores, "ordered_pairs": pairs, "finalists": finalist_data,
        "controls": controls, "audit": audit,
        "format_sensitivity": {**original["format_sensitivity"], "matrix": heldout_format},
        "transport": {key: transport[key] for key in matrix if key in transport},
        "calibration_baseline": leading,
        "acquisition_protocol_sha256": manifest["protocol_sha256"],
        "release_protocol_sha256": replay.digest(output / "protocol.md"),
        "dataset_sha256": manifest["dataset_sha256"],
    })

    names = set(MODELS.values())
    if len(export_csv("standalone.csv", output, lambda row: row["name"] in names)) != 4:
        raise ValueError("Unexpected export length")
    if len(export_csv("ordered-pairs.csv", output, lambda row: {row["primary"], row["backup"]} <= names)) != 12:
        raise ValueError("Unexpected export length")
    if len(export_csv("fresh-audit.csv", output, lambda row: True)) != 6:
        raise ValueError("Unexpected export length")
    names.update({"Jev → Claude Haiku", "Claude Haiku → Jev"})
    if len(export_csv("format-sensitivity.csv", output, lambda row: row["name"] in names)) != 11:
        raise ValueError("Unexpected export length")
    draw_chart(output / "tradeoffs.png", single, pairs, finalist_data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Directory containing the four-model protocol and no prior exports")
    build(parser.parse_args().output)
