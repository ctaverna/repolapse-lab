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

    def __init__(self, initial: set[str], commits: list[Commit], target: int = 20):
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
        groups = best[1] if best else [("suburbs", ("suburbs", ""), [("tree", "")])]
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
                    nm = (d + "/*") if d else "(root files)"
                    groups.append((nm, ("self", d), [(kind, d)]))
                else:
                    groups.append((d or "(root)", ("tree", d), [(kind, d)]))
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
                groups.append((nm, ("group", par), [(m[0], m[1]) for m in members]))
        if suburbs:
            groups.append(("suburbs", ("suburbs", ""), [(m[0], m[1]) for m in suburbs]))
        return groups

    def _finish(self, groups):
        # Order by district, then by path, so that src/cmd, src/pkg and test stand
        # together as neighbourhoods; suburbs at the edge of town.
        def key(g):
            return (g[0] == "suburbs", district_of(g[1]), g[0].replace("(", "~"))

        groups.sort(key=key)
        self.names = [g[0] for g in groups]
        self.meta = [g[1] for g in groups]
        self.tree_map: dict[str, int] = {}
        self.self_map: dict[str, int] = {}
        for bid, (_, _, members) in enumerate(groups):
            for kind, d in members:
                (self.tree_map if kind == "tree" else self.self_map)[d] = bid
        self.districts = [district_of(m) for m in self.meta]
        self.labels = [static_label(m) for m in self.meta]
        self._cache: dict[str, int] = {}
        self._mcache: dict[str, str] = {}
        self.fallback = len(self.names) - 1

    def member(self, path: str, bid: int) -> str:
        """For a building that groups several sibling directories, the sibling
        this path belongs to (used to name the building after what it holds now)."""
        m = self._mcache.get(path)
        if m is None:
            kind, par = self.meta[bid]
            if kind != "group":
                m = ""
            else:
                rel = path[len(par) + 1:] if par else path
                m = rel.split("/", 1)[0] if "/" in rel else par.rsplit("/", 1)[-1]
            self._mcache[path] = m
        return m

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


def district_of(meta) -> str:
    """The neighbourhood a building stands in: the directory that contains it."""
    kind, d = meta
    if kind == "suburbs":
        return "suburbs"
    if kind == "group":
        return d or "/"
    if kind == "self":
        return d.rsplit("/", 1)[0] if "/" in d else (d or "/")
    return d.rsplit("/", 1)[0] if "/" in d else d


