# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Minimal plain-mode-only reference for check_plain.py (no graphics). Not a model output."""

import argparse
import math
import subprocess
from collections import Counter, defaultdict

ap = argparse.ArgumentParser()
ap.add_argument("repo")
ap.add_argument("--since")
ap.add_argument("--until")
ap.add_argument("--duration", type=int, default=60)
ap.add_argument("--fps", type=int, default=12)
ap.add_argument("--plain", action="store_true")
a = ap.parse_args()

rng = ([f"--since={a.since}"] if a.since else []) + ([f"--until={a.until}"] if a.until else [])
out = subprocess.run(["git", "-C", a.repo, "log", "--reverse", "--no-renames", "--name-status",
                      "--format=tformat:\x01%h\x02%ad\x02%aN", "--date=short", *rng, "HEAD"],
                     capture_output=True, text=True, check=True).stdout
commits = []
for chunk in out.split("\x01")[1:]:
    head, *rest = chunk.split("\n")
    h, d, name = head.split("\x02")
    changes = [line.split("\t") for line in rest if line.strip()]
    commits.append((h, d, name, changes))


def building(path: str) -> str:
    parts = path.split("/")
    return "/".join(parts[:2]) if len(parts) > 2 else (parts[0] if len(parts) > 1 else "(root)")


files: set[str] = set()
authors: Counter = Counter()
n = len(commits)
frames = a.duration * a.fps
scale = 1.0
ci = 0
MAX_FLOORS = 30
for f in range(1, frames + 1):
    target = math.ceil(n * f / frames)
    while ci < target:
        h, d, name, changes = commits[ci]
        authors[name] += 1
        for st, *paths in changes:
            if st.startswith("A") or st.startswith("M"):
                files.add(paths[-1])
            elif st.startswith("D"):
                files.discard(paths[0])
        ci += 1
    per = defaultdict(int)
    for p in files:
        per[building(p)] += 1
    tallest = max(per.values(), default=0)
    if tallest / scale > MAX_FLOORS:
        scale = min(scale * 1.25, tallest / MAX_FLOORS)
    h, d, *_ = commits[ci - 1]
    print(f"FRAME {f} COMMIT {ci}/{n} {d} {h}")
    print(f"SCALE {scale}")
    for b, c in sorted(per.items()):
        print(f"BUILDING {b}\t{c}\t{math.ceil(c / scale)}")
    for name, c in sorted(authors.items(), key=lambda x: (-x[1], x[0]))[:10]:
        print(f"AUTHOR {name}\t{c}")
    print()
print("SUMMARY")
for name, c in sorted(authors.items(), key=lambda x: (-x[1], x[0])):
    print(f"AUTHOR {name}\t{c}")
print(f"TOTAL files={len(files)} commits={n}")
