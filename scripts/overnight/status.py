"""Summarise the held-out llm2 run from answers only (never prices or returns). Usage: python status.py <repo root>"""
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1]) / "outputs" / "sp500"
readings, dims = root / "llm2-rest-readings.jsonl", ("revenue", "profitability", "liquidity", "outlook")
total = sum(1 for line in (root / "llm2-rest-packet.jsonl").open(encoding="utf-8")
            if (lambda r: r["masked"]["risk"] or r["masked"]["mda"])(json.loads(line)))
rows = [json.loads(line) for line in readings.open(encoding="utf-8")] if readings.exists() else []
status = {"written_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "readable_pairs": total,
          "phase": (root / "overnight" / "phase").read_text().strip() if (root / "overnight" / "phase").exists() else None,
          "seconds_since_last_reading": round(datetime.now().timestamp() - readings.stat().st_mtime) if rows else None}
for variant in ("masked", "named"):
    mine = [r for r in rows if r["variant"] == variant]
    good = [r["answer"] for r in mine if r["answer"]]
    scores = [a[d]["score"] for a in good for d in dims]
    dropped = sum(1 for a in good for note in a["dropped"] if not note.startswith("risk"))
    profile = Counter(tuple(a[d]["score"] for d in dims) for a in good).most_common(1)
    status[variant] = {
        "done": len(mine), "rejected": len(mine) - len(good),
        "rejected_share": round(1 - len(good) / len(mine), 4) if mine else None,
        "scores_dropped_share": round(dropped / (len(good) * 4), 4) if good else None,
        "no_usable_score_share": round(sum(all(a[d]["score"] is None for d in dims) for a in good) / len(good), 4) if good else None,
        "top_profile": [list(profile[0][0]), round(profile[0][1] / len(good), 4)] if good else None,
        "risk_lists_dropped": sum(a["risk"] is None for a in good),
        "score_counts": {str(k): v for k, v in sorted(Counter(scores).items(), key=lambda kv: str(kv[0]))}}
try:
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,temperature.gpu", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=20).stdout.strip().split(", ")
    status["gpu"] = {"utilization": int(gpu[0]), "memory_mib": int(gpu[1]), "temperature_c": int(gpu[2])}
except (OSError, ValueError, IndexError, subprocess.SubprocessError):
    status["gpu"] = None
log = root / "overnight" / "runner.log"
status["runner_log_tail"] = log.read_text().splitlines()[-8:] if log.exists() else []
print(json.dumps(status, indent=1))