def static_label(meta) -> str:
    kind, d = meta
    if kind == "suburbs":
        return "suburbs"
    if kind == "group":
        return d.rsplit("/", 1)[-1] if d else "/"
    return d.rsplit("/", 1)[-1] if d else "/"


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
                 "touch", "touch_frame", "ever", "members", "lead", "crane", "style")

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
        self.members: dict[str, int] = defaultdict(int)
        self.lead = None  # the member a group building is currently named after
        self.crane = None  # does this construction site get a tower crane?
        self.style = zlib.crc32(name.encode())

    def current_label(self) -> str:
        """Name the building after what it holds *now*: for a building that groups
        sibling directories, its largest member at this moment (plus "+" if it has
        company). In 1972 the building holding src/pkg/debug is called "debug"."""
        live = {k: v for k, v in self.members.items() if v > 0}
        if not live or "" in live:
            return self.label
        best = max(live, key=lambda k: (live[k], k))
        cur = self.lead
        if cur not in live or live[best] > live[cur] * 1.25 + 2:
            self.lead = cur = best
        return cur + ("+" if len(live) > 1 else "")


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
        self.events: list[tuple[int, str, int]] = []  # (frame, "up" | "down", building)
        self.zoom_from = None  # scale when the current pull-back started
        self.zoom_end = -999
        self._frame = 0
        for f in initial:
            self.files.add(f)
            bid = plan.lookup(f)
            self.buildings[bid].files += 1
            self.buildings[bid].members[plan.member(f, bid)] += 1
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
        self._frame = frame
        while self.applied < idx:
            c = self.commits[self.applied]
            self.applied += 1
            self.counts[c.author] += 1
            col = self.color(c.author)
            plan = self.plan
            for st, path in c.changes:
                bid = plan.lookup(path)
                b = self.buildings[bid]
                h = zlib.crc32(path.encode())
                if st == "D":
                    if path in self.files:
                        self.files.discard(path)
                        b.files -= 1
                        b.members[plan.member(path, bid)] -= 1
                    b.lit[h] = (frame, col, "del")
                elif st == "A" and path not in self.files:
                    self.files.add(path)
                    b.files += 1
                    b.members[plan.member(path, bid)] += 1
                    b.lit[h] = (frame, col, "new")
                else:
                    if path not in self.files:  # defensive
                        self.files.add(path)
                        b.files += 1
                        b.members[plan.member(path, bid)] += 1
                    b.lit[h] = (frame, col, "mod")
                b.touch, b.touch_frame = col, frame
        for b in self.buildings:
            if b.files > 0 and b.state in ("empty", "demo"):
                b.state, b.t0, b.ever, b.crane = "build", frame, True, None
                self.events.append((frame, "up", b.bid))
            elif b.files <= 0 and b.state in ("build", "up"):
                b.state, b.t0 = "demo", frame
                self.events.append((frame, "down", b.bid))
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
        if self.scale < self.scale_target and self.zoom_from is None:
            self.zoom_from = self.scale
        if self.scale < self.scale_target:
            overflow = tallest * 100 / (self.scale * max_floors)
            step = 1.05 if overflow <= 1.05 else min(1.12, 1.05 + (overflow - 1.05) * 0.5)
            # never close the whole gap in one frame: the pull-back always spans frames
            step = min(step, max(1.05, (self.scale_target / self.scale) ** 0.5))
            # Scales are kept to quarters below 4 and to whole numbers above, so that
            # files / scale is exact in floating point too.
            q = 25 if self.scale < 400 else 100
            new = int(self.scale * step) // q * q
            if new <= self.scale:
                new = self.scale + q
            self.scale = min(new, self.scale_target)
            self.zoom_end = self._frame
        elif self.zoom_from is not None and self._frame - self.zoom_end > 8:
            self.zoom_from = None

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
        top_limit = max(self.top_area + 2, self.board_n + 3)  # + event caption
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

# Sky colours by hours from the nearest sunrise or sunset (negative at night):
# (hours, zenith colour, horizon colour)
SKY = [
    (-12.0, (5, 7, 24), (16, 20, 50)),
    (-1.7, (5, 7, 24), (16, 20, 50)),
    (-0.8, (26, 26, 72), (96, 56, 100)),
    (0.0, (58, 66, 136), (240, 132, 84)),
    (0.9, (76, 124, 200), (236, 186, 140)),
    (2.0, (52, 120, 214), (150, 200, 240)),
    (12.0, (46, 112, 210), (150, 200, 240)),
]

DISTRICT_COLORS = {
    "doc": (128, 104, 86),
    "misc": (96, 112, 96),
    "src": (112, 90, 124),
    "src/cmd": (74, 92, 132),
    "src/pkg": (92, 104, 122),
    "test": (124, 92, 78),
    "suburbs": (112, 108, 92),
}


def lerp(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t), int(a[2] + (b[2] - a[2]) * t))


def scale_rgb(c, k):
    return (min(255, int(c[0] * k)), min(255, int(c[1] * k)), min(255, int(c[2] * k)))


def circ(d: float) -> float:
    """Signed difference between two clock hours, in (-12, 12]."""
    return (d + 12) % 24 - 12


def sun_times(date: str):
    """Rough sunrise and sunset, in local clock time, for a mid-northern latitude
    with summer time: about 5:25-20:25 in June, 7:25-16:50 in December."""
    try:
        doy = _dt.date.fromisoformat(date).timetuple().tm_yday
    except ValueError:
        doy = 172
    c = math.cos(2 * math.pi * (doy - 172) / 365.0)
    return 6.4 - 1.0 * c, 18.6 + 1.8 * c


def elevation(hour: float, sr: float, ss: float) -> float:
    """Hours since sunrise or until sunset by day, minus hours of darkness by night."""
    hour %= 24
    if sr <= hour <= ss:
        return min(hour - sr, ss - hour)
    return -min((sr - hour) % 24, (hour - ss) % 24)


def sky_colors(e: float):
    for (e0, z0, h0), (e1, z1, h1) in zip(SKY, SKY[1:]):
        if e <= e1:
            t = max(0.0, min(1.0, (e - e0) / (e1 - e0)))
            return lerp(z0, z1, t), lerp(h0, h1, t)
    return SKY[-1][1], SKY[-1][2]


