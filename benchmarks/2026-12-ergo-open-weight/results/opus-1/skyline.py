#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13.0"]
# ///
"""skyline.py - replay the history of a Git repository as an animated city skyline.

Every directory is a building, every commit lights windows, new districts go up
under cranes, and the camera pulls back as the city grows.

    uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD]
                           [--duration SECONDS] [--fps N] [--plain]
"""

from __future__ import annotations

import argparse
import datetime as _dt
import math
import os
import random
import shutil
import signal
import subprocess
import sys
import time
import unicodedata
import zlib
from collections import defaultdict

# --------------------------------------------------------------------------------------
# Reading the history
# --------------------------------------------------------------------------------------

FIELD, RECORD = "\x1f", "\x1e"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


class Commit:
    __slots__ = ("full", "short", "author", "date", "hour", "tz", "ctime", "subject", "changes")

    def __init__(self, full, short, author, iso, ctime, subject):
        self.full = full
        self.short = short
        self.author = author
        self.date = iso[:10]
        try:
            self.hour = int(iso[11:13]) + int(iso[14:16]) / 60.0
        except ValueError:
            self.hour = 12.0
        self.tz = iso[19:] or "Z"
        self.ctime = int(ctime) if ctime.strip().lstrip("-").isdigit() else 0
        self.subject = subject
        self.changes: list[tuple[str, str]] = []


def git(repo: str, *args: str, stdin: bytes | None = None, check: bool = True) -> bytes:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat", LC_ALL="C")
    proc = subprocess.run(
        ["git", "-C", repo, "-c", "core.quotepath=off", *args],
        input=stdin,
        capture_output=True,
        env=env,
    )
    if check and proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip()
        raise SystemExit(f"skyline: git {args[0]} failed: {msg}")
    return proc.stdout if proc.returncode == 0 else b""


def load_history(repo: str, since: str | None, until: str | None):
    """Return (initial_files, commits). Each commit carries its file changes
    relative to the previously replayed commit, so the city always matches the
    real tree of the commit being shown."""
    opts = []
    if since:
        opts.append(f"--since={since}")
    if until:
        opts.append(f"--until={until}")
    fmt = "%H%x1f%h%x1f%aN%x1f%aI%x1f%ct%x1f%s%x1e"
    raw = git(repo, "log", "--no-show-signature", "--reverse", *opts, f"--format={fmt}", "HEAD")
    commits: list[Commit] = []
    for rec in raw.decode("utf-8", "replace").split(RECORD):
        rec = rec.strip("\n")
        if not rec:
            continue
        parts = rec.split(FIELD, 5)
        if len(parts) < 6:
            continue
        commits.append(Commit(*parts))
    initial: set[str] = set()
    if not commits:
        return initial, commits

    first = commits[0].full
    parent = git(repo, "rev-parse", "-q", "--verify", f"{first}^1^{{commit}}", check=False).decode().strip()
    lines = []
    if parent:
        out = git(repo, "ls-tree", "-r", "--name-only", "-z", parent)
        initial = {p.decode("utf-8", "replace") for p in out.split(b"\0") if p}
        lines.append(f"{first} {parent}")
    else:
        lines.append(first)
    for prev, cur in zip(commits, commits[1:]):
        lines.append(f"{cur.full} {prev.full}")
    out = git(
        repo, "diff-tree", "--stdin", "--root", "--always", "-r", "--no-renames",
        "--name-status", "-z",
        stdin=("\n".join(lines) + "\n").encode(),
    )
    toks = out.split(b"\0")
    p, n = 0, len(commits)
    for i, c in enumerate(commits):
        head = c.full.encode()
        while p < len(toks) and toks[p] != head:  # resynchronise defensively
            p += 1
        p += 1
        nxt = commits[i + 1].full.encode() if i + 1 < n else None
        ch = c.changes
        while p + 1 < len(toks) and toks[p] != nxt and toks[p]:
            st = toks[p][:1].decode()
            ch.append((st, toks[p + 1].decode("utf-8", "replace")))
            p += 2
    return initial, commits


# --------------------------------------------------------------------------------------
# Choosing the buildings
# --------------------------------------------------------------------------------------


def ancestors(path: str) -> list[str]:
    parts = path.split("/")[:-1]
    out = [""]
    for k in range(1, len(parts) + 1):
        out.append("/".join(parts[:k]))
    return out


