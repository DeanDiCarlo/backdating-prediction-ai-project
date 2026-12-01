"""Run the offline fixture demo or a local NVIDIA Arm replay."""
import argparse
from datetime import datetime
from hashlib import sha256
from importlib.resources import files
import json
from pathlib import Path
from random import Random
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory

from finsight.replay import render
from scripts.study import generate, retrieval


def commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def fixture_entries(raw):
    fixture = json.loads(raw)
    cutoff = fixture["cutoff"]
    timestamp = datetime.fromisoformat(cutoff)
    rng = Random(fixture["seed"])
    entries = []
    for case in fixture["cases"]:
        candidates = retrieval.candidate_passages(fixture["passages"], case["ticker"], timestamp)
        scores = {p["id"]: (p["id"].endswith("-1"), rng.random()) for p in candidates}
        top = sorted(candidates, key=lambda p: (scores[p["id"]], p["id"]), reverse=True)[:5]
        passages = generate.labels(top)
        answer, error = generate.validate(json.dumps(case["answer"]), passages, timestamp, ticker=case["ticker"])
        if error:
            raise ValueError(f"Invalid saved fixture answer: {error}")
        entries.append({**case, "cutoff": cutoff, "method": "Seeded fixture",
                        "scores": scores, "passages": passages, "answer": answer})
    return entries


def replay_entries(root):
    corpus = json.loads((root / "corpus.json").read_text(encoding="utf-8"))
    spec = json.loads((root / "frozen-benchmark.json").read_text(encoding="utf-8"))
    retrieved = json.loads((root / "retrieval.json").read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in spec["cases"]}
    chunks = {chunk["id"]: chunk for chunk in corpus["chunks"]}
    entries = []
    for row in retrieved["records"]:
        case = cases[row["case"]]
        path = root / "responses" / f"{row['case']}-{row['method']}.json"
        response = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        entries.append({**case, "ticker": case.get("ticker", "NVDA"), "method": row["method"],
                        "passages": generate.labels([chunks[cid] for cid in row["top5"]]),
                        "answer": response.get("parsed"), "error": response.get("error")})
    return entries


def live(args, root):
    timestamp = datetime.fromisoformat(args.cutoff)
    if timestamp.utcoffset() is None:
        raise ValueError("--cutoff requires an ISO timestamp with a UTC offset")
    for path in [args.binary, args.model, *(args.raw / f"{f}.pdf" for f in retrieval.FILINGS)]:
        if not path.is_file():
            raise ValueError(f"Required local input is missing: {path}")
    if retrieval.hash_file(args.model) != generate.MODEL_SHA256:
        raise ValueError(f"Unexpected SHA-256 for {args.model}")
    retrieval.model_snapshots()
    (root / "raw").mkdir()
    for name in retrieval.FILINGS:
        copyfile(args.raw / f"{name}.pdf", root / "raw" / f"{name}.pdf")
    retrieval.prepare(root)
    retrieval.write_json(root / "frozen-benchmark.json", {
        "corpus_sha256": retrieval.hash_file(root / "corpus.json"),
        "cases": [{"id": "arm", "ticker": "NVDA", "cutoff": timestamp.isoformat(), "gold_groups": [],
                   "question": "What was the status of NVIDIA's proposed acquisition of Arm at this cutoff?"}],
    })
    retrieval.retrieve(root)
    generate.run(root, args.binary.resolve(), args.model.resolve(), windows=args.windows_cuda, smoke_test=False)
    rankings = json.loads((root / "retrieval.json").read_text())
    models = json.loads((root / "generation-config.json").read_text())
    return replay_entries(root), {
        "run_mode": "live", "manifest_sha256": retrieval.hash_file(root / "frozen-benchmark.json"),
        "models": {**rankings["revisions"], "qwen_sha256": models["model_sha256"],
                   "llama.cpp": models["runtime"], "libraries": rankings["versions"]},
    }