def daylight(e: float) -> float:
    return max(0.0, min(1.0, (e + 0.8) / 2.0))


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
    __slots__ = ("W", "H", "ch", "fg", "bg", "top")

    def __init__(self, W, H):
        self.W, self.H = W, H
        self.top = 0  # rows above this one are not drawn (the city is clipped under the header)
        self.ch = [[" "] * W for _ in range(H)]
        self.fg = [[(255, 255, 255)] * W for _ in range(H)]
        self.bg = [[(0, 0, 0)] * W for _ in range(H)]

    def put(self, x, y, c, fg=None, bg=None):
        if 0 <= x < self.W and self.top <= y < self.H:
            self.ch[y][x] = c
            if fg is not None:
                self.fg[y][x] = fg
            if bg is not None:
                self.bg[y][x] = bg

    def text(self, x, y, s, fg, bg=None):
        if not (self.top <= y < self.H):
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
        for y in range(max(self.top, y0), min(self.H, y0 + h)):
            rc, rf, rb = self.ch[y], self.fg[y], self.bg[y]
            for x in range(max(0, x0), min(self.W, x0 + w)):
                rc[x] = c
                rb[x] = bg
                if fg is not None:
                    rf[x] = fg


SKY_DRIFT = 0.12  # preferred hours of clock per frame the sky moves forward
SKY_LIMIT = 10.0  # most the sky's brightness may change in one frame (0-255)
PANEL = (8, 10, 26)
INK = (244, 244, 255)
DIM_INK = (178, 188, 222)
ACCENT = (255, 200, 60)


