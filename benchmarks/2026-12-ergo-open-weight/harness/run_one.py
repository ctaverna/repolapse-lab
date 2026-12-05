"""Run one model once on the skyline prompt with pi, under a time and a cost cap.

    python3 run_one.py MODEL_ID RUN_NAME [--budget 5] [--minutes 45]

Creates $SKYLINE_RUNS/<RUN_NAME>/ (default ~/git/skyline-runs) with a copy-on-write clone of the reference Go repo at ./go,
runs pi non-interactively with the prompt, stops it if it goes over budget or time, then runs
check_plain.py and writes run.json with the metrics. pi's own log is kept as pi.jsonl.
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPT = (HERE.parent / "prompt.md").read_text()
RUNS = Path(os.environ.get("SKYLINE_RUNS", Path.home() / "git/skyline-runs"))
GO_REF = RUNS / "go-ref"
PI = os.environ.get("PI_BIN", "pi")

# Bedrock list prices, $ per million tokens (Price List API, us-east-1, 2026-12-03).
# input, output, cache read, cache write. Kimi K3.1 is not in the API list: input, output and
# cache read from the November 2026 bill (cost / quantity); cache write assumed 1.25 x input.
PRICES = {
    "global.amazon.ergo-1.0": (1.00, 3.00, 0.03, 1.25),
    "zai.glm-5": (1.00, 3.20, 0.0, 0.0),
    "deepseek.v3.2": (0.62, 1.85, 0.0, 0.0),
    "mistral.mistral-large-3-675b-instruct": (0.50, 1.50, 0.0, 0.0),
    "global.moonshotai.kimi-k3.1": (4.00, 20.00, 0.20, 5.00),
}


def usage_of(log: Path) -> dict:
    tot = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "pi_cost": 0.0,
           "responses": 0, "tool_calls": 0, "tool_errors": 0, "errors": []}
    if not log.exists():
        return tot
    for line in log.read_text(errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = ev.get("message") or {}
        if ev.get("type") == "message_end" and msg.get("role") == "assistant":
            u = msg.get("usage") or {}
            for k in ("input", "output", "cacheRead", "cacheWrite"):
                tot[k] += u.get(k) or 0
            tot["pi_cost"] += (u.get("cost") or {}).get("total") or 0
            tot["responses"] += 1
            tot["tool_calls"] += sum(1 for c in msg.get("content") or []
                                     if isinstance(c, dict) and c.get("type") == "toolCall")
            if msg.get("errorMessage"):
                tot["errors"].append(msg["errorMessage"][:200])
        if ev.get("type") == "message_end" and msg.get("role") == "toolResult" and msg.get("isError"):
            tot["tool_errors"] += 1
    return tot


def cost_of(model: str, u: dict) -> float:
    pin, pout, pcr, pcw = PRICES[model]
    return (u["input"] * pin + u["output"] * pout + u["cacheRead"] * pcr
            + u["cacheWrite"] * pcw) / 1e6


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("run_name")
    ap.add_argument("--budget", type=float, default=5.0)
    ap.add_argument("--minutes", type=float, default=45)
    ap.add_argument("--from-run", help="review round: start from this run's files")
    ap.add_argument("--review", help="review round: findings file (review/<model>.md)")
    a = ap.parse_args()
    if a.model not in PRICES:
        sys.exit(f"unknown model {a.model}")
    if bool(a.from_run) != bool(a.review):
        sys.exit("--from-run and --review go together")

    run_dir = RUNS / a.run_name
    if run_dir.exists():
        sys.exit(f"{run_dir} already exists")
    run_dir.mkdir(parents=True)
    work = run_dir / "work"
    if a.from_run:
        # copy-on-write copy of the previous round's folder: its files and its Go clone
        subprocess.run(["cp", "-c", "-R", str(RUNS / a.from_run / "work"), str(work)], check=True)
        template = (HERE.parent / "review" / "TEMPLATE.md").read_text()
        findings = Path(a.review).read_text().strip()
        message = template.replace("{{FINDINGS}}", findings).replace("{{PROMPT}}", PROMPT.strip())
    else:
        work.mkdir()
        subprocess.run(["cp", "-c", "-R", str(GO_REF), str(work / "go")], check=True)
        message = PROMPT
    (run_dir / "prompt.md").write_text(message)
    log, err = run_dir / "pi.jsonl", run_dir / "pi.stderr"

    env = dict(os.environ)          # AWS credentials and profile come from your environment
    env.setdefault("AWS_REGION", "us-east-1")
    cmd = [PI, "-p", "--model", f"amazon-bedrock/{a.model}", "--mode", "json", "--no-session",
           "--no-extensions", "--no-skills", "--no-context-files", "--no-mcp",
           "--no-prompt-templates", message]
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    stop_reason = "finished"
    with open(log, "w") as out, open(err, "w") as errf:
        proc = subprocess.Popen(cmd, cwd=work, stdout=out, stderr=errf, env=env,
                                start_new_session=True)
        while proc.poll() is None:
            time.sleep(10)
            spent = cost_of(a.model, usage_of(log))
            elapsed = time.monotonic() - t0
            reason = ("budget" if spent > a.budget else
                      "time" if elapsed > a.minutes * 60 else None)
            if reason:
                stop_reason = reason
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                break
    seconds = round(time.monotonic() - t0)
    u = usage_of(log)

    check = {"passed": False, "note": "no skyline.py"}
    if (work / "skyline.py").exists():
        res = subprocess.run([sys.executable, str(HERE / "check_plain.py"), str(work),
                              str(work / "go")], capture_output=True, text=True)
        try:
            check = json.loads(res.stdout)
        except json.JSONDecodeError:
            check = {"passed": False, "note": "checker output not JSON", "raw": res.stdout[-800:]}

    result = {
        "model": a.model, "run": a.run_name, "started": started.isoformat(timespec="seconds"),
        "seconds": seconds, "stop_reason": stop_reason, "exit_code": proc.returncode,
        "cost_usd": round(cost_of(a.model, u), 4), "pi_cost_usd": round(u["pi_cost"], 4),
        "tokens": {k: u[k] for k in ("input", "output", "cacheRead", "cacheWrite")},
        "responses": u["responses"], "tool_calls": u["tool_calls"],
        "tool_errors": u["tool_errors"], "model_errors": u["errors"][:5],
        "files": sorted(p.name for p in work.iterdir() if p.name != "go"),
        "skyline_lines": (len((work / "skyline.py").read_text().splitlines())
                          if (work / "skyline.py").exists() else 0),
        "check": check,
    }
    (run_dir / "run.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
    print(json.dumps({k: result[k] for k in ("model", "seconds", "stop_reason", "cost_usd",
                                             "responses", "tool_calls", "skyline_lines")}))
    print("check passed:", check.get("passed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