def demo(args):
    if args.output.exists():
        raise ValueError(f"Choose a new output directory: {args.output}")
    if args.live and (args.study != "nvda-arm" or not args.cutoff):
        raise ValueError("--live requires --study nvda-arm and --cutoff")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as stage:
        staging = Path(stage) / "demo"
        staging.mkdir()
        if args.fixture:
            raw = files("finsight").joinpath("fixture.json").read_bytes()
            entries = fixture_entries(raw)
            provenance = {"run_mode": "fixture", "manifest_sha256": sha256(raw).hexdigest(),
                          "models": {}, "seed": 42}
            label = "Offline fixture demo with fictional disclosures, seeded scores, and saved answers."
        else:
            entries, provenance = live(args, staging)
            label = "Live local inference on the NVIDIA Arm study."
        retrieval.write_json(staging / "provenance.json", {"commit": commit(), **provenance})
        retrieval.write_json(staging / "replay.json", entries)
        render(staging / "replay.html", "FinSight filing replay", label, entries)
        staging.rename(args.output)
    print(args.output / "replay.html")


def benchmark(args):
    import os

    from finsight import benchmark as report, cases, corpus, prices
    from src.genai.sec_ingestion import SecClient

    root = args.output
    if args.stage == "acquire":
        if (root / "retrieval.json").exists():
            raise ValueError("Use a new directory to acquire inputs for a new ranked run")
        fallback = report.read(args.fallback) if args.fallback else {}
        corpus.acquire(root, SecClient(os.environ.get("SEC_USER_AGENT", "")), fallback=fallback)
    elif args.stage == "prices":
        prices.download(root)
    elif args.stage == "freeze":
        if (root / "retrieval.json").exists():
            raise ValueError("Use a new directory to freeze cases for a new ranked run")
        cases.freeze(root, report.read(root / "corpus.json"))
    elif args.stage == "rank":
        if (root / "responses").exists() or (root / "retrieval.json").exists():
            raise ValueError("Use a separate copy of the frozen inputs to reproduce the rankings")
        spec = report.read(root / "frozen-benchmark.json")
        if any(case["status"] == "ready" for case in spec["cases"]):
            retrieval.retrieve(root)
    elif args.stage == "generate":
        generate.run(root, args.binary.resolve(), args.model.resolve(), windows=args.windows_cuda, smoke_test=False)
    elif args.stage == "publish":
        report.publish(root)
        spec = report.read(root / "frozen-benchmark.json")
        ranks = report.read(root / "retrieval.json") if (root / "retrieval.json").exists() else {}
        generation = report.read(root / "generation-config.json") if (root / "generation-config.json").exists() else {}
        retrieval.write_json(root / "provenance.json", {"run_mode": "research", "commit": commit(),
            "manifest_sha256": retrieval.hash_file(root / "frozen-benchmark.json"),
            "corpus_sha256": spec["corpus_sha256"], "models": ranks.get("revisions", {}),
            "libraries": ranks.get("versions", {}), "generation": generation})

def portfolio(args):
    from finsight import experiment, filing_signal
    from finsight.benchmark import read

    stage, output, source = args.stage, args.output, args.input
    if stage == "signal-prepare":
        filing_signal.prepare(output, source, experiment.inputs())
    elif stage == "signal-generate":
        if read(output / "retrieval.json")["records"]:
            generate.run(output, args.binary.resolve(), args.model.resolve(),
                         windows=args.windows_cuda, smoke_test=False)
    elif stage == "signal-publish":
        if output.exists():
            raise ValueError("Choose a new signal output path")
        retrieval.write_json(output, filing_signal.assemble(source))
    elif stage == "freeze":
        experiment.freeze(output, args.prices, source)
    elif stage == "evaluate":
        experiment.evaluate(output, args.prices, source)