class Renderer:
    def __init__(self, city: City, repo_name: str, color_system: str | None):
        self.city = city
        self.repo_name = repo_name
        self.color_system = color_system or "truecolor"
        self.cache: dict = {}
        rnd = random.Random(7)
        self.stars = [(rnd.random(), rnd.random(), rnd.random() * 6.28, rnd.random()) for _ in range(260)]
        cars = [(200, 60, 50), (230, 230, 225), (60, 110, 190), (230, 180, 40), (70, 70, 80), (120, 160, 120)]
        self.cars = [(rnd.random(), (0.25 + rnd.random() * 0.35) * rnd.choice((-1, 1)), cars[i % len(cars)])
                     for i in range(5)]
        self.hour = None
        self.sun = None
        self.featured = None
        self.slot = None
        self.size = None
        self.bw = 1
        self.widths: dict[int, int] = {}
        self.zoom_label = None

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

    # ----- which commit this frame shows ---------------------------------------------
    def feature(self, lo: int, hi: int, last: bool) -> int:
        """Choose the commit this frame shows (clock, ticker, highlighted author) and
        move the sky.

        At full speed a frame applies a dozen commits or more, made at all hours, and
        showing the sky of the last one makes it strobe. Instead the sky runs like a
        time-lapse towards the commit just ahead of it in the day, and changes colour
        by at most SKY_LIMIT per frame; the frame then shows, among the commits it
        applied, the one whose time of day looks most like that sky. The sky always
        shows the time of the commit on screen (or the closest the frame allows)."""
        cs = self.city.commits
        if hi <= 0:
            return None
        if last:
            pick = hi - 1
            target = cs[pick].hour
        elif hi > lo:
            ph = cs[lo].hour if self.hour is None else self.hour
            ahead = min(range(lo, hi), key=lambda i: (abs(circ(cs[i].hour - ph - SKY_DRIFT)), -i))
            target = cs[ahead].hour
            pick = None
        else:
            pick = self.featured if self.featured is not None else hi - 1
            target = cs[pick].hour
        sun = sun_times(cs[pick if pick is not None else hi - 1].date)
        if self.hour is None:
            self.hour, self.sun = target, sun
        else:
            # the seasons change gradually too (1972 to 1974 is July to January)
            self.sun = tuple(a + max(-0.1, min(0.1, b - a)) for a, b in zip(self.sun, sun))
            self.hour = self.advance_sky(self.hour, target)
        if pick is None:
            z0, o0 = self.sky_lum(self.hour)

            def cost(i):
                z, o = self.sky_lum(cs[i].hour)
                return abs(z - z0) + abs(o - o0) + 4 * abs(circ(cs[i].hour - self.hour)), -i

            pick = min(range(lo, hi), key=cost)
        self.featured = pick
        return pick

    def sky_lum(self, h):
        z, o = sky_colors(elevation(h, *self.sun))
        return 0.299 * z[0] + 0.587 * z[1] + 0.114 * z[2], 0.299 * o[0] + 0.587 * o[1] + 0.114 * o[2]

    def advance_sky(self, hour: float, target: float) -> float:
        """Move the sky's clock towards the target, as far as it can go without the
        sky's colour changing by more than SKY_LIMIT. Night and noon have a constant
        colour, so the sky crosses them at once; dawn and dusk take a second or so."""
        fwd = (target - hour) % 24
        if fwd > 18:  # a little behind: go back rather than round the whole day
            fwd -= 24
        if abs(fwd) < 1e-6:
            return target

        lum = self.sky_lum
        z0, o0 = lum(hour)
        step = 0.02 if fwd > 0 else -0.02
        moved = step if abs(step) < abs(fwd) else fwd  # always make some progress
        while abs(moved) < abs(fwd):
            nxt = moved + step
            if abs(nxt) > abs(fwd):
                nxt = fwd
            z, o = lum(hour + nxt)
            if abs(z - z0) > SKY_LIMIT or abs(o - o0) > SKY_LIMIT:
                break
            moved = nxt
        return (hour + moved) % 24

    # ----- frame ----------------------------------------------------------------------
    def draw(self, W, H, frame, lay: Layout, idx: int | None, final=False):
        city = self.city
        cv = Canvas(W, H)
        if self.size != (W, H):
            self.size = (W, H)
            self.slot = None
        commit = city.commits[idx] if idx is not None and city.commits else None
        if self.hour is None:  # draw() called without feature(): follow the commit
            self.hour = commit.hour if commit else 12.0
            self.sun = sun_times(commit.date if commit else "")
        hour = self.hour
        sr, ss = self.sun
        e = elevation(hour, sr, ss)
        zen, hor = sky_colors(e)
        light = daylight(e)
        sky_rows = lay.ground
        for y in range(H):
            t = min(1.0, y / max(1, sky_rows - 1)) ** 1.6
            cv.fill(0, y, W, 1, lerp(zen, hor, t))
        night = 1 - light
        if night > 0.05:
            for sx, sy, ph, br in self.stars:
                x, y = int(sx * W), int(sy * sy * (sky_rows - 2))
                tw = 0.5 + 0.5 * math.sin(frame * 0.3 + ph)
                k = night * (0.45 + 0.55 * tw) * (0.5 + br * 0.5)
                if k < 0.25:
                    continue
                bgc = cv.bg[y][x] if 0 <= y < H and 0 <= x < W else (0, 0, 0)
                ch = "*" if br > 0.93 else ("+" if br > 0.8 else ("·" if br > 0.3 else "."))
                cv.put(x, y, ch, lerp(bgc, (255, 250, 225), k))
        self.draw_sun(cv, lay, hour, sr, ss)
        self.draw_zoom_guide(cv, lay, frame)
        cv.top = lay.top - 1  # a tower that outgrows the view is cut by the frame
        self.draw_city(cv, lay, frame, light, hor)
        self.draw_zoom_label(cv)
        cv.top = 0
        self.draw_ground(cv, lay, frame, light)
        self.draw_header(cv, lay, commit, idx, frame)
        self.draw_board(cv, lay, commit)
        self.draw_ticker(cv, lay, commit)
        if final:
            self.draw_summary(cv, lay)
        return cv

    def draw_sun(self, cv, lay, hour, sr, ss):
        W = cv.W
        top, bottom = lay.top_area + 1, lay.base - 2
        hour %= 24
        if sr - 0.4 <= hour <= ss + 0.4:
            p = (hour - sr + 0.4) / (ss - sr + 0.8)
            col = lerp((255, 140, 60), (255, 236, 150), math.sin(p * math.pi))
            moon = False
        else:
            p = ((hour - ss - 0.4) % 24) / (24 - (ss - sr) - 0.8)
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
            # narrow quickly when the city overflows the screen
            k = 0.94 if self.slot * n <= avail * 1.08 else 0.85
            self.slot = max(fit_slot, self.slot * k)
        elif fit_slot > self.slot * 1.02:
            # after a demolition, the neighbours slowly take back the space
            self.slot = min(fit_slot, self.slot * 1.015)
        return self.slot

    def city_extent(self):
        vis = [b for b in self.city.visible() if b.x is not None]
        if not vis:
            return None
        return int(min(b.x for b in vis)), int(max(b.x + self.widths.get(b.bid, self.bw) for b in vis))

    def draw_zoom_guide(self, cv, lay, frame):
        """While the camera pulls back, the top edge of the previous view is drawn as
        a dashed frame that sinks towards the street together with the buildings."""
        city = self.city
        if city.zoom_from is None or city.scale <= city.zoom_from:
            return
        ext = self.city_extent()
        if not ext:
            return
        fade = 1.0 if city.scale < city.scale_target else max(0.0, 1 - (frame - city.zoom_end) / 8)
        if fade <= 0:
            return
        rows = lay.max_floors * city.zoom_from / city.scale
        y = int(round(lay.base - rows + 1))
        x0, x1 = max(0, ext[0] - 1), min(cv.W - 1, ext[1])
        if x1 - x0 < 6:
            return
        for x in range(x0, x1 + 1):
            bgc = cv.bg[y][x] if 0 <= y < cv.H else (0, 0, 0)
            col = lerp(bgc, (255, 214, 90), 0.85 * fade)
            ch = "┌" if x == x0 else ("┐" if x == x1 else ("╌" if x % 2 else " "))
            cv.put(x, y, ch, col)
            if x in (x0, x1):
                for dy in (1, 2):
                    cv.put(x, y + dy, "╎", lerp(cv.bg[min(cv.H - 1, y + dy)][x], (255, 214, 90), 0.7 * fade))
        self.zoom_label = (y, x0, x1, fade)

    def draw_zoom_label(self, cv):
        if not self.zoom_label:
            return
        y, x0, x1, fade = self.zoom_label
        self.zoom_label = None
        lab = " ▾ camera pulling back ▾ "
        lx = (x0 + x1 - len(lab)) // 2
        if lx > x0 and 0 <= y < cv.H:
            cv.text(lx, y, lab, (40, 30, 0), lerp(cv.bg[y][lx], (255, 214, 90), fade))

    # ----- buildings ------------------------------------------------------------------
    def draw_city(self, cv, lay, frame, light, hor):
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
        night = 1 - light
        glass = lerp((28, 32, 46), lerp((66, 80, 106), hor, 0.4), light)
        amber = lerp(glass, (196, 150, 70), 0.8)
        max_cranes = max(1, cv.W // 40)
        cranes = [b for b in vis if b.state == "build" and b.crane and b.x is not None]
        period = 5 * city.fps
        for i, b in enumerate(vis):
            st = b.style
            wd = bw - 1 if bw >= 5 and (st >> 9) & 1 else bw
            self.widths[b.bid] = wd
            tx = x0 + i * slot + (slot - wd) / 2.0
            b.x = tx if b.x is None else b.x + (tx - b.x) * 0.35
            left = int(round(b.x))
            target_h = 0 if b.state == "demo" else city.floors(b)
            b.shown += (target_h - b.shown) * 0.45
            if abs(target_h - b.shown) < 0.5:
                b.shown = float(target_h)
            h = int(math.ceil(b.shown - 1e-6))
            tone = 0.84 + ((st >> 5) % 7) * 0.05
            body = scale_rgb(district_color(b.district), tone * lk)
            base = lay.base
            if b.state == "demo":
                p = (frame - b.t0) / city.demo_frames
                self.draw_rubble(cv, left, base, wd, h, p, frame, body)
                continue
            if b.state == "build" and b.crane is None:
                reach = max(10, wd + 8)
                b.crane = len(cranes) < max_cranes and all(abs(b.x - o.x) > reach for o in cranes)
                if b.crane:
                    cranes.append(b)
            build_p = (frame - b.t0) / city.build_frames if b.state == "build" else 1.0
            solid_h = h if build_p >= 1 else int(h * min(1.0, build_p * 1.2))
            top_row = base - h + 1
            if h > 0:
                cv.fill(left, top_row, wd, h, body)
            # window pattern: classic grid, dense office, ribbon windows, glass mullions
            pat = (st >> 3) % 4
            if wd >= 3:
                if pat == 0 and wd >= 5:
                    wcols, glyph = list(range(1, wd - 1, 2)), "■"
                else:
                    wcols, glyph = list(range(1, wd - 1)), ("▪", "▪", "▀", "▌")[pat]
            else:
                wcols, glyph = list(range(wd)), "▪"
            nw = len(wcols)
            for fl in range(h):
                y = base - fl
                for c in wcols:
                    col = glass
                    if night > 0.3:
                        hsh = (st ^ (fl * 7919 + c * 104729)) * 2654435761 & 0xFFFFFFFF
                        if (hsh >> 8) % 100 < 22 * night and ((frame + (hsh % period)) // period) % 4:
                            col = amber
                    cv.put(left + c, y, glyph, col)
            if h > 0 and nw:
                cells = h * nw
                dead = []
                for key, (t, col, kind) in b.lit.items():
                    age = frame - t
                    if age > fade:
                        dead.append(key)
                        continue
                    fl, c = divmod(key % cells, nw)
                    x, y = left + wcols[c], base - fl
                    k = age / fade
                    if kind == "new":
                        if k < 0.3:
                            cv.put(x, y, "█", lerp((255, 255, 255), col, k / 0.3))
                        else:
                            cv.put(x, y, "█", lerp(col, glass, (k - 0.3) / 0.7))
                    elif kind == "del":
                        if k < 0.35:
                            cv.put(x, y, "x", (255, 70, 50))
                        else:
                            cv.put(x, y, glyph, lerp((14, 12, 16), glass, (k - 0.35) / 0.65))
                    else:
                        cv.put(x, y, glyph if glyph != "▪" else "■", lerp(col, glass, k * k))
                for key in dead:
                    del b.lit[key]
            else:
                b.lit = {k: v for k, v in b.lit.items() if frame - v[0] <= fade}
            if h > 0 and build_p >= 1:
                tall = target_h >= lay.max_floors * 0.55
                self.draw_roof(cv, left, wd, top_row - 1, st % 6, body, tall, frame, lk)
            if build_p < 1:
                self.draw_scaffold(cv, left, base, wd, h, solid_h, frame, b)

    def draw_roof(self, cv, left, wd, r0, kind, body, tall, frame, lk):
        roof = scale_rgb(body, 0.72)
        steel = scale_rgb((200, 200, 210), lk)
        mid = left + wd // 2
        if kind == 5 and wd >= 3:  # dome
            copper = scale_rgb((92, 140, 122), lk)
            cv.text(left, r0, "▗" + "▄" * (wd - 2) + "▖", copper)
            if wd >= 5:
                cv.text(left + 1, r0 - 1, "▗" + "▄" * (wd - 4) + "▖", copper)
            return
        if kind == 2:  # stepped crown
            cv.text(left, r0, "▄" * wd, scale_rgb(body, 0.9))
            if wd >= 4:
                cv.text(left + 1, r0 - 1, "▄" * (wd - 2), scale_rgb(body, 0.8))
            if wd >= 6:
                cv.text(left + 2, r0 - 2, "▄" * (wd - 4), scale_rgb(body, 0.7))
            return
        cv.text(left, r0, "▄" * wd, roof)
        if kind == 1:  # antenna
            cv.put(mid, r0 - 1, "│", steel)
            if tall:
                cv.put(mid, r0 - 2, "╷", steel)
                if frame % 12 < 6:
                    cv.put(mid, r0 - 3, "•", (255, 60, 60))
        elif kind == 3 and wd >= 4:  # water tank
            cv.text(left + wd - 3, r0 - 1, "▟▙", scale_rgb((126, 84, 54), lk))
        elif kind == 4:  # spire
            if wd >= 5:
                cv.text(left + 1, r0 - 1, "▄" * (wd - 2), roof)
                cv.put(mid, r0 - 2, "▲", steel)
            else:
                cv.put(mid, r0 - 1, "▲", steel)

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
        if not b.crane:
            # no crane for this site: a hoist on the side of the scaffold
            top = base - max(h, 1)
            cv.put(left + bw, top, "┐", steel)
            cv.put(left + bw, top + 1 + (frame // 2) % max(1, h), "▪", (200, 80, 40))
            return
        top = base - max(h, 1) - 1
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
        for _ in range(int(bw * 2 * (1 - p)) + 1):
            x = left + rnd.randint(-1, bw)
            y = base - hh - rnd.randint(0, 2)
            cv.put(x, y, rnd.choice("░▒."), dust)
        for c in range(bw):
            cv.put(left + c, base, "▄", (110, 100, 90))

    # ----- street, labels and districts ----------------------------------------------
    def label_color(self, b, frame):
        col = scale_rgb(district_color(b.district), 2.0)
        if b.state == "build":
            return (250, 200, 50)
        if b.state == "demo":
            return (240, 96, 76)
        if frame - b.touch_frame < self.city.fade_frames and b.touch:
            return lerp(b.touch, col, (frame - b.touch_frame) / self.city.fade_frames)
        return col

    def draw_ground(self, cv, lay, frame, light):
        W = cv.W
        g = lay.ground
        cv.fill(0, g, W, 1, (46, 46, 52))
        for x in range(W):
            if (x // 3) % 2 == 0:
                cv.put(x, g, "─", (150, 140, 90))
        for p0, speed, col in self.cars:
            x = int((p0 * (W + 6) + speed * frame) % (W + 6)) - 3
            car = "▄▄▖" if speed > 0 else "▗▄▄"
            cv.text(x, g, car, col)
            if light < 0.5:
                hx = x + 3 if speed > 0 else x - 1
                cv.put(hx, g, "·", (255, 240, 170))
        for r in range(lay.label_rows):
            cv.fill(0, g + 1 + r, W, 1, (20, 20, 26))
        vis = [b for b in self.city.visible() if b.x is not None]
        if not vis or self.slot is None:
            return
        vis.sort(key=lambda b: b.x)
        # names: one row, each name centred under its own building
        slot = self.slot
        short = max(2, int(slot) - 1)
        items = []
        for b in vis:
            wd = self.widths.get(b.bid, self.bw)
            center = b.x + wd / 2.0
            full = clean(b.current_label())
            items.append([b, center, full, self.trim(full, short)])

        def span(center, s):
            x = int(round(center - strwidth(s) / 2.0))
            x = max(0, min(W - strwidth(s), x))
            return x, x + strwidth(s) - 1

        spans = [span(c, s) for _, c, _, s in items]
        # give the full name to a building whose neighbours leave room for it
        for k, (b, c, full, s) in enumerate(items):
            if s == full:
                continue
            for cand in (full, self.trim(full, short + 2), self.trim(full, short + 1)):
                if strwidth(cand) <= strwidth(s):
                    continue
                x0, x1 = span(c, cand)
                if (k == 0 or x0 > spans[k - 1][1] + 1) and (k == len(items) - 1 or x1 < spans[k + 1][0] - 1):
                    items[k][3] = cand
                    spans[k] = (x0, x1)
                    break
        last_end = -2
        for (b, c, full, s), (x0, x1) in zip(items, spans):
            if x0 <= last_end:
                continue
            cv.text(x0, g + 1, s, self.label_color(b, frame))
            last_end = x1
        # districts: a bracket under each neighbourhood of two buildings or more
        if lay.label_rows < 2:
            return
        y = g + 2
        runs = []
        for b in vis:
            if runs and runs[-1][0] == b.district:
                runs[-1][1].append(b)
            else:
                runs.append((b.district, [b]))
        for d, bs in runs:
            if d == "suburbs":
                continue
            x0 = int(round(bs[0].x))
            x1 = int(round(bs[-1].x)) + self.widths.get(bs[-1].bid, self.bw) - 1
            col = scale_rgb(district_color(d), 1.6)
            name = clean(d)
            if len(bs) == 1:
                if name != clean(bs[0].current_label()).rstrip("+") and strwidth(name) <= x1 - x0 + 2:
                    cv.text(int(round((x0 + x1 - strwidth(name) + 1) / 2)), y, name, scale_rgb(col, 0.8))
                continue
            wdt = x1 - x0 + 1
            line = ["─"] * wdt
            line[0], line[-1] = "└", "┘"
            cv.text(x0, y, "".join(line), scale_rgb(col, 0.7))
            lab = name if strwidth(name) <= wdt else fit(name, wdt)
            pad = " " if strwidth(lab) + 2 <= wdt - 2 else ""
            lab = pad + lab + pad
            cv.text(x0 + (wdt - strwidth(lab)) // 2, y, lab, col)

    @staticmethod
    def trim(s: str, w: int) -> str:
        """Shorten a building name to w cells, keeping a trailing "+" (a group)."""
        if strwidth(s) <= w:
            return s
        if s.endswith("+") and w >= 4:
            return Renderer.trim(s[:-1], w - 1) + "+"
        out, n = [], 0
        for ch in s:
            cw = cell_width(ch)
            if n + cw > w:
                break
            out.append(ch)
            n += cw
        return "".join(out)

    # ----- header, billboard, ticker ------------------------------------------------
    def glass(self, cv, x0, y0, w, h, alpha=0.74):
        for y in range(max(0, y0), min(cv.H, y0 + h)):
            rb, rf = cv.bg[y], cv.fg[y]
            for x in range(max(0, x0), min(cv.W, x0 + w)):
                rb[x] = lerp(rb[x], PANEL, alpha)
                rf[x] = lerp(rf[x], PANEL, alpha)

    def draw_header(self, cv, lay, commit, idx, frame):
        """Title, giant date, clock and scale, on a dark glass panel so that they read
        the same against a night sky and a noon sky."""
        W = cv.W
        city = self.city
        pw = max(20, min(W - min(lay.board_w, W - 4) - 3, 76))
        self.glass(cv, 0, 0, pw, lay.top_area + 1)
        x = cv.text(2, 0, "SKYLINE", ACCENT)
        x = cv.text(x, 0, f" · {self.repo_name}", INK)
        total = len(city.commits)
        n = (idx + 1) if idx is not None else 0
        cv.text(x + 2, 0, f"commit {n:,}/{total:,}", DIM_INK)
        date = commit.date if commit else "----------"
        self.big_text(cv, 2, 1, date, INK, lay.big)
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
        x = cv.text(2, y, clock, DIM_INK)
        zooming = city.scale < city.scale_target
        sc = fmt_scale(city.scale)
        lab = f" 1 floor = {sc} file{'s' if city.scale != 100 else ''} "
        pulse = zooming and frame % 6 < 3
        x = cv.text(x + 3, y, lab, (20, 20, 30), (255, 214, 90) if pulse else ((255, 190, 50) if zooming else (220, 220, 230)))
        if zooming:
            cv.text(x + 1, y, fit("camera pulling back", max(0, pw - x - 2)), ACCENT)
        else:
            nb = len(city.standing())
            cv.text(x + 2, y, fit(f"{len(city.files):,} files · {nb} buildings", max(0, pw - x - 3)), DIM_INK)
        self.draw_caption(cv, lay, frame, pw)

    def draw_caption(self, cv, lay, frame, pw):
        """News of the city: which buildings are going up or coming down."""
        city = self.city
        window = round(2.5 * city.fps)
        ups, downs = [], []
        for f, kind, bid in reversed(city.events):
            if frame - f > window:
                break
            b = city.buildings[bid]
            lab = clean(b.current_label()).rstrip("+")
            if b.district not in ("suburbs", lab):
                lab = f"{b.district}/{lab}"
            (ups if kind == "up" else downs).append(lab)
        if len(city.events) > 200:
            del city.events[:-100]
        ups = list(dict.fromkeys(reversed(ups)))
        downs = list(dict.fromkeys(reversed(downs)))
        y = lay.top_area
        x = 2
        maxx = pw - 2

        def part(x, sym, verb, names, col):
            if not names or maxx - x < 14:
                return x
            s = f"{sym} {verb}: " + ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
            return cv.text(x, y, fit(s, max(0, maxx - x)), col) + 3

        x = part(x, "▲", "going up", ups, (255, 205, 70))
        part(x, "▼", "coming down", downs, (255, 120, 95))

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
            before = city.applied
            city.apply_until(idx, f)
            shown = rnd.feature(before, city.applied, f >= n_frames) if city.applied else None
            if W < 40 or H < 14:
                city.update_scale(lay.max_floors)
                out.write("\x1b[0m\x1b[H\x1b[2J" + "terminal too small for the city"[: max(1, W - 1)])
            else:
                city.update_scale(lay.max_floors)
                deadline = start + (f - 1) * period
                if time.monotonic() - deadline < 2 * period or final or f == n_frames:
                    cv = rnd.draw(W, H, f, lay, shown, final=final)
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
