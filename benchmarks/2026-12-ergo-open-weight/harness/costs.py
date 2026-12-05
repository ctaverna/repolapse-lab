"""Recompute the cost of every run from its token counts with the prices in run_one.PRICES.

    SKYLINE_RUNS=../results python3 costs.py

Reads $SKYLINE_RUNS/*/run.json (default ~/git/skyline-runs) and prints one line per run (Markdown table).
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_one import PRICES, RUNS  # noqa: E402

NAMES = {"global.amazon.ergo-1.0": "Ergo 1.0", "zai.glm-5": "GLM-5", "deepseek.v3.2": "DeepSeek V3.2",
         "mistral.mistral-large-3-675b-instruct": "Mistral Large 3",
         "global.moonshotai.kimi-k3.1": "Kimi K3.1"}

print("| run | model | result | cost $ | min | responses | tool calls | input | output | cache read | cache write |")
print("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
for f in sorted(RUNS.glob("*/run.json")):
    r = json.loads(f.read_text())
    t = r["tokens"]
    pin, pout, pcr, pcw = PRICES[r["model"]]
    cost = (t["input"] * pin + t["output"] * pout + t["cacheRead"] * pcr + t["cacheWrite"] * pcw) / 1e6
    ok = r["check"].get("passed")
    result = "pass" if ok else ("stopped: " + r["stop_reason"] if r["stop_reason"] != "finished" else "fail")
    print(f"| {r['run']} | {NAMES[r['model']]} | {result} | {cost:.2f} | "
          f"{(r['seconds'] + 30) // 60} | {r['responses']} | {r['tool_calls']} | {t['input']:,} | {t['output']:,} | "
          f"{t['cacheRead']:,} | {t['cacheWrite']:,} |")