def historical(args):
    import os

    from finsight import corpus, filing_signal, historical as replication
    from finsight.benchmark import read
    from src.genai.sec_ingestion import SecClient

    if args.stage == "screen":
        replication.write_screen(args.output, args.membership, args.daily)
    elif args.stage == "evaluate":
        replication.evaluate(args.output, args.screen, args.input, args.daily)
    else:
        screened = read(args.screen)
        if screened["rule"] != replication.REPLICATION_RULE:
            raise ValueError("Unknown historical screen rule")
        decisions = replication.signal_inputs(screened)
        if args.stage == "signal-prepare":
            filing_signal.prepare(args.output, args.input, decisions)
        elif args.stage == "acquire":
            universe = {cik: cik for _, _, cik in decisions}
            fallback = read(args.fallback) if args.fallback else {}
            corpus.acquire(args.output, SecClient(os.environ.get("SEC_USER_AGENT", "")), fallback=fallback,
                           universe=universe, start="2014-01-01", end="2024-12-31",
                           cutoffs=corpus.quarterly_cutoffs(replication.FIRST, replication.LAST))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="command", required=True)
    run = command.add_parser("demo")
    modes = run.add_mutually_exclusive_group(required=True)
    modes.add_argument("--fixture", action="store_true")
    modes.add_argument("--live", action="store_true")
    run.add_argument("--study", choices=["nvda-arm"])
    run.add_argument("--cutoff")
    run.add_argument("--output", required=True, type=Path)
    run.add_argument("--raw", type=Path, default=retrieval.ROOT / "raw")
    run.add_argument("--binary", type=Path, default=retrieval.ROOT / "runtime/build/bin/llama-server")
    run.add_argument("--model", type=Path, default=retrieval.ROOT / "models/qwen2.5-1.5b-instruct-q4_k_m.gguf")
    run.add_argument("--windows-cuda", action="store_true")
    cohort = command.add_parser("benchmark")
    cohort.add_argument("stage", choices=["acquire", "freeze", "rank", "generate", "publish", "prices"])
    cohort.add_argument("--output", required=True, type=Path)
    cohort.add_argument("--fallback", type=Path)
    cohort.add_argument("--binary", type=Path, default=retrieval.ROOT / "runtime/build/bin/llama-server")
    cohort.add_argument("--model", type=Path, default=retrieval.ROOT / "models/qwen2.5-1.5b-instruct-q4_k_m.gguf")
    cohort.add_argument("--windows-cuda", action="store_true")
    pilot = command.add_parser("portfolio")
    pilot.add_argument("stage", choices=["signal-prepare", "signal-generate", "signal-publish", "freeze", "evaluate"])
    pilot.add_argument("--output", required=True, type=Path)
    pilot.add_argument("--input", type=Path)
    pilot.add_argument("--prices", type=Path)
    pilot.add_argument("--binary", type=Path, default=retrieval.ROOT / "runtime/build/bin/llama-server")
    pilot.add_argument("--model", type=Path, default=retrieval.ROOT / "models/qwen2.5-1.5b-instruct-q4_k_m.gguf")
    pilot.add_argument("--windows-cuda", action="store_true")
    history = command.add_parser("historical")
    history.add_argument("stage", choices=["screen", "acquire", "signal-prepare", "evaluate"])
    history.add_argument("--output", required=True, type=Path)
    history.add_argument("--membership", type=Path)
    history.add_argument("--daily", type=Path)
    history.add_argument("--screen", type=Path)
    history.add_argument("--input", type=Path)
    history.add_argument("--fallback", type=Path)
    args = parser.parse_args()
    if args.command == "historical":
        required = {"screen": ("membership", "daily"), "acquire": ("screen",),
                    "signal-prepare": ("screen", "input"), "evaluate": ("screen", "input", "daily")}
        for flag in required[args.stage]:
            if getattr(args, flag) is None:
                history.error(f"--{flag} is required for this stage")
    if args.command == "portfolio":
        if args.stage != "signal-generate" and args.input is None:
            pilot.error("--input is required for this stage")
        if args.stage in {"freeze", "evaluate"} and args.prices is None:
            pilot.error("--prices is required for this stage")
    try:
        {"demo": demo, "benchmark": benchmark, "portfolio": portfolio, "historical": historical}[args.command](args)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
