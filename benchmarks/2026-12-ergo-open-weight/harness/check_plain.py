"""Check a skyline.py against the plain-mode contract of the prompt.

Runs the program in plain mode on a Git repository, parses every frame and compares the numbers
with what git itself reports. Prints a JSON report; exit code 0 when every hard check passes.

    python3 check_plain.py WORKDIR REPO [--since D] [--until D] [--duration S] [--fps N]

WORKDIR is the folder that contains the model's skyline.py.
"""

import argparse
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

FRAME_RE = re.compile(r"^FRAME (\d+) COMMIT (\d+)/(\d+) (\d{4}-\d{2}-\d{2}) ([0-9a-f]+)$")
TOTAL_RE = re.compile(r"^TOTAL files=(\d+) commits=(\d+)$")


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True,
                          text=True).stdout


def reference(repo: str, since: str | None, until: str | None) -> dict:
    rng = [f"--since={since}"] if since else []
    rng += [f"--until={until}"] if until else []
    log = git(repo, "log", "--reverse", "--format=%H%x09%h%x09%ad", "--date=short", *rng, "HEAD")
    commits = [line.split("\t") for line in log.splitlines()]
    shortlog = git(repo, "shortlog", "-sn", *rng, "HEAD")
    authors = {}
    for line in shortlog.splitlines():
        count, name = line.strip().split("\t", 1)
        authors[name] = int(count)
    last = commits[-1][0]
    files = len(git(repo, "ls-tree", "-r", "--name-only", last).splitlines())
    return {"commits": len(commits), "last_hash": commits[-1][1], "last_date": commits[-1][2],
            "authors": authors, "files": files}