class Plan:
    """A fixed partition of every path the replay will ever see into buildings."""

    def __init__(self, initial: set[str], commits: list[Commit], target: int = 26):
        sub = defaultdict(int)
        direct = defaultdict(int)
        psub = defaultdict(int)
        pdirect = defaultdict(int)
        children: dict[str, set[str]] = defaultdict(set)
        live: set[str] = set()

        dirty: set[str] = set()

        def touch(path: str, d: int):
            anc = ancestors(path)
            for k, a in enumerate(anc):
                sub[a] += d
                dirty.add(a)
                if k:
                    children[anc[k - 1]].add(a)
            direct[anc[-1]] += d

        def sample():
            # Peaks are sampled every few commits, so that a directory that only
            # exists for a moment (added and removed again) does not get a building.
            for a in dirty:
                if sub[a] > psub[a]:
                    psub[a] = sub[a]
                if direct[a] > pdirect[a]:
                    pdirect[a] = direct[a]
            dirty.clear()

        for f in initial:
            live.add(f)
            touch(f, 1)
        sample()
        every = max(1, len(commits) // 400)
        for i, c in enumerate(commits):
            for st, path in c.changes:
                if st == "D":
                    if path in live:
                        live.discard(path)
                        touch(path, -1)
                elif path not in live:
                    live.add(path)
                    touch(path, 1)
            if i % every == every - 1 or i == len(commits) - 1:
                sample()

        self.psub, self.pdirect, self.children = psub, pdirect, children
        total = max(1, psub[""])
        best = None
        t = float(total)
        while t >= 2:
            groups = self._attempt(t)
            n = len(groups)
            score = abs(n - target) + (100 if n > 30 or n < 12 else 0)
            if best is None or score < best[0]:
                best = (score, groups)
            if n > 34:
                break
            t /= 1.12
        groups = best[1] if best else [("suburbs", "suburbs", [("tree", "")])]
        self._finish(groups)

    def _attempt(self, T: float):
        psub, pdirect, children = self.psub, self.pdirect, self.children
        leaves = []  # (kind, dir, weight, parent)
        work = [("", None)]
        while work:
            d, par = work.pop()
            if psub[d] > T and children[d]:
                for c in children[d]:
                    work.append((c, d))
                if pdirect[d] > 0:
                    leaves.append(("self", d, pdirect[d], d))
            else:
                leaves.append(("tree", d, psub[d], par if par is not None else ""))
        tmin = T * 0.3
        groups = []  # (name, label, members)
        small_by_parent = defaultdict(list)
        for kind, d, w, par in leaves:
            if w >= tmin:
                if kind == "self":
                    name = d or "(root)"
                    nm = (d + "/*") if d else "(root files)"
                    groups.append((nm, None, [(kind, d)]))
                else:
                    groups.append((d or "(root)", None, [(kind, d)]))
            else:
                small_by_parent[par].append((kind, d, w))
        suburbs = []
        for par, items in sorted(small_by_parent.items()):
            items.sort(key=lambda it: it[1])
            chunks, cur, cw = [], [], 0
            for it in items:
                if cur and cw + it[2] > T:
                    chunks.append((cur, cw))
                    cur, cw = [], 0
                cur.append(it)
                cw += it[2]
            if cur:
                chunks.append((cur, cw))
            for members, w in chunks:
                if w < tmin or not par:
                    suburbs.extend(members)
                    continue
                names = [m[1].rsplit("/", 1)[-1] if m[0] == "tree" else "*" for m in members]
                names = [x for x in names if x != "*"] or ["*"]
                if len(chunks) == 1:
                    nm = f"{par}/(other)"
                else:
                    nm = f"{par}/[{names[0]}..{names[-1]}]"
                groups.append((nm, None, [(m[0], m[1]) for m in members]))
        if suburbs:
            groups.append(("suburbs", "suburbs", [(m[0], m[1]) for m in suburbs]))
        return groups

    def _finish(self, groups):
        # order: by path, so that districts stand together; suburbs at the edge of town
        groups.sort(key=lambda g: (g[0] == "suburbs", g[0].replace("(", "~")))
        self.names = [g[0] for g in groups]
        self.tree_map: dict[str, int] = {}
        self.self_map: dict[str, int] = {}
        for bid, (_, _, members) in enumerate(groups):
            for kind, d in members:
                (self.tree_map if kind == "tree" else self.self_map)[d] = bid
        self.labels = make_labels(self.names)
        self.districts = [district_of(n) for n in self.names]
        self._cache: dict[str, int] = {}
        self.fallback = len(self.names) - 1

    def lookup(self, path: str) -> int:
        b = self._cache.get(path)
        if b is not None:
            return b
        anc = ancestors(path)
        b = self.self_map.get(anc[-1])
        if b is None:
            for a in reversed(anc):
                b = self.tree_map.get(a)
                if b is not None:
                    break
        if b is None:
            b = self.fallback
        self._cache[path] = b
        return b


def district_of(name: str) -> str:
    if name == "suburbs":
        return "suburbs"
    parts = name.split("/")
    if parts[0] == "src" and len(parts) > 1:
        return "src/" + parts[1].split("[")[0]
    return parts[0]


def make_labels(names: list[str]) -> list[str]:
    def base(n: str, k: int) -> str:
        if n == "suburbs":
            return "suburbs"
        if n.startswith("(root"):
            return "/"
        parts = n.split("/")
        last = parts[-1]
        if last == "*":
            parts = parts[:-1]
            stem = "/".join(parts[-k:])
            return stem
        if last == "(other)":
            return "/".join(parts[:-1][-k:]) + " etc"
        if last.startswith("["):
            inner = last[1:-1].split("..")
            stem = "/".join(parts[:-1][-k:])
            return f"{stem} {inner[0][:1]}-{inner[-1][:1]}"
        return "/".join(parts[-k:])

    labels = [base(n, 1) for n in names]
    for k in (2, 3, 4):
        seen = defaultdict(list)
        for i, lab in enumerate(labels):
            seen[lab].append(i)
        dup = [i for v in seen.values() if len(v) > 1 for i in v]
        if not dup:
            break
        for i in dup:
            labels[i] = base(names[i], k)
    return labels


# --------------------------------------------------------------------------------------
# The city simulation (shared by plain and animated modes)
# --------------------------------------------------------------------------------------

PALETTE = [
    (255, 196, 54), (64, 190, 255), (255, 92, 92), (110, 230, 120), (205, 130, 255),
    (255, 150, 60), (60, 225, 205), (255, 135, 200), (180, 205, 255), (210, 250, 110),
    (255, 220, 160), (150, 150, 255), (255, 110, 150), (140, 210, 160),
]


def hsv(h: float, s: float, v: float):
    i = int(h * 6) % 6
    f = h * 6 - int(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    r, g, b = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]
    return (int(r * 255), int(g * 255), int(b * 255))


NICE = []
for _e in range(0, 9):
    for _m in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8):
        _v = _m * 10**_e
        if _v == int(_v):
            NICE.append(int(_v))
NICE = sorted(set(NICE))