def parse(stdout: str) -> tuple[list[dict], dict | None, list[str]]:
    frames, summary, errors = [], None, []
    current = None
    in_summary = False
    for n, line in enumerate(stdout.splitlines(), 1):
        if in_summary:
            if line.startswith("AUTHOR "):
                name, _, count = line[7:].rpartition("\t")
                summary["authors"].append((name, int(count)))
            elif m := TOTAL_RE.match(line):
                summary["files"], summary["commits"] = int(m[1]), int(m[2])
            elif line.strip():
                errors.append(f"line {n}: unexpected in SUMMARY: {line[:80]!r}")
            continue
        if m := FRAME_RE.match(line):
            current = {"frame": int(m[1]), "commit": int(m[2]), "total": int(m[3]),
                       "date": m[4], "hash": m[5], "scale": None, "buildings": [], "authors": []}
            frames.append(current)
        elif line == "SUMMARY":
            in_summary = True
            summary = {"authors": [], "files": None, "commits": None}
        elif line.startswith("SCALE ") and current:
            current["scale"] = float(line[6:])
        elif line.startswith("BUILDING ") and current:
            parts = line[9:].split("\t")
            if len(parts) != 3:
                errors.append(f"line {n}: bad BUILDING line: {line[:80]!r}")
                continue
            current["buildings"].append((parts[0], int(parts[1]), int(parts[2])))
        elif line.startswith("AUTHOR ") and current:
            name, _, count = line[7:].rpartition("\t")
            current["authors"].append((name, int(count)))
        elif line.strip():
            errors.append(f"line {n}: unexpected line: {line[:80]!r}")
    return frames, summary, errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("repo")
    ap.add_argument("--since")
    ap.add_argument("--until", default="2012-03-29")
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()

    repo = str(Path(a.repo).resolve())
    ref = reference(repo, a.since, a.until)
    cmd = ["uv", "run", "skyline.py", repo, "--duration", str(a.duration), "--fps", str(a.fps),
           "--plain"]
    cmd += ["--since", a.since] if a.since else []
    cmd += ["--until", a.until] if a.until else []

    report = {"cmd": " ".join(cmd), "hard": {}, "soft": {}, "info": {}}
    t0 = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=a.workdir, capture_output=True, text=True,
                              timeout=a.timeout)
    except subprocess.TimeoutExpired:
        report["hard"]["runs"] = f"FAIL: timeout after {a.timeout}s"
        print(json.dumps(report, indent=2))
        return 1
    report["info"]["seconds"] = round(time.monotonic() - t0, 1)
    report["info"]["stderr_tail"] = proc.stderr[-600:]
    hard, soft, info = report["hard"], report["soft"], report["info"]

    def check(bucket, key, ok, detail=""):
        bucket[key] = "ok" if ok else f"FAIL: {detail}"

    check(hard, "exit_code_0", proc.returncode == 0, f"exit {proc.returncode}")
    check(hard, "no_escape_sequences", "\x1b" not in proc.stdout, "ANSI escapes in plain output")
    frames, summary, errors = parse(proc.stdout)
    check(hard, "format", not errors, "; ".join(errors[:5]))
    info["frames"] = len(frames)
    if not frames or summary is None:
        check(hard, "has_frames_and_summary", False, f"{len(frames)} frames, summary={summary is not None}")
        print(json.dumps(report, indent=2))
        return 1

    check(hard, "frames_numbered_from_1",
          [f["frame"] for f in frames] == list(range(1, len(frames) + 1)), "frame numbers not 1..n")
    check(hard, "total_commits", all(f["total"] == ref["commits"] for f in frames),
          f"expected {ref['commits']}")
    check(hard, "commit_index_non_decreasing",
          all(b["commit"] >= a_["commit"] for a_, b in zip(frames, frames[1:])), "goes backwards")
    last = frames[-1]
    check(hard, "last_frame_is_last_commit", last["commit"] == ref["commits"],
          f"last frame at commit {last['commit']}")
    check(hard, "last_frame_hash_and_date",
          (ref["last_hash"].startswith(last["hash"]) or last["hash"].startswith(ref["last_hash"]))
          and last["date"] == ref["last_date"],
          f"{last['hash']} {last['date']} vs {ref['last_hash']} {ref['last_date']}")

    scales = [f["scale"] for f in frames]
    check(hard, "scale_present", all(s and s > 0 for s in scales), "missing or non-positive SCALE")
    if all(s and s > 0 for s in scales):
        check(hard, "scale_never_decreases", all(b >= a_ for a_, b in zip(scales, scales[1:])),
              "scale decreases")
        worst = max((b / a_ for a_, b in zip(scales, scales[1:])), default=1)
        check(hard, "scale_step_max_25pct", worst <= 1.25 + 1e-9, f"max step x{worst:.2f}")
        info["scale_first_last"] = [scales[0], scales[-1]]
        bad = [(f["frame"], b) for f in frames for b in f["buildings"]
               if b[2] != math.ceil(b[1] / f["scale"])]
        check(hard, "floors_equal_ceil_files_over_scale", not bad, f"{len(bad)} buildings, e.g. {bad[:2]}")

    final_files = sum(b[1] for b in last["buildings"])
    check(hard, "last_frame_files_sum", final_files == ref["files"],
          f"{final_files} vs {ref['files']}")
    check(hard, "summary_total", summary["files"] == ref["files"] and summary["commits"] == ref["commits"],
          f"files={summary['files']} commits={summary['commits']} vs {ref['files']}/{ref['commits']}")
    got = dict(summary["authors"])
    diff = {k: (got.get(k), v) for k, v in ref["authors"].items() if got.get(k) != v}
    extra = [k for k in got if k not in ref["authors"]]
    check(hard, "summary_authors_match_shortlog", not diff and not extra,
          f"{len(diff)} mismatched, {len(extra)} unknown, e.g. {list(diff.items())[:3]}")
    expected_order = sorted(summary["authors"], key=lambda x: (-x[1], x[0]))
    check(soft, "summary_order", summary["authors"] == expected_order, "not sorted by count, name")

    nb = len(last["buildings"])
    info["buildings_last_frame"] = nb
    check(soft, "buildings_12_to_30", 12 <= nb <= 30, f"{nb} buildings")
    check(soft, "billboard_max_10", all(len(f["authors"]) <= 10 for f in frames), "more than 10")
    check(soft, "frames_equal_duration_x_fps", len(frames) == a.duration * a.fps,
          f"{len(frames)} vs {a.duration * a.fps}")

    report["passed"] = all(v == "ok" for v in hard.values())
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