def fmt_scale(hundredths: int) -> str:
    if hundredths % 100 == 0:
        return str(hundredths // 100)
    return f"{hundredths / 100:.2f}".rstrip("0").rstrip(".")


class Building:
    __slots__ = ("bid", "name", "label", "district", "files", "state", "t0", "x", "lit", "shown",
                 "touch", "touch_frame", "ever")

    def __init__(self, bid, name, label, district):
        self.bid, self.name, self.label, self.district = bid, name, label, district
        self.files = 0
        self.state = "empty"  # empty -> build -> up -> demo -> empty
        self.t0 = 0
        self.x = None
        self.lit: dict[int, tuple[int, tuple, str]] = {}
        self.shown = 0.0
        self.touch = None
        self.touch_frame = -999
        self.ever = False


class City:
    def __init__(self, plan: Plan, initial: set[str], commits: list[Commit], fps: int):
        self.plan = plan
        self.commits = commits
        self.fps = fps
        self.buildings = [Building(i, n, plan.labels[i], plan.districts[i]) for i, n in enumerate(plan.names)]
        self.files: set[str] = set()
        self.applied = 0
        self.counts: dict[str, int] = defaultdict(int)
        self.scale = 100  # hundredths of files per floor
        self.scale_target = 100
        self.build_frames = max(2, round(1.6 * fps))
        self.demo_frames = max(2, round(1.2 * fps))
        self.fade_frames = max(3, round(1.6 * fps))
        for f in initial:
            self.files.add(f)
            self.buildings[plan.lookup(f)].files += 1
        for b in self.buildings:
            if b.files:
                b.state, b.ever = "up", True
        # stable author colours: the strongest builders get the most distinct colours
        totals = defaultdict(int)
        for c in commits:
            totals[c.author] += 1
        ranked = sorted(totals, key=lambda a: (-totals[a], a))
        self.colors = {}
        for i, a in enumerate(ranked):
            if i < len(PALETTE):
                self.colors[a] = PALETTE[i]
            else:
                h = (zlib.crc32(a.encode()) % 1000) / 1000.0
                self.colors[a] = hsv(h, 0.5, 0.97)
        self.totals = totals

    def color(self, author):
        return self.colors.get(author, (230, 230, 230))

    def apply_until(self, idx: int, frame: int):
        while self.applied < idx:
            c = self.commits[self.applied]
            self.applied += 1
            self.counts[c.author] += 1
            col = self.color(c.author)
            for st, path in c.changes:
                b = self.buildings[self.plan.lookup(path)]
                h = zlib.crc32(path.encode())
                if st == "D":
                    if path in self.files:
                        self.files.discard(path)
                        b.files -= 1
                    b.lit[h] = (frame, col, "del")
                elif st == "A" and path not in self.files:
                    self.files.add(path)
                    b.files += 1
                    b.lit[h] = (frame, col, "new")
                else:
                    if path not in self.files:  # defensive
                        self.files.add(path)
                        b.files += 1
                    b.lit[h] = (frame, col, "mod")
                b.touch, b.touch_frame = col, frame
        for b in self.buildings:
            if b.files > 0 and b.state in ("empty", "demo"):
                b.state, b.t0, b.ever = "build", frame, True
            elif b.files <= 0 and b.state in ("build", "up"):
                b.state, b.t0 = "demo", frame
            elif b.state == "build" and frame - b.t0 >= self.build_frames:
                b.state = "up"
            elif b.state == "demo" and frame - b.t0 >= self.demo_frames:
                b.state, b.x = "empty", None
                b.lit.clear()

    def standing(self):
        return [b for b in self.buildings if b.files > 0]

    def visible(self):
        return [b for b in self.buildings if b.state != "empty"]

    def floors(self, b) -> int:
        return (b.files * 100 + self.scale - 1) // self.scale if b.files > 0 else 0

    def init_scale(self, max_floors: int):
        """When the replay starts mid-history, frame the city that already exists."""
        tallest = max((b.files for b in self.buildings), default=0)
        if tallest * 100 > self.scale * max(2, max_floors):
            need = tallest / (max(2, max_floors) * 0.8)
            self.scale = self.scale_target = next((v for v in NICE if v >= need), NICE[-1]) * 100

    def update_scale(self, max_floors: int):
        """Camera: pull back (never forward) so the tallest building fits."""
        max_floors = max(2, max_floors)
        tallest = max((b.files for b in self.buildings), default=0)
        if tallest * 100 > self.scale_target * max_floors:
            need = tallest / (max_floors * 0.8)
            nice = next((v for v in NICE if v >= need), NICE[-1])
            self.scale_target = max(self.scale_target, nice * 100)
        elif self.scale < self.scale_target and tallest * 100 * 10 <= self.scale * max_floors * 8:
            # the spike that started the pull-back is gone (e.g. 581 zoneinfo files
            # added and deleted the next day): settle on the next round scale instead
            self.scale_target = next((v * 100 for v in NICE if v * 100 >= self.scale), self.scale)
        if self.scale < self.scale_target:
            overflow = tallest * 100 / (self.scale * max_floors)
            step = 1.07 if overflow <= 1.05 else min(1.25, 1.07 + (overflow - 1.05) * 0.5)
            # Scales are kept to quarters below 4 and to whole numbers above, so that
            # files / scale is exact in floating point too.
            q = 25 if self.scale < 400 else 100
            new = int(self.scale * step) // q * q
            if new <= self.scale:
                new = self.scale + q
            self.scale = min(new, self.scale_target)

    def top_authors(self, n=10):
        return sorted(self.counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def frame_schedule(commits: list[Commit], frames: int) -> list[int]:
    """For every frame, how many commits have been applied. Long silences in the
    history (1972 -> 1974 -> 1988 -> 2008) linger on screen a little."""
    n = len(commits)
    if n == 0:
        return []
    w = [1.0] * n
    bonus = [0.0] * n
    for i in range(n - 1):
        gap = (commits[i + 1].ctime - commits[i].ctime) / 86400.0
        if gap > 7:
            bonus[i] = math.log10(gap) * max(1.0, n / 250.0)
    sb = sum(bonus)
    if sb > 0.25 * n:
        k = 0.25 * n / sb
        bonus = [b * k for b in bonus]
    starts, acc = [], 0.0
    for i in range(n):
        starts.append(acc)
        acc += w[i] + bonus[i]
    total = acc
    out, j = [], 0
    for f in range(1, frames + 1):
        t = total * f / frames
        while j < n and starts[j] <= t + 1e-9:
            j += 1
        out.append(max(1, j))
    out[-1] = n
    return out


# --------------------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------------------


class Layout:
    def __init__(self, W: int, H: int, n_buildings_hint: int = 20):
        self.W, self.H = W, H
        self.ticker = H - 1
        self.label_rows = 2
        self.ground = H - 2 - self.label_rows
        self.base = self.ground - 1  # lowest floor row
        self.big = W >= 98 and H >= 30
        self.board_n = max(3, min(10, H - 20))
        self.board_w = min(34, max(24, W // 4))
        self.top_area = 1 + (5 if self.big else 3) + 1  # title, date, info line
        top_limit = max(self.top_area + 1, self.board_n + 3)
        self.top = top_limit
        # one row is kept for roofs and antennas
        self.max_floors = max(2, self.base - top_limit)


PLAIN_LAYOUT = Layout(120, 40)


# --------------------------------------------------------------------------------------
# Drawing
# --------------------------------------------------------------------------------------

FONT = {
    "0": ["###", "#.#", "#.#", "#.#", "###"],
    "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"],
    "3": ["###", "..#", ".##", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"],
    "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"],
    "7": ["###", "..#", "..#", ".#.", ".#."],
    "8": ["###", "#.#", "###", "#.#", "###"],
    "9": ["###", "#.#", "###", "..#", "###"],
    "-": ["...", "...", "###", "...", "..."],
    " ": ["...", "...", "...", "...", "..."],
}

# sky keyframes: hour -> (zenith colour, horizon colour)
SKY = [
    (0.0, (6, 8, 26), (18, 22, 54)),
    (4.3, (6, 8, 26), (20, 24, 58)),
    (5.6, (40, 36, 92), (238, 124, 92)),
    (7.0, (78, 138, 210), (222, 196, 160)),
    (10.0, (52, 120, 214), (150, 200, 240)),
    (16.0, (60, 124, 210), (165, 205, 238)),
    (18.2, (66, 52, 118), (250, 120, 64)),
    (19.6, (22, 20, 58), (92, 52, 92)),
    (21.0, (6, 8, 26), (18, 22, 54)),
    (24.0, (6, 8, 26), (18, 22, 54)),
]

DISTRICT_COLORS = {
    "doc": (128, 104, 86),
    "misc": (96, 112, 96),
    "src/cmd": (74, 92, 132),
    "src/pkg": (92, 104, 122),
    "src/lib": (112, 90, 124),
    "src/lib9": (88, 98, 110),
    "src/libmach": (88, 98, 110),
    "test": (124, 92, 78),
    "suburbs": (112, 108, 92),
}


def lerp(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t), int(a[2] + (b[2] - a[2]) * t))


def scale_rgb(c, k):
    return (min(255, int(c[0] * k)), min(255, int(c[1] * k)), min(255, int(c[2] * k)))


def sky_colors(hour: float):
    hour %= 24
    for (h0, z0, o0), (h1, z1, o1) in zip(SKY, SKY[1:]):
        if h0 <= hour <= h1:
            t = (hour - h0) / (h1 - h0) if h1 > h0 else 0
            return lerp(z0, z1, t), lerp(o0, o1, t)
    return SKY[0][1], SKY[0][2]


def daylight(hour: float) -> float:
    hour %= 24
    if 7 <= hour <= 17.5:
        return 1.0
    if 5 <= hour < 7:
        return (hour - 5) / 2
    if 17.5 < hour <= 20:
        return 1 - (hour - 17.5) / 2.5
    return 0.0


def district_color(d: str):
    if d in DISTRICT_COLORS:
        return DISTRICT_COLORS[d]
    h = (zlib.crc32(d.encode()) % 1000) / 1000.0
    return hsv(h, 0.22, 0.48)


def cell_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def clean(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    return "".join(c if c.isprintable() else " " for c in s)


def fit(s: str, width: int) -> str:
    out, w = [], 0
    for c in s:
        cw = cell_width(c)
        if w + cw > width:
            if out and width >= 1:
                while out and w + 1 > width:
                    w -= cell_width(out.pop())
                out.append("…")
            break
        out.append(c)
        w += cw
    return "".join(out)


def strwidth(s: str) -> int:
    return sum(cell_width(c) for c in s)


class Canvas:
    __slots__ = ("W", "H", "ch", "fg", "bg")

    def __init__(self, W, H):
        self.W, self.H = W, H
        self.ch = [[" "] * W for _ in range(H)]
        self.fg = [[(255, 255, 255)] * W for _ in range(H)]
        self.bg = [[(0, 0, 0)] * W for _ in range(H)]

    def put(self, x, y, c, fg=None, bg=None):
        if 0 <= x < self.W and 0 <= y < self.H:
            self.ch[y][x] = c
            if fg is not None:
                self.fg[y][x] = fg
            if bg is not None:
                self.bg[y][x] = bg

    def text(self, x, y, s, fg, bg=None):
        if not (0 <= y < self.H):
            return x
        for c in s:
            w = cell_width(c)
            if w == 0:
                continue
            if x + w > self.W:
                break
            if x >= 0:
                self.put(x, y, c, fg, bg)
                if w == 2:
                    self.put(x + 1, y, "", fg, bg)
            x += w
        return x

    def fill(self, x0, y0, w, h, bg, c=" ", fg=None):
        for y in range(max(0, y0), min(self.H, y0 + h)):
            rc, rf, rb = self.ch[y], self.fg[y], self.bg[y]
            for x in range(max(0, x0), min(self.W, x0 + w)):
                rc[x] = c
                rb[x] = bg
                if fg is not None:
                    rf[x] = fg


class Renderer:
    def __init__(self, city: City, repo_name: str, color_system: str | None):
        self.city = city
        self.repo_name = repo_name
        self.color_system = color_system or "truecolor"
        self.cache: dict = {}
        rnd = random.Random(7)
        self.stars = [(rnd.random(), rnd.random(), rnd.random() * 6.28, rnd.random()) for _ in range(260)]
        self.hour = None
        self.slot = None
        self.size = None

    # ----- encoding -------------------------------------------------------------------
    def style(self, fg, bg):
        key = (fg, bg)
        s = self.cache.get(key)
        if s is None:
            if self.color_system == "truecolor":
                s = f"\x1b[0;38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m"
            else:
                from rich.color import Color
                from rich.style import Style
                from rich.console import ColorSystem

                cs = {"256": ColorSystem.EIGHT_BIT, "standard": ColorSystem.STANDARD,
                      "windows": ColorSystem.WINDOWS}.get(self.color_system, ColorSystem.EIGHT_BIT)
                st = Style(color=Color.from_rgb(*fg), bgcolor=Color.from_rgb(*bg))
                r = st.render("\x07", color_system=cs)
                s = "\x1b[0m" + r[: r.index("\x07")]
            if len(self.cache) > 20000:
                self.cache.clear()
            self.cache[key] = s
        return s

    def encode(self, cv: Canvas) -> str:
        out = []
        style = self.style
        for y in range(cv.H):
            rc, rf, rb = cv.ch[y], cv.fg[y], cv.bg[y]
            last = None
            for x in range(cv.W):
                f, b = rf[x], rb[x]
                if (f, b) != last:
                    last = (f, b)
                    out.append(style(f, b))
                out.append(rc[x])
            if y < cv.H - 1:
                out.append("\r\n")
        return "".join(out)

    # ----- frame ----------------------------------------------------------------------
    def draw(self, W, H, frame, lay: Layout, commit: Commit | None, final=False):
        city = self.city
        cv = Canvas(W, H)
        if self.size != (W, H):
            self.size = (W, H)
            self.slot = None
        # sky: ease the clock towards the time of the current commit
        target = commit.hour if commit else 12.0
        if self.hour is None:
            self.hour = target
        else:
            d = (target - self.hour + 12) % 24 - 12
            self.hour = (self.hour + d * 0.6) % 24
        hour = self.hour
        zen, hor = sky_colors(hour)
        light = daylight(hour)
        sky_rows = lay.ground
        for y in range(H):
            t = min(1.0, y / max(1, sky_rows - 1)) ** 1.6
            cv.fill(0, y, W, 1, lerp(zen, hor, t))
        # stars and moon / sun
        night = 1 - light
        if night > 0.05:
            for sx, sy, ph, br in self.stars:
                x, y = int(sx * W), int(sy * sy * (sky_rows - 2))
                tw = 0.5 + 0.5 * math.sin(frame * 0.45 + ph)
                k = night * (0.35 + 0.65 * tw) * (0.5 + br * 0.5)
                if k < 0.25:
                    continue
                bgc = cv.bg[y][x] if 0 <= y < H and 0 <= x < W else (0, 0, 0)
                ch = "*" if br > 0.93 and tw > 0.7 else ("+" if br > 0.8 else ("·" if br > 0.3 else "."))
                cv.put(x, y, ch, lerp(bgc, (255, 250, 225), k))
        self.draw_sun(cv, lay, hour)
        # city
        self.draw_city(cv, lay, frame, light)
        # ground and labels
        self.draw_ground(cv, lay, frame)
        # sky furniture
        self.draw_header(cv, lay, commit, hour, zen, hor)
        self.draw_board(cv, lay, commit)
        self.draw_ticker(cv, lay, commit)
        if final:
            self.draw_summary(cv, lay)
        return cv

    def draw_sun(self, cv, lay, hour):
        W = cv.W
        top, bottom = lay.top_area + 1, lay.base - 2
        if 5.5 <= hour <= 19.5:
            p = (hour - 5.5) / 14.0
            col = lerp((255, 140, 60), (255, 236, 150), math.sin(p * math.pi))
            moon = False
        else:
            p = ((hour - 19.5) % 24) / 10.0
            col = (235, 235, 215)
            moon = True
        x = int(W * 0.06 + p * W * 0.6)
        y = int(bottom - math.sin(p * math.pi) * (bottom - top))
        shape = ["▄██▄", "▀██▀"] if not moon else ["▄█▀", "▀█▄"]
        for dy, row in enumerate(shape):
            for dx, c in enumerate(row):
                cv.put(x + dx, y + dy, c, col)

    def layout_slots(self, W, n):
        avail = max(1.0, W - 2.0)
        fit_slot = min(14.0, avail / max(1, n))
        if self.slot is None:
            self.slot = fit_slot
        elif fit_slot < self.slot:
            # pull back faster when the city badly overflows the screen
            k = 0.94 if self.slot * n <= avail * 1.08 else 0.85
            self.slot = max(fit_slot, self.slot * k)
        return self.slot

    def draw_city(self, cv, lay, frame, light):
        city = self.city
        vis = city.visible()
        n = len(vis)
        if not n:
            return
        slot = self.layout_slots(cv.W, n)
        x0 = (cv.W - slot * n) / 2.0
        gap = 1 if slot < 7 else 2
        bw = max(1, int(slot) - gap)
        self.bw = bw
        fade = city.fade_frames
        lk = 0.5 + 0.5 * light
        unlit_day = (52, 58, 70)
        for i, b in enumerate(vis):
            tx = x0 + i * slot + (slot - bw) / 2.0
            if b.x is None:
                b.x = tx
            else:
                b.x += (tx - b.x) * 0.35
            left = int(round(b.x))
            target_h = city.floors(b)
            if b.state == "demo":
                target_h = 0
            b.shown += (target_h - b.shown) * 0.45
            if abs(target_h - b.shown) < 0.5:
                b.shown = float(target_h)
            h = int(math.ceil(b.shown - 1e-6))
            body = scale_rgb(district_color(b.district), lk)
            unlit = scale_rgb(unlit_day, 0.55 + 0.45 * light)
            base = lay.base
            if b.state == "demo":
                p = (frame - b.t0) / city.demo_frames
                self.draw_rubble(cv, left, base, bw, h, p, frame, body)
                continue
            build_p = (frame - b.t0) / city.build_frames if b.state == "build" else 1.0
            # body
            solid_h = h if build_p >= 1 else int(h * min(1.0, build_p * 1.2))
            top_row = base - h + 1
            if h > 0:
                cv.fill(left, top_row, bw, h, body)
            if bw >= 3:
                wcols = list(range(1, bw - 1, 2)) if bw >= 7 else list(range(1, bw - 1))
            else:
                wcols = list(range(bw))
            nw = len(wcols)
            for fl in range(h):
                y = base - fl
                for c in wcols:
                    cv.put(left + c, y, "■", unlit)
            # lit windows
            if h > 0 and nw:
                cells = h * nw
                dead = []
                for key, (t, col, kind) in b.lit.items():
                    age = frame - t
                    if age > fade:
                        dead.append(key)
                        continue
                    s = key % cells
                    fl, c = divmod(s, nw)
                    x, y = left + wcols[c], base - fl
                    k = age / fade
                    if kind == "new":
                        if k < 0.3:
                            cv.put(x, y, "█", lerp((255, 255, 255), col, k / 0.3))
                        else:
                            cv.put(x, y, "█", lerp(col, unlit, (k - 0.3) / 0.7))
                    elif kind == "del":
                        if k < 0.35:
                            cv.put(x, y, "x", (255, 70, 50))
                        else:
                            cv.put(x, y, "·", lerp((120, 40, 30), unlit, (k - 0.35) / 0.65))
                    else:
                        cv.put(x, y, "■", lerp(col, unlit, k * k))
                for key in dead:
                    del b.lit[key]
            else:
                b.lit = {k: v for k, v in b.lit.items() if frame - v[0] <= fade}
            # roof
            if h > 0:
                roof = scale_rgb(body, 0.75)
                for c in range(bw):
                    cv.put(left + c, top_row - 1, "▄", roof)
                if target_h >= lay.max_floors * 0.6 and bw >= 3 and b.state == "up":
                    cv.put(left + bw // 2, top_row - 2, "╻", (200, 200, 210))
                    if frame % 12 < 6:
                        cv.put(left + bw // 2, top_row - 3, "·", (255, 60, 60))
            if build_p < 1:
                self.draw_scaffold(cv, left, base, bw, h, solid_h, frame, b)

    def draw_scaffold(self, cv, left, base, bw, h, solid_h, frame, b):
        steel = (236, 170, 40)
        dark = (48, 40, 30)
        for fl in range(solid_h, max(h, solid_h + 1)):
            y = base - fl
            for c in range(bw):
                v = c % 2 == 0
                hz = fl % 2 == 0
                ch = "┼" if v and hz else ("│" if v else ("─" if hz else " "))
                cv.put(left + c, y, ch, steel, dark)
        top = base - max(h, 1) - 1
        # crane: mast to the right of the site, jib reaching over it
        mast_x = left + bw
        jib_y = top - 2
        for y in range(jib_y, base + 1):
            cv.put(mast_x, y, "║", (245, 205, 40))
        reach = max(5, bw + 3)
        for c in range(1, reach + 1):
            cv.put(mast_x - c, jib_y, "═", (245, 205, 40))
        for c in range(1, 4):
            cv.put(mast_x + c, jib_y, "═", (245, 205, 40))
        cv.put(mast_x, jib_y, "╬", (245, 205, 40))
        cv.put(mast_x + 3, jib_y + 1, "█", (140, 140, 140))
        hook = mast_x - 1 - ((frame - b.t0) // 2) % max(1, reach - 1)
        for y in range(jib_y + 1, top + 1):
            cv.put(hook, y, "│", (200, 200, 200))
        cv.put(hook, top + 1, "▀", (200, 80, 40))

    def draw_rubble(self, cv, left, base, bw, h, p, frame, body):
        rnd = random.Random(left * 31 + frame)
        dust = (150, 140, 125)
        hh = max(0, int(h))
        for fl in range(hh):
            y = base - fl
            for c in range(bw):
                cv.put(left + c, y, rnd.choice("▓▒░"), scale_rgb(body, 1.1), scale_rgb(body, 0.6))
        # dust cloud
        for _ in range(int(bw * 2 * (1 - p)) + 1):
            x = left + rnd.randint(-1, bw)
            y = base - hh - rnd.randint(0, 2)
            cv.put(x, y, rnd.choice("░▒."), dust)
        for c in range(bw):
            cv.put(left + c, base, "▄", (110, 100, 90))

    def draw_ground(self, cv, lay, frame):
        W = cv.W
        g = lay.ground
        cv.fill(0, g, W, 1, (46, 46, 52))
        for x in range(W):
            if (x // 3) % 2 == 0:
                cv.put(x, g, "─", (150, 140, 90))
        for r in range(lay.label_rows):
            cv.fill(0, g + 1 + r, W, 1, (20, 20, 26))
        vis = self.city.visible()
        if not vis or self.slot is None:
            return
        slot = self.slot
        rows = lay.label_rows
        maxw = max(1, int(slot * rows) - 1)
        if slot >= 9:
            rows, maxw = 1, max(1, int(slot) - 1)
        bw = getattr(self, "bw", 1)
        used: list[list[tuple[int, int]]] = [[] for _ in range(rows)]
        order = sorted(range(len(vis)), key=lambda i: vis[i].state == "demo")
        for i in order:
            b = vis[i]
            if b.x is None:
                continue
            center = b.x + bw / 2.0
            lab = fit(b.label, maxw)
            lw = strwidth(lab)
            x = int(round(center - lw / 2.0))
            x = max(0, min(W - lw, x))
            r = i % rows
            if any(x <= u1 and x + lw - 1 >= u0 - 0 for u0, u1 in used[r]) or any(
                x - 1 <= u1 and x + lw >= u0 for u0, u1 in used[r]
            ):
                continue  # never let labels run into each other while the city moves
            used[r].append((x, x + lw - 1))
            y = g + 1 + r
            col = scale_rgb(district_color(b.district), 1.9)
            if b.state == "build":
                col = (250, 200, 50)
            elif b.state == "demo":
                col = (230, 90, 70)
            elif frame - b.touch_frame < self.city.fade_frames and b.touch:
                col = lerp(b.touch, col, (frame - b.touch_frame) / self.city.fade_frames)
            cv.text(x, y, lab, col)

    def draw_header(self, cv, lay, commit, hour, zen, hor):
        W = cv.W
        city = self.city
        bright = 0.3 * zen[0] + 0.59 * zen[1] + 0.11 * zen[2] > 95
        ink = (20, 28, 60) if bright else (244, 244, 255)
        dim = (50, 60, 100) if bright else (170, 180, 210)
        x = 2
        x = cv.text(x, 0, "SKYLINE", (255, 200, 60) if not bright else (140, 60, 0))
        x = cv.text(x, 0, f" · {self.repo_name}", ink)
        total = len(city.commits)
        cv.text(x + 2, 0, f"commit {city.applied:,}/{total:,}", dim)
        date = commit.date if commit else "----------"
        self.big_text(cv, 2, 1, date, ink, lay.big)
        y = 1 + (5 if lay.big else 3)
        if commit:
            try:
                wd = _dt.date.fromisoformat(commit.date).strftime("%a")
            except ValueError:
                wd = ""
            hh, mm = int(commit.hour), int(round((commit.hour % 1) * 60)) % 60
            clock = f"{wd} {hh:02d}:{mm:02d} {commit.tz}"
        else:
            clock = ""
        x = cv.text(2, y, clock, dim)
        zooming = city.scale < city.scale_target
        sc = fmt_scale(city.scale)
        lab = f" 1 floor = {sc} file{'s' if city.scale != 100 else ''} "
        x = cv.text(x + 3, y, lab, (20, 20, 30), (255, 200, 60) if zooming else (220, 220, 230))
        if zooming:
            cv.text(x + 1, y, "◂ camera pulling back ▸", (255, 210, 80) if not bright else (120, 50, 0))
        else:
            nb = len(city.standing())
            cv.text(x + 2, y, f"{len(city.files):,} files · {nb} buildings", dim)

    def big_text(self, cv, x, y, s, col, big):
        for ch in s:
            g = FONT.get(ch, FONT[" "])
            if big:
                for r in range(5):
                    for c in range(3):
                        if g[r][c] == "#":
                            cv.put(x + 2 * c, y + r, "█", col)
                            cv.put(x + 2 * c + 1, y + r, "█", col)
                x += 7
            else:
                for r in range(3):
                    for c in range(3):
                        t = g[2 * r][c] == "#"
                        b = 2 * r + 1 < 5 and g[2 * r + 1][c] == "#"
                        if t or b:
                            cv.put(x + c, y + r, "█" if t and b else ("▀" if t else "▄"), col)
                x += 4

    def draw_board(self, cv, lay, commit):
        city = self.city
        n = lay.board_n
        bw = min(lay.board_w, cv.W - 4)
        x0 = cv.W - bw - 1
        frame_c = (120, 110, 90)
        panel = (16, 16, 24)
        cv.fill(x0, 0, bw, n + 2, panel)
        cv.text(x0, 0, "┌" + "─" * (bw - 2) + "┐", frame_c)
        cv.text(x0 + 2, 0, " TOP BUILDERS ", (255, 210, 90))
        for r in range(1, n + 1):
            cv.put(x0, r, "│", frame_c)
            cv.put(x0 + bw - 1, r, "│", frame_c)
        cv.text(x0, n + 1, "└" + "─" * (bw - 2) + "┘", frame_c)
        top = city.top_authors(n)
        cur = commit.author if commit else None
        shown = False
        for i, (a, cnt) in enumerate(top):
            y = 1 + i
            col = city.color(a)
            num = f"{cnt:,}"
            namew = bw - 7 - len(num)
            if a == cur:
                shown = True
                cv.fill(x0 + 1, y, bw - 2, 1, scale_rgb(col, 0.45))
                cv.text(x0 + 1, y, "▶", (255, 255, 255))
                cv.text(x0 + 2, y, "█", col)
                cv.text(x0 + 4, y, fit(clean(a), namew), (255, 255, 255))
                cv.text(x0 + bw - 2 - len(num), y, num, (255, 255, 255))
            else:
                cv.text(x0 + 2, y, "█", col)
                cv.text(x0 + 4, y, fit(clean(a), namew), scale_rgb(col, 0.95))
                cv.text(x0 + bw - 2 - len(num), y, num, (190, 190, 200))
        if cur and not shown:
            col = city.color(cur)
            cnt = city.counts.get(cur, 0)
            s = f"▶ {clean(cur)} ({cnt})"
            cv.fill(x0, n + 2, bw, 1, panel)
            cv.text(x0 + 1, n + 2, fit(s, bw - 2), col)

    def draw_ticker(self, cv, lay, commit):
        y = lay.ticker
        cv.fill(0, y, cv.W, 1, (8, 8, 14))
        if not commit:
            return
        x = cv.text(1, y, commit.short, (255, 200, 60))
        x = cv.text(x + 2, y, clean(commit.author), self.city.color(commit.author))
        x = cv.text(x + 2, y, fit(clean(commit.subject), max(0, cv.W - x - 3)), (225, 225, 230))

    def draw_summary(self, cv, lay):
        city = self.city
        cs = city.commits
        top = city.top_authors(3)
        lines = [
            f"{self.repo_name}: {cs[0].date} → {cs[-1].date}" if cs else self.repo_name,
            f"{len(cs):,} commits by {len(city.counts):,} authors",
            f"{len(city.files):,} files in {len(city.standing())} buildings",
            "top builders: " + ", ".join(f"{a} ({c:,})" for a, c in top),
        ]
        w = min(cv.W - 4, max(strwidth(l) for l in lines) + 4)
        h = len(lines) + 2
        x0 = max(0, (cv.W - w) // 2)
        y0 = max(1, lay.top - h // 2 + 1)
        cv.fill(x0, y0, w, h, (14, 14, 22))
        cv.text(x0, y0, "╔" + "═" * (w - 2) + "╗", (255, 200, 60))
        cv.text(x0, y0 + h - 1, "╚" + "═" * (w - 2) + "╝", (255, 200, 60))
        for i, l in enumerate(lines):
            cv.put(x0, y0 + 1 + i, "║", (255, 200, 60))
            cv.put(x0 + w - 1, y0 + 1 + i, "║", (255, 200, 60))
            cv.text(x0 + 2, y0 + 1 + i, fit(clean(l), w - 4), (255, 255, 255) if i == 0 else (210, 210, 220))


# --------------------------------------------------------------------------------------
# Modes
# --------------------------------------------------------------------------------------


def run_plain(city: City, schedule: list[int], out):
    lay = PLAIN_LAYOUT
    commits = city.commits
    total = len(commits)
    w = out.write
    city.init_scale(lay.max_floors)
    for f, idx in enumerate(schedule, start=1):
        city.apply_until(idx, f)
        city.update_scale(lay.max_floors)
        c = commits[city.applied - 1]
        buf = [f"FRAME {f} COMMIT {city.applied}/{total} {c.date} {c.short}", f"SCALE {fmt_scale(city.scale)}"]
        for b in city.standing():
            buf.append(f"BUILDING {b.name}\t{b.files}\t{city.floors(b)}")
        for a, n in city.top_authors(10):
            buf.append(f"AUTHOR {a}\t{n}")
        buf.append("")
        w("\n".join(buf) + "\n")
    buf = ["SUMMARY"]
    for a, n in sorted(city.counts.items(), key=lambda kv: (-kv[1], kv[0])):
        buf.append(f"AUTHOR {a}\t{n}")
    buf.append(f"TOTAL files={len(city.files)} commits={total}")
    w("\n".join(buf) + "\n")
    out.flush()


def run_tty(city: City, schedule: list[int], fps: int, repo_name: str, color_system):
    out = sys.stdout
    rnd = Renderer(city, repo_name, color_system)
    fd = None
    old_attrs = None
    try:
        import termios

        if sys.stdin.isatty():
            fd = sys.stdin.fileno()
            old_attrs = termios.tcgetattr(fd)
            new = termios.tcgetattr(fd)
            new[3] &= ~(termios.ECHO | termios.ICANON)
            termios.tcsetattr(fd, termios.TCSADRAIN, new)
    except Exception:
        fd = None
    out.write("\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[2J")
    out.flush()
    try:
        period = 1.0 / fps
        start = time.monotonic()
        hold = 3 * fps
        n_frames = len(schedule)
        commits = city.commits
        last_size = None
        W, H = shutil.get_terminal_size((120, 40))
        city.init_scale(Layout(W, H).max_floors)
        for f in range(1, n_frames + hold + 1):
            final = f > n_frames
            idx = schedule[-1] if final else schedule[f - 1]
            W, H = shutil.get_terminal_size((120, 40))
            if (W, H) != last_size:
                last_size = (W, H)
                out.write("\x1b[0m\x1b[2J")
            lay = Layout(W, H)
            city.apply_until(idx, f)
            if W < 40 or H < 14:
                city.update_scale(lay.max_floors)
                out.write("\x1b[0m\x1b[H\x1b[2J" + "terminal too small for the city"[: max(1, W - 1)])
            else:
                city.update_scale(lay.max_floors)
                commit = commits[city.applied - 1] if city.applied else None
                deadline = start + (f - 1) * period
                if time.monotonic() - deadline < 2 * period or final or f == n_frames:
                    cv = rnd.draw(W, H, f, lay, commit, final=final)
                    out.write("\x1b[H" + rnd.encode(cv) + "\x1b[0m")
            out.flush()
            delay = start + f * period - time.monotonic()
            if delay > 0:
                time.sleep(delay)
    finally:
        out.write("\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l")
        out.flush()
        if fd is not None and old_attrs is not None:
            import termios

            termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Replay a Git repository's history as a city skyline.")
    ap.add_argument("repo", metavar="REPO")
    ap.add_argument("--since", metavar="YYYY-MM-DD")
    ap.add_argument("--until", metavar="YYYY-MM-DD")
    ap.add_argument("--duration", type=float, default=60.0, metavar="SECONDS")
    ap.add_argument("--fps", type=int, default=12, metavar="N")
    ap.add_argument("--plain", action="store_true", help="print frames as text, no animation")
    args = ap.parse_args(argv)
    if args.fps < 1:
        ap.error("--fps must be at least 1")
    if args.duration <= 0:
        ap.error("--duration must be positive")
    repo = args.repo
    if not os.path.isdir(repo):
        ap.error(f"{repo}: not a directory")
    plain = args.plain or not sys.stdout.isatty()

    def sigterm(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, sigterm)
    try:
        status = None
        if not plain:
            from rich.console import Console

            err = Console(stderr=True)
            status = err.status("Reading the history of the city…")
            status.start()
        try:
            initial, commits = load_history(repo, args.since, args.until)
            plan = Plan(initial, commits)
        finally:
            if status:
                status.stop()
        frames = max(1, round(args.duration * args.fps))
        schedule = frame_schedule(commits, frames)
        city = City(plan, initial, commits, args.fps)
        name = os.path.basename(os.path.abspath(repo).rstrip("/")) or repo
        if plain:
            run_plain(city, schedule, sys.stdout)
        else:
            from rich.console import Console

            cs = Console().color_system
            if not commits:
                print("No commits to replay.")
                return 0
            run_tty(city, schedule, args.fps, name, cs)
            print(f"{name}: {len(commits):,} commits, {len(city.counts):,} authors, "
                  f"{len(city.files):,} files in {len(city.standing())} buildings.")
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
