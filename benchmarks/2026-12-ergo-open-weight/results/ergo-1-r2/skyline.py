#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13.0"]
# ///
"""Replay a git repository's history as an animated city skyline."""

from __future__ import annotations

import argparse
import colorsys
import math
import os
import random
import subprocess
import sys
import time
import zlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from rich.console import Console
from rich.live import Live
from rich.style import Style
from rich.text import Text

# The plain-mode camera frames the city for a 40-row terminal: the tallest
# building may use most of the sky without colliding with the date/billboard.
MAX_FLOORS = 28
AUTHOR_LIMIT = 10


# ---------------------------------------------------------------------------
# data


@dataclass
class Commit:
    full: str
    short: str
    author: str
    date: datetime
    parents: list[str]
    subject: str
    changes: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Building:
    name: str
    path: str | None  # directory path, None for root/suburbs
    files: int = 0


@dataclass
class Frame:
    commit_index: int
    counts: list[int]
    events: dict[int, tuple[list, list, list]]
    top_authors: list[tuple[str, int]]
    labels: list[str]


# ---------------------------------------------------------------------------
# git


def git_output(repo: str, args: list[str]) -> bytes:
    return subprocess.check_output(["git", "-C", repo, *args])


def is_header_token(tok: bytes) -> bool:
    return (
        len(tok) > 41
        and tok[40] == 0x1F
        and all(c in b"0123456789abcdef" for c in tok[:40])
    )


def parse_history(repo: str, since: str | None, until: str | None) -> list[Commit]:
    args = ["log", "--reverse"]
    if since:
        args.append(f"--since={since}")
    if until:
        args.append(f"--until={until}")
    args += [
        "--no-renames",
        "--name-status",
        "-z",
        "--format=%H%x1f%h%x1f%aN%x1f%aI%x1f%P%x1f%s",
        "HEAD",
    ]
    raw = git_output(repo, args)
    tokens = raw.split(b"\0")
    commits: list[Commit] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if not tok:
            i += 1
            continue
        if not is_header_token(tok):
            # Should not happen, but skip defensively.
            i += 1
            continue
        parts = tok.split(b"\x1f", 5)
        if len(parts) < 6:
            i += 1
            continue
        full = parts[0].decode("ascii", "replace")
        short = parts[1].decode("ascii", "replace")
        author = parts[2].decode("utf-8", "replace")
        try:
            date = datetime.fromisoformat(parts[3].decode("ascii"))
        except ValueError:
            date = datetime.now().astimezone()
        parents = parts[4].decode("ascii", "replace").split()
        subject = parts[5].decode("utf-8", "replace")
        commit = Commit(full, short, author, date, parents, subject)
        i += 1
        # Consume the name-status pairs belonging to this commit.  Merge
        # commits are handled separately below (git log shows no diff for them).
        while i < n and not is_header_token(tokens[i]):
            status_tok = tokens[i].lstrip(b"\n")
            if not status_tok:
                i += 1
                continue
            if i + 1 >= n:
                break
            path = tokens[i + 1].decode("utf-8", "replace")
            commit.changes.append((status_tok.decode("ascii", "replace"), path))
            i += 2
        commits.append(commit)

    # For merges, use the diff against the first parent so the replayed state
    # follows the tree that the merge actually produced.
    for commit in commits:
        if len(commit.parents) > 1:
            out = git_output(
                repo,
                [
                    "diff",
                    "--no-renames",
                    "--name-status",
                    "-z",
                    commit.parents[0],
                    commit.full,
                ],
            )
            changes: list[tuple[str, str]] = []
            parts = out.split(b"\0")
            for i in range(0, len(parts) - 1, 2):
                status = parts[i].decode("ascii", "replace")
                if not status:
                    continue
                path = parts[i + 1].decode("utf-8", "replace")
                changes.append((status, path))
            commit.changes = changes
    return commits


def tree_files(repo: str, revision: str) -> set[str]:
    out = git_output(repo, ["ls-tree", "-r", "--name-only", "-z", revision])
    return {
        path
        for path in (
            item.decode("utf-8", "replace") for item in out.split(b"\0")
        )
        if path
    }


def initial_files(repo: str, commits: list[Commit]) -> set[str]:
    if not commits or not commits[0].parents:
        return set()
    return tree_files(repo, commits[0].parents[0])


# ---------------------------------------------------------------------------
# buildings


def parent_dir(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else "."


def common_directory(directories: set[str]) -> str:
    """Deepest directory that contains every given directory."""
    common = min(directories, key=len)
    while True:
        prefix = "." if common == "." else common + "/"
        if all(d == common or d.startswith(prefix) for d in directories):
            return common
        if common == ".":
            return "."
        common = parent_dir(common)


def clean_name(name: str) -> str:
    return name.replace("\t", " ").replace("\r", " ").replace("\n", " ")


def sample_events(items: list, limit: int) -> list:
    """A deterministic sparse sample, so a big import lights some windows."""
    if len(items) <= limit:
        return items
    step = len(items) / limit
    return [items[int(i * step)] for i in range(limit)]


def choose_buildings(final_paths: set[str]) -> tuple[list[Building], dict[str, int], int, int]:
    """Pick a stable partition of the tree into roughly 12-30 buildings."""
    direct: Counter[str] = Counter()
    for path in final_paths:
        direct[parent_dir(path)] += 1

    recursive: Counter[str] = Counter()
    dirs: set[str] = set()
    for directory, count in direct.items():
        cur = directory
        while True:
            recursive[cur] += count
            dirs.add(cur)
            if cur == ".":
                break
            cur = parent_dir(cur)
    dirs.discard(".")

    def covered(directory: str, selected: set[str]) -> bool:
        cur = directory
        while cur != ".":
            if cur in selected:
                return True
            cur = parent_dir(cur)
        return False

    has_root_files = direct.get(".", 0) > 0
    nonroot_dirs = [d for d in direct if d != "."]

    def extras(selected: set[str]) -> int:
        suburbs = any(not covered(d, selected) for d in nonroot_dirs)
        return (1 if has_root_files else 0) + (1 if suburbs else 0)

    values = sorted({recursive[d] for d in dirs}, reverse=True)
    valid: list[tuple[int, int, int, set[str]]] = []
    fallback: list[tuple[int, int, int, set[str]]] = []
    for threshold in values:
        selected = {d for d in dirs if recursive[d] >= threshold}
        count = len(selected) + extras(selected)
        entry = (abs(count - 18), -count, threshold, selected)
        if 12 <= count <= 30:
            valid.append(entry)
        fallback.append(entry)

    if valid:
        _, _, _, selected = min(valid, key=lambda entry: (entry[0], entry[1], entry[2]))
    elif fallback:
        # If every cut is too big, trim the largest directories to a readable
        # number; if the repository simply has few directories, keep them all.
        _, neg_count, _, selected = min(
            fallback, key=lambda entry: (entry[0], entry[1], entry[2])
        )
        count = -neg_count
        if count > 30:
            keep = max(1, 18 - extras(selected))
            selected = set(
                sorted(selected, key=lambda d: (-recursive[d], d))[:keep]
            )
    else:
        selected = set()

    names: set[str] = set()

    def unique(name: str) -> str:
        name = name.replace("\t", " ").replace("\r", " ").replace("\n", " ")
        candidate = name
        while candidate in names:
            candidate += "~"
        names.add(candidate)
        return candidate

    buildings: list[Building] = [Building(unique("."), ".")]
    for directory in sorted(selected, key=lambda d: (d.split("/")[0], d)):
        buildings.append(Building(unique(directory), directory))
    buildings.append(Building(unique("suburbs"), None))

    def sort_key(b: Building) -> tuple:
        if b.path == ".":
            return (0, "", "")
        if b.path is None:
            return (2, "", "")
        return (1, b.path.split("/")[0], b.path)

    buildings.sort(key=sort_key)
    index = {b.path: i for i, b in enumerate(buildings) if b.path is not None}
    root_index = next(i for i, b in enumerate(buildings) if b.path == ".")
    suburb_index = next(i for i, b in enumerate(buildings) if b.path is None)
    return buildings, index, root_index, suburb_index


class City:
    def __init__(
        self,
        buildings: list[Building],
        dir_index: dict[str, int],
        root_index: int,
        suburb_index: int,
        initial: set[str],
    ) -> None:
        self.buildings = buildings
        self.dir_index = dir_index
        self.root_index = root_index
        self.suburb_index = suburb_index
        self.dir_cache: dict[str, int] = {}
        self.files: set[str] = set()
        self.counts = [0] * len(buildings)
        for path in initial:
            self.files.add(path)
            self.counts[self.building_for(path)] += 1
        self.initial_counts = self.counts.copy()

    def building_for(self, path: str) -> int:
        directory = parent_dir(path)
        if directory == ".":
            return self.root_index
        cached = self.dir_cache.get(directory)
        if cached is not None:
            return cached
        cur = directory
        result = self.suburb_index
        while cur != ".":
            found = self.dir_index.get(cur)
            if found is not None:
                result = found
                break
            cur = parent_dir(cur)
        self.dir_cache[directory] = result
        return result

    def current_labels(self) -> list[str]:
        """Names for the buildings based on the directories that exist now.

        A stable final-tree partition decides which files share a building,
        but a building is named after the deepest directory that currently
        holds all of its files.  The 1972 hello-world file therefore stands in
        ``testdata`` rather than in a ``pkg`` district that only fills out
        decades later.
        """
        directories: list[set[str]] = [set() for _ in self.buildings]
        for path in self.files:
            directories[self.building_for(path)].add(parent_dir(path))

        raw: list[str] = []
        common_paths: list[str | None] = []
        for b, building in enumerate(self.buildings):
            if building.path is None:
                common_paths.append(None)
                raw.append("suburbs")
            elif building.path == ".":
                common_paths.append(".")
                raw.append("root")
            else:
                common = (
                    common_directory(directories[b])
                    if directories[b]
                    else building.path
                )
                common_paths.append(common)
                raw.append("root" if common == "." else common.rsplit("/", 1)[-1])

        totals = Counter(raw)
        used: set[str] = set()
        labels: list[str] = []
        for label, common in zip(raw, common_paths):
            if totals[label] > 1 and common not in (None, "."):
                label = common
            label = clean_name(label)
            candidate = label
            suffix = 2
            while candidate in used:
                candidate = f"{label}~{suffix}"
                suffix += 1
            used.add(candidate)
            labels.append(candidate)
        return labels

    def apply(self, status: str, path: str) -> tuple[int, str, int] | None:
        """Apply one name-status entry.  Returns (building, kind, path hash)."""
        b = self.building_for(path)
        code = status[:1]
        if code == "D":
            if path in self.files:
                self.files.remove(path)
                self.counts[b] -= 1
                return b, "del", zlib.crc32(path.encode("utf-8", "replace"))
            return None
        if path in self.files:
            return b, "mod", zlib.crc32(path.encode("utf-8", "replace"))
        self.files.add(path)
        self.counts[b] += 1
        return b, "add", zlib.crc32(path.encode("utf-8", "replace"))


# ---------------------------------------------------------------------------
# replay


def commit_schedule(total: int, frames: int) -> list[int]:
    """Spread commits over frames, easing in so the early history is visible."""
    if total <= 0:
        return [0] * frames
    result = []
    for i in range(1, frames + 1):
        if i == frames:
            count = total
        else:
            count = (total * i * i) // (frames * frames)
            count = max(1, min(total, count))
        result.append(count)
    return result


def simulate(
    commits: list[Commit],
    city: City,
    frame_count: int,
    collect_events: bool,
) -> tuple[list[Frame], int]:
    schedule = commit_schedule(len(commits), frame_count)
    author_counts: Counter[str] = Counter()
    frames: list[Frame] = []
    previous = 0
    for commit_index in schedule:
        events: dict[int, tuple[list, list, list]] = {}
        for idx in range(previous, commit_index):
            commit = commits[idx]
            author_counts[commit.author] += 1
            for status, path in commit.changes:
                applied = city.apply(status, path)
                if applied is None or not collect_events:
                    continue
                b, kind, path_hash = applied
                if b not in events:
                    events[b] = ([], [], [])
                bucket = {"add": 0, "mod": 1, "del": 2}[kind]
                # A bounded sample is plenty for lighting windows; huge
                # imports must not make a frame expensive to draw.
                if len(events[b][bucket]) < 96:
                    events[b][bucket].append((commit.author, path_hash))
        previous = commit_index
        top = sorted(author_counts.items(), key=lambda kv: (-kv[1], kv[0]))[
            :AUTHOR_LIMIT
        ]
        frames.append(
            Frame(commit_index, city.counts.copy(), events, top, city.current_labels())
        )
    return frames, previous


def required_scale_units(
    frames: list[Frame], max_floors: int = MAX_FLOORS
) -> list[int]:
    max_floors = max(1, max_floors)
    result = []
    for frame in frames:
        tallest = max(frame.counts, default=0)
        units = max(4, (4 * tallest + max_floors - 1) // max_floors)
        result.append(units)
    return result


def camera_scales(
    frames: list[Frame], max_floors: int = MAX_FLOORS
) -> list[int]:
    """Non-decreasing integer quarter-file scales with <=25% growth per frame.

    A backward pass makes the camera start pulling back just in time for
    large imports, so the 25% limit never has to be violated.
    """
    required = required_scale_units(frames, max_floors)
    if not required:
        return [4]
    scales = [0] * len(required)
    scales[-1] = required[-1]
    for i in range(len(required) - 2, -1, -1):
        scales[i] = max(required[i], (4 * scales[i + 1] + 4) // 5)
    for i in range(1, len(scales)):
        if scales[i] < scales[i - 1]:
            scales[i] = scales[i - 1]
        cap = (5 * scales[i - 1]) // 4
        if scales[i] > cap:
            scales[i] = cap
    return scales


def scale_string(units: int) -> str:
    # Quarter-file units: exactly representable as floats, so a reader that
    # computes ceil(files / scale) gets the same answer as our integer math.
    if units % 4 == 0:
        return str(units // 4)
    return f"{units / 4:.2f}".rstrip("0").rstrip(".")


def floors_for(files: int, units: int) -> int:
    return (files * 4 + units - 1) // units


# ---------------------------------------------------------------------------
# plain output


def print_plain(
    commits: list[Commit],
    city: City,
    frames: list[Frame],
    scales: list[int],
    total_files: int,
) -> None:
    out: list[str] = []
    total = len(commits)
    for number, (frame, units) in enumerate(zip(frames, scales), 1):
        idx = frame.commit_index
        if idx:
            commit = commits[idx - 1]
            date = commit.date.date().isoformat()
            short = commit.short
        else:
            date = "-"
            short = "-"
        out.append(f"FRAME {number} COMMIT {idx}/{total} {date} {short}")
        out.append(f"SCALE {scale_string(units)}")
        for b, files in enumerate(frame.counts):
            if files > 0:
                out.append(
                    f"BUILDING {frame.labels[b]}\t{files}\t{floors_for(files, units)}"
                )
        for name, count in frame.top_authors:
            out.append(f"AUTHOR {name}\t{count}")
        out.append("")

    counts: Counter[str] = Counter()
    for commit in commits:
        counts[commit.author] += 1
    out.append("SUMMARY")
    for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        out.append(f"AUTHOR {name}\t{count}")
    out.append(f"TOTAL files={total_files} commits={total}")
    sys.stdout.write("\n".join(out) + "\n")


# ---------------------------------------------------------------------------
# terminal renderer


FONT = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
    "-": ("000", "000", "111", "000", "000"),
}

PALETTE = [
    "#ff5555",
    "#50fa7b",
    "#f1fa8c",
    "#8be9fd",
    "#ff79c6",
    "#bd93f9",
    "#ffb86c",
    "#69ff94",
    "#ff6e6e",
    "#7aa2f7",
    "#e0af68",
    "#9ece6a",
    "#7dcfff",
    "#bb9af7",
    "#ff9e64",
    "#73daca",
]


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def mix(a: tuple[float, float, float], b: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def approach(rgb: tuple[float, float, float], target: tuple[float, float, float], limit: float) -> tuple[float, float, float]:
    """Move towards target by at most limit per channel."""
    return tuple(
        channel + max(-limit, min(limit, goal - channel))
        for channel, goal in zip(rgb, target)
    )  # type: ignore[return-value]


def author_colours(commits: list[Commit]) -> dict[str, str]:
    order: dict[str, int] = {}
    for commit in commits:
        if commit.author not in order:
            order[commit.author] = len(order)
    colours: dict[str, str] = {}
    for name, idx in order.items():
        if idx < len(PALETTE):
            colours[name] = PALETTE[idx]
        else:
            hue = (idx * 0.618033988749895) % 1.0
            r, g, b = colorsys.hls_to_rgb(hue, 0.62, 0.68)
            colours[name] = rgb_to_hex((r * 255, g * 255, b * 255))
    return colours


def sky_colours(hour: float) -> tuple[tuple[float, float, float], tuple[float, float, float], float]:
    night_top = (3, 5, 18)
    night_bottom = (12, 16, 40)
    day_top = (35, 135, 215)
    day_bottom = (175, 220, 240)
    if hour < 5 or hour >= 21:
        return night_top, night_bottom, 1.0
    if hour < 8:
        t = (hour - 5) / 3
        top = mix(night_top, day_top, t)
        dawn = (245, 145, 90)
        bottom = mix(dawn, day_bottom, t)
        return top, bottom, 1.0 - t
    if hour < 17:
        return day_top, day_bottom, 0.0
    t = (hour - 17) / 4
    top = mix(day_top, night_top, t)
    dusk = (245, 130, 75)
    bottom = mix(dusk, night_bottom, t)
    return top, bottom, t


class Renderer:
    def __init__(
        self,
        console: Console,
        commits: list[Commit],
        city: City,
        frames: list[Frame],
        scales: list[int],
        fps: int,
        total_files: int,
    ) -> None:
        self.console = console
        self.commits = commits
        self.city = city
        self.frames = frames
        self.scales = scales
        self.fps = fps
        self.total_files = total_files
        self.colours = author_colours(commits)
        self.colour_rgb = {name: hex_to_rgb(c) for name, c in self.colours.items()}
        self.style_cache: dict[tuple, Style] = {}
        self.window_states: list[list[dict]] = [[] for _ in city.buildings]
        self.previous_counts = city.initial_counts.copy()
        self.construction_until = [-1] * len(city.buildings)
        self.demolition_until = [-1] * len(city.buildings)
        self.last_floors = [0] * len(city.buildings)
        self.display_widths: dict[int, int] = {}
        self.last_positions: dict[int, tuple[int, int]] = {}
        self.stars = self._make_stars()
        self.fade_frames = max(4, round(fps * 1.6))
        self.construction_frames = max(8, round(fps * 1.8))
        self.demolition_frames = max(6, round(fps * 1.1))
        # Terminal-only camera state.  The plain-mode scale is a good base;
        # smaller terminals pull back a little further so roofs stay visible.
        self.view_rows: int | None = None
        self.view_scales: list[int] = scales
        self.zoom_units = scales[0] if scales else 4
        self.sky_hours, self.sky_top, self.sky_bottom, self.sky_night = self._make_sky()

    def _make_stars(self) -> list[tuple[int, int, int]]:
        rng = random.Random(19720718)
        return [
            (rng.randrange(400), rng.randrange(1, 28), rng.randrange(12))
            for _ in range(900)
        ]

    def style(self, fg: str | None = None, bg: str | None = None, bold: bool = False, dim: bool = False) -> Style:
        key = (fg, bg, bold, dim)
        style = self.style_cache.get(key)
        if style is None:
            style = Style(color=fg, bgcolor=bg, bold=bold, dim=dim)
            self.style_cache[key] = style
        return style

    def target_width(self, files: int) -> int:
        return max(4, min(14, 4 + int(math.sqrt(max(1, files)) * 0.9)))

    def layout(
        self, counts: list[int], cols: int, labels: list[str]
    ) -> tuple[list[int], list[int], list[int]]:
        standing = [i for i, files in enumerate(counts) if files > 0]
        if not standing:
            return [], [], []
        count = len(standing)
        # Always leave a little sky between neighbours; only give up the gap
        # when a repository has more buildings than the terminal can show.
        gap = 2 if count * 8 <= cols else 1
        min_width = 3 if count * 4 <= cols else 2
        desired = []
        label_min: list[int] = []
        for b in standing:
            target = self.target_width(counts[b])
            current = self.display_widths.get(b, target)
            if current < target:
                current = min(target, current + 1)
            elif current > target:
                current = max(target, current - 1)
            self.display_widths[b] = current
            label = labels[b] if b < len(labels) else ""
            desired.append(max(min_width, current, min(len(label) + 2, 12)))
            label_min.append(max(min_width, min(len(label) + 1, 12)))

        widths = desired[:]
        available = cols - gap * (count - 1)
        # First take space from buildings whose label does not need it, so
        # names such as runtime and fixedbugs stay readable.
        while sum(widths) > available:
            candidates = [
                i for i, width in enumerate(widths) if width > label_min[i]
            ]
            if not candidates:
                break
            widest = max(candidates, key=lambda i: widths[i])
            widths[widest] -= 1
        while sum(widths) > available:
            candidates = [i for i, width in enumerate(widths) if width > min_width]
            if not candidates:
                break
            widest = max(candidates, key=lambda i: widths[i])
            widths[widest] -= 1
        if sum(widths) > available:
            gap = 0
            available = cols
            while sum(widths) > available:
                candidates = [i for i, width in enumerate(widths) if width > 1]
                if not candidates:
                    break
                widest = max(candidates, key=lambda i: widths[i])
                widths[widest] -= 1

        total_width = sum(widths) + gap * (count - 1)
        x = max(0, (cols - total_width) // 2)
        positions = []
        for width in widths:
            positions.append(x)
            x += width + gap
        return standing, positions, widths

    def update_windows(self, frame_index: int, events: dict[int, tuple[list, list, list]]) -> None:
        for b, state in enumerate(self.window_states):
            if state:
                self.window_states[b] = [s for s in state if s["expiry"] > frame_index]
        for b, (added, modified, deleted) in events.items():
            state = self.window_states[b]
            for author, path_hash in sample_events(modified, 12):
                state.append(
                    {
                        "hash": path_hash,
                        "author": author,
                        "kind": "mod",
                        "expiry": frame_index + self.fade_frames,
                        "born": frame_index,
                    }
                )
            for author, path_hash in sample_events(added, 8):
                state.append(
                    {
                        "hash": path_hash,
                        "author": author,
                        "kind": "add",
                        "expiry": frame_index + self.fade_frames + self.fps // 2,
                        "born": frame_index,
                    }
                )
            for author, path_hash in sample_events(deleted, 8):
                state.append(
                    {
                        "hash": path_hash,
                        "author": author,
                        "kind": "del",
                        "expiry": frame_index + max(3, self.fps // 2),
                        "born": frame_index,
                    }
                )
            if len(state) > 250:
                del state[:-250]

    def _make_sky(self) -> tuple[list[float], list[tuple[float, float, float]], list[tuple[float, float, float]], list[float]]:
        """Pre-smooth the sky so commits hours apart do not cause flashing."""
        targets: list[float] = []
        for frame in self.frames:
            if frame.commit_index:
                commit = self.commits[frame.commit_index - 1]
                targets.append(
                    commit.date.hour
                    + commit.date.minute / 60
                    + commit.date.second / 3600
                )
            else:
                targets.append(12.0)
        if not targets:
            targets = [12.0]

        hours: list[float] = []
        current = targets[0]
        for target in targets:
            # Circular interpolation: 23:00 -> 01:00 moves forward two hours.
            delta = (target - current + 12.0) % 24.0 - 12.0
            current = (current + max(-0.5, min(0.5, delta * 0.22))) % 24.0
            hours.append(current)

        top, bottom, night = sky_colours(hours[0])
        tops: list[tuple[float, float, float]] = []
        bottoms: list[tuple[float, float, float]] = []
        nights: list[float] = []
        for hour in hours:
            target_top, target_bottom, target_night = sky_colours(hour)
            top = approach(top, target_top, 3.0)
            bottom = approach(bottom, target_bottom, 3.0)
            night += max(-0.04, min(0.04, target_night - night))
            tops.append(top)
            bottoms.append(bottom)
            nights.append(night)
        return hours, tops, bottoms, nights

    def draw_sky(
        self,
        grid: list[list[tuple[str, Style]]],
        frame_index: int,
        cols: int,
        street_y: int,
        sky_rows: int,
    ) -> list[str]:
        top = self.sky_top[frame_index]
        bottom = self.sky_bottom[frame_index]
        night = self.sky_night[frame_index]
        hour = self.sky_hours[frame_index]
        bg_rows: list[str] = []
        for y in range(street_y):
            t = y / max(1, street_y - 1)
            bg_rows.append(rgb_to_hex(mix(top, bottom, t)))
        for y in range(street_y):
            style = self.style(bg=bg_rows[y])
            row = grid[y]
            for x in range(cols):
                row[x] = (" ", style)
        # Stars.
        if night > 0.08:
            for sx, sy, phase in self.stars:
                if sx >= cols or sy >= sky_rows or sy >= street_y:
                    continue
                strength = night * (0.45 + 0.55 * ((phase % 5) / 4))
                if strength < 0.18:
                    continue
                star = mix((120, 130, 160), (235, 240, 255), min(1.0, strength))
                grid[sy][sx] = (
                    "*" if phase % 7 == 0 else "·",
                    self.style(rgb_to_hex(star), bg_rows[sy], dim=strength < 0.5),
                )
        # Sun or moon.
        if 5.0 <= hour <= 19.0:
            t = (hour - 5.0) / 14.0
            x = int(t * (cols - 8)) + 4
            y = sky_rows - 2 - int(math.sin(t * math.pi) * max(1, sky_rows - 3))
            if 0 <= x < cols and 0 <= y < street_y:
                grid[y][x] = ("☼", self.style("#fff2a8", bg_rows[y], bold=True))
        else:
            t = ((hour - 19.0) % 24) / 10.0
            x = int(t * (cols - 8)) + 4
            y = max(1, sky_rows - 3)
            if 0 <= x < cols and 0 <= y < street_y:
                grid[y][x] = ("☾", self.style("#e6ecff", bg_rows[y], bold=True))
        return bg_rows

    def draw_building(
        self,
        grid: list[list[tuple[str, Style]]],
        b: int,
        x: int,
        width: int,
        floors: int,
        street_y: int,
        frame_index: int,
        bg_rows: list[str],
    ) -> None:
        if floors <= 0 or width <= 0:
            return
        name = self.city.buildings[b].name
        district = name.split("/")[0]
        wall_bg = {
            "src": "#222b3d",
            "test": "#332a31",
            "doc": "#28332c",
            "misc": "#302b3a",
        }.get(district, "#292d38")
        wall_fg = {
            "src": "#52627a",
            "test": "#765867",
            "doc": "#56705d",
            "misc": "#665b7a",
        }.get(district, "#5b616e")
        roof_fg = {
            "src": "#8296b3",
            "test": "#a37c8c",
            "doc": "#819b87",
            "misc": "#9386ab",
        }.get(district, "#878d99")
        inner = max(0, width - 2)
        lit: dict[tuple[int, int], tuple[str, str, float, str, int, int]] = {}
        if inner and floors:
            cells = floors * inner
            for state in self.window_states[b]:
                cell = state["hash"] % cells
                floor, col = divmod(cell, inner)
                age = frame_index - state["born"]
                life = max(1, state["expiry"] - state["born"])
                remaining = max(0.0, (state["expiry"] - frame_index) / life)
                lit[(floor, col)] = (
                    state["kind"],
                    state["author"],
                    remaining,
                    "blink" if age < 2 else "",
                    state["born"],
                    state["hash"],
                )
            # A commit may touch hundreds of files, but a building should
            # still read as a wall with some lit windows, not a colour block.
            per_floor = max(1, (inner + 1) // 2)
            by_floor: dict[int, list[tuple[tuple[int, int], tuple]]] = {}
            for cell_key, value in lit.items():
                by_floor.setdefault(cell_key[0], []).append((cell_key, value))
            if any(len(items) > per_floor for items in by_floor.values()):
                lit = {}
                for items in by_floor.values():
                    items.sort(key=lambda item: (item[1][4], item[1][5]))
                    for cell_key, value in items[-per_floor:]:
                        lit[cell_key] = value
            max_lit = max(2, cells // 3)
            if len(lit) > max_lit:
                newest = sorted(lit.items(), key=lambda item: (item[1][4], item[1][5]))
                lit = dict(newest[-max_lit:])
        for floor in range(floors):
            y = street_y - 1 - floor
            if y < 0:
                continue
            for cx in range(width):
                if cx == 0 or cx == width - 1 or inner == 0:
                    grid[y][x + cx] = ("│", self.style(wall_fg, wall_bg))
                    continue
                col = cx - 1
                window = lit.get((floor, col))
                if window is None:
                    grid[y][x + cx] = ("·", self.style("#39404d", wall_bg))
                    continue
                kind, author, remaining, blink, _born, _path_hash = window
                author_rgb = self.colour_rgb.get(author, (200, 200, 200))
                wall_rgb = hex_to_rgb(wall_bg)
                faded = mix(wall_rgb, author_rgb, max(0.18, remaining))
                colour = rgb_to_hex(faded)
                if kind == "add":
                    char = "✦" if blink else "▣"
                    new_rgb = mix(author_rgb, (255, 255, 255), 0.35)
                    colour = rgb_to_hex(mix(wall_rgb, new_rgb, max(0.18, remaining)))
                elif kind == "del":
                    char = "×"
                    colour = rgb_to_hex(mix(wall_rgb, (255, 80, 80), max(0.2, remaining)))
                else:
                    char = "■"
                grid[y][x + cx] = (char, self.style(colour, wall_bg, bold=kind == "add"))
        roof_y = street_y - floors - 1
        if roof_y >= 0:
            bg = bg_rows[roof_y] if roof_y < len(bg_rows) else "#000000"
            for cx in range(width):
                # A lower-half block sits on the top floor like a roof slab;
                # an upper-half block looks like a line floating in the sky.
                grid[roof_y][x + cx] = ("▄", self.style(roof_fg, bg))

    def draw_construction(
        self,
        grid: list[list[tuple[str, Style]]],
        b: int,
        x: int,
        width: int,
        floors: int,
        street_y: int,
        frame_index: int,
        bg_rows: list[str],
    ) -> None:
        remaining = self.construction_until[b] - frame_index
        progress = 1.0 - remaining / max(1, self.construction_frames)
        progress = max(0.05, min(1.0, progress))
        built = max(1, math.ceil(floors * progress))
        self.draw_building(grid, b, x, width, built, street_y, frame_index, bg_rows)
        scaffold = self.style("#c8ad66", "#3a3526", bold=True)
        top = street_y - built
        for y in range(max(0, top), street_y):
            if 0 <= x < len(grid[y]):
                grid[y][x] = ("▒", scaffold)
            if 0 <= x + width - 1 < len(grid[y]):
                grid[y][x + width - 1] = ("▒", scaffold)
        for y in range(max(0, top + 1), street_y, 3):
            for cx in range(width):
                if 0 <= x + cx < len(grid[y]):
                    grid[y][x + cx] = ("═", scaffold)
        crane_top = street_y - floors - 4
        if crane_top >= 0:
            arm_y = crane_top
            bg = bg_rows[arm_y] if arm_y < len(bg_rows) else "#000000"
            crane_style = self.style("#ffd75f", bg, bold=True)
            mast_x = x + max(0, width // 2)
            # The mast runs down to the street so the crane is attached to
            # the site, and the arm never reaches over a neighbouring roof.
            if 0 <= mast_x < len(grid[0]):
                for y in range(arm_y, street_y):
                    if 0 <= y < len(grid):
                        grid[y][mast_x] = ("│", crane_style)
            for cx in range(x, x + width):
                if 0 <= cx < len(grid[arm_y]):
                    grid[arm_y][cx] = ("─", crane_style)
            if 0 <= x + width - 1 < len(grid[arm_y]):
                grid[arm_y][x + width - 1] = ("╮", crane_style)
            hook_x = x + (frame_index // 2) % max(1, width)
            if arm_y + 1 < street_y and 0 <= hook_x < len(grid[0]):
                grid[arm_y + 1][hook_x] = ("╥", crane_style)
                for y in range(arm_y + 2, min(street_y, arm_y + 5)):
                    if 0 <= hook_x < len(grid[y]):
                        grid[y][hook_x] = ("╎", crane_style)
            if 0 <= mast_x < len(grid[arm_y]):
                grid[arm_y][mast_x] = ("▲", self.style("#ff5555", bg, bold=True))

    def draw_demolition(
        self,
        grid: list[list[tuple[str, Style]]],
        b: int,
        x: int,
        width: int,
        street_y: int,
        frame_index: int,
        bg_rows: list[str],
    ) -> None:
        remaining_frames = self.demolition_until[b] - frame_index
        progress = 1.0 - remaining_frames / max(1, self.demolition_frames)
        floors = max(0, math.ceil(self.last_floors[b] * (1.0 - progress)))
        wall_bg = "#292d38"
        for floor in range(floors):
            y = street_y - 1 - floor
            if y < 0:
                continue
            for cx in range(width):
                r = (cx * 7 + floor * 13 + frame_index * 3) % 11
                char = "▓" if r < 4 else ("▒" if r < 7 else ("░" if r < 9 else "·"))
                grid[y][x + cx] = (char, self.style("#6d6258", wall_bg, dim=r > 8))
        dust_y = street_y - floors - 1
        if dust_y >= 0:
            for k in range(min(4, int(progress * 6) + 1)):
                dx = x + (frame_index * 3 + k * 5) % max(1, width)
                if 0 <= dx < len(grid[dust_y]):
                    grid[dust_y][dx] = ("░", self.style("#8a7d6b", bg_rows[dust_y], dim=True))

    def draw_date(self, grid: list[list[tuple[str, Style]]], date_text: str, time_text: str, scale_text: str, bg_rows: list[str], cols: int) -> None:
        x0 = 1
        for row in range(5):
            y = row
            if y >= len(grid):
                break
            bg = bg_rows[y] if y < len(bg_rows) else "#000000"
            style = self.style("#fff4c2", bg, bold=True)
            for i, char in enumerate(date_text):
                glyph = FONT.get(char)
                if glyph is None:
                    continue
                for col in range(3):
                    if glyph[row][col] == "1":
                        x = x0 + i * 4 + col
                        if x < cols:
                            grid[y][x] = ("█", style)
        if len(grid) > 5:
            self.draw_text(grid, 1, 5, time_text, "#f4e9c8", bg_rows[5] if len(bg_rows) > 5 else "#000000", cols)
        if len(grid) > 6:
            self.draw_text(grid, 1, 6, scale_text, "#e8f2ff", bg_rows[6] if len(bg_rows) > 6 else "#000000", cols, bold=True)

    def draw_text(self, grid, x, y, text, fg, bg, cols, bold=False, dim=False):
        if y < 0 or y >= len(grid):
            return
        style = self.style(fg, bg, bold=bold, dim=dim)
        for char in text:
            if 0 <= x < cols:
                grid[y][x] = (char, style)
            x += 1

    def draw_billboard(self, grid, frame: Frame, current_author: str | None, bg_rows: list[str], cols: int, sky_rows: int) -> None:
        authors = frame.top_authors
        if not authors:
            return
        per_col = 5 if sky_rows >= 8 else max(1, sky_rows - 3)
        columns = 2 if cols >= 100 else (2 if cols >= 70 else 1)
        if columns == 1:
            per_col = min(per_col, 5)
        shown = authors[: per_col * columns]
        width = min(60, cols - 44) if cols >= 70 else max(22, cols // 2)
        width = max(22, width)
        x0 = cols - width - 1
        if x0 < 42:
            x0 = max(0, cols - width - 1)
        height = per_col + 3
        panel_bg = "#0b1020"
        border = self.style("#4a5570", panel_bg)
        for y in range(height):
            if y >= len(grid):
                break
            for x in range(width):
                if 0 <= x0 + x < cols:
                    grid[y][x0 + x] = (" ", self.style(bg=panel_bg))
        for x in range(width):
            if x0 + x < cols:
                grid[0][x0 + x] = ("─", border)
                if height - 1 < len(grid):
                    grid[height - 1][x0 + x] = ("─", border)
        for y in range(height):
            if y < len(grid) and x0 < cols:
                grid[y][x0] = ("│", border)
                if x0 + width - 1 < cols:
                    grid[y][x0 + width - 1] = ("│", border)
        if x0 < cols:
            grid[0][x0] = ("┌", border)
            if x0 + width - 1 < cols:
                grid[0][x0 + width - 1] = ("┐", border)
        if height - 1 < len(grid):
            grid[height - 1][x0] = ("└", border)
            if x0 + width - 1 < cols:
                grid[height - 1][x0 + width - 1] = ("┘", border)
        title = "BUILDERS"
        self.draw_text(grid, x0 + max(1, (width - len(title)) // 2), 1, title, "#ffd75f", panel_bg, cols, bold=True)
        inner = width - 2
        col_width = inner // columns
        for idx, (name, count) in enumerate(shown):
            col = idx // per_col
            row = idx % per_col
            ex = x0 + 1 + col * col_width
            ey = 2 + row
            if ey >= height - 1 or ey >= len(grid):
                continue
            is_current = name == current_author
            bg = "#2b2b46" if is_current else panel_bg
            for cx in range(col_width):
                if ex + cx < cols:
                    grid[ey][ex + cx] = (" ", self.style(bg=bg))
            colour = self.colours.get(name, "#ffffff")
            marker = "▶" if is_current else "■"
            count_text = str(count)
            name_width = max(1, col_width - len(count_text) - 5)
            display_name = name.replace("\t", " ").replace("\r", " ").replace("\n", " ")
            shown_name = display_name if len(display_name) <= name_width else display_name[: max(1, name_width - 1)] + "…"
            self.draw_text(grid, ex, ey, marker, colour, bg, cols, bold=is_current)
            self.draw_text(grid, ex + 2, ey, shown_name, colour, bg, cols, bold=is_current)
            self.draw_text(grid, ex + col_width - len(count_text) - 1, ey, count_text, "#e8ecff", bg, cols)

    def draw_ticker(self, grid, frame: Frame, cols: int, rows: int, banner: bool = False) -> None:
        y = rows - 1
        bg = "#07070d"
        for x in range(cols):
            grid[y][x] = (" ", self.style(bg=bg))
        if banner:
            text = (
                f"REPLAY COMPLETE   {len(self.commits):,} commits   "
                f"{self.total_files:,} files"
            )
            self.draw_text(
                grid,
                max(1, (cols - len(text)) // 2),
                y,
                text,
                "#ffd75f",
                bg,
                cols,
                bold=True,
            )
            return
        idx = frame.commit_index
        if idx:
            commit = self.commits[idx - 1]
            right = f"{idx}/{len(self.commits)}"
            self.draw_text(grid, cols - len(right) - 1, y, right, "#7f8aa3", bg, cols)
            x = 1
            self.draw_text(grid, x, y, commit.short, "#f1fa8c", bg, cols, bold=True)
            x += len(commit.short) + 1
            colour = self.colours.get(commit.author, "#ffffff")
            author_text = commit.author.replace("\t", " ").replace("\r", " ").replace("\n", " ")
            self.draw_text(grid, x, y, author_text, colour, bg, cols, bold=True)
            x += len(author_text)
            self.draw_text(grid, x, y, ": ", "#a9b1c3", bg, cols)
            x += 2
            available = cols - x - len(right) - 2
            if available > 0:
                subject = commit.subject.replace("\t", " ").replace("\r", " ").replace("\n", " ")
                if len(subject) > available:
                    subject = subject[: max(0, available - 1)] + "…"
                self.draw_text(grid, x, y, subject, "#d7dce8", bg, cols)
        else:
            self.draw_text(grid, 1, y, "no commits in range", "#a9b1c3", bg, cols)

    def dim_style(self, style: Style) -> Style:
        key = ("__dim__", style)
        cached = self.style_cache.get(key)
        if cached is None:
            cached = Style(
                color=style.color,
                bgcolor=style.bgcolor,
                bold=style.bold,
                dim=True,
            )
            self.style_cache[key] = cached
        return cached

    def draw_summary(self, grid, cols: int, rows: int) -> None:
        # Dim the final city so the summary is unmistakably the focus.
        for y, row in enumerate(grid):
            if y == rows - 1:
                continue
            for x, (char, style) in enumerate(row):
                row[x] = (char, self.dim_style(style))

        counts: Counter[str] = Counter()
        for commit in self.commits:
            counts[commit.author] += 1
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        lines = [
            ("REPLAY COMPLETE", "#ffd75f", True),
            (f"{len(self.commits):,} commits   {self.total_files:,} files", "#e8ecff", False),
        ]
        if self.commits:
            first = self.commits[0].date.date().isoformat()
            last = self.commits[-1].date.date().isoformat()
            lines.append((f"{first}  ->  {last}", "#a9b8d8", False))
        lines.append(("", "#ffffff", False))
        lines.append(("top builders", "#a9b8d8", False))
        for name, count in top:
            display_name = clean_name(name)
            lines.append((f"{display_name}  {count}", self.colours.get(name, "#ffffff"), False))
        width = min(cols - 4, max(48, max(len(line[0]) for line in lines) + 6))
        height = len(lines) + 4
        x0 = max(0, (cols - width) // 2)
        y0 = max(0, (rows - height) // 2)
        panel_bg = "#0b1020"
        border = self.style("#ffd75f", panel_bg, bold=True)
        for y in range(y0, min(rows, y0 + height)):
            for x in range(x0, min(cols, x0 + width)):
                grid[y][x] = (" ", self.style(bg=panel_bg))
        for x in range(x0, min(cols, x0 + width)):
            grid[y0][x] = ("─", border)
            if y0 + height - 1 < rows:
                grid[y0 + height - 1][x] = ("─", border)
        for y in range(y0, min(rows, y0 + height)):
            grid[y][x0] = ("│", border)
            if x0 + width - 1 < cols:
                grid[y][x0 + width - 1] = ("│", border)
        if x0 < cols and y0 < rows:
            grid[y0][x0] = ("┌", border)
            if x0 + width - 1 < cols:
                grid[y0][x0 + width - 1] = ("┐", border)
        if y0 + height - 1 < rows:
            grid[y0 + height - 1][x0] = ("└", border)
            if x0 + width - 1 < cols:
                grid[y0 + height - 1][x0 + width - 1] = ("┘", border)
        for row, (text, colour, bold) in enumerate(lines):
            self.draw_text(grid, x0 + 3, y0 + 2 + row, text, colour, panel_bg, cols, bold=bold)

    def render(self, frame_index: int, summary: bool = False) -> Text:
        size = self.console.size
        cols = max(20, size.width)
        rows = max(10, size.height)
        frame = self.frames[frame_index]
        if self.view_rows != rows:
            self.view_rows = rows
            self.view_scales = camera_scales(self.frames, max(6, rows - 12))
            self.zoom_units = max(
                self.zoom_units,
                self.scales[frame_index],
                self.view_scales[frame_index],
            )
        units = max(
            self.scales[frame_index],
            self.view_scales[frame_index],
            self.zoom_units,
        )
        self.zoom_units = units
        street_y = rows - 3
        sky_rows = max(7, rows // 3)
        sky_rows = min(sky_rows, street_y)
        grid: list[list[tuple[str, Style]]] = [
            [(" ", self.style()) for _ in range(cols)] for _ in range(rows)
        ]
        bg_rows = self.draw_sky(grid, frame_index, cols, street_y, sky_rows)

        # Building lifecycle transitions.
        for b, files in enumerate(frame.counts):
            before = self.previous_counts[b]
            if before == 0 and files > 0:
                self.construction_until[b] = frame_index + self.construction_frames
                self.demolition_until[b] = -1
            elif before > 0 and files == 0:
                self.demolition_until[b] = frame_index + self.demolition_frames
            if files > 0:
                self.last_floors[b] = floors_for(files, units)
        self.previous_counts = frame.counts.copy()
        self.update_windows(frame_index, frame.events)

        standing, positions, widths = self.layout(frame.counts, cols, frame.labels)
        width_by_building = dict(zip(standing, widths))
        for b, x, width in zip(standing, positions, widths):
            files = frame.counts[b]
            floors = floors_for(files, units)
            self.last_positions[b] = (x, width)
            if frame_index < self.construction_until[b]:
                self.draw_construction(grid, b, x, width, floors, street_y, frame_index, bg_rows)
            else:
                self.draw_building(grid, b, x, width, floors, street_y, frame_index, bg_rows)
        # Demolition animations for buildings that have just disappeared.
        for b in range(len(self.city.buildings)):
            if frame.counts[b] == 0 and frame_index < self.demolition_until[b]:
                if b not in self.display_widths:
                    self.display_widths[b] = self.target_width(1)
                width = width_by_building.get(b, self.display_widths[b])
                x, width = self.last_positions.get(b, (max(0, (cols - width) // 2), width))
                width = max(1, min(width, cols))
                x = max(0, min(x, cols - width))
                self.draw_demolition(grid, b, x, width, street_y, frame_index, bg_rows)

        # Street and labels.  Every label is centred on its own building's
        # centre line and clipped to the space between neighbouring centres,
        # so one row is enough and there is no stagger to decode.
        street_bg = "#14141c"
        ground_bg = "#0b0b11"
        for x in range(cols):
            grid[street_y][x] = (" ", self.style(bg=street_bg))
            if street_y + 1 < rows:
                grid[street_y + 1][x] = ("▔", self.style("#3c3c48", ground_bg))
        centres = [x + width // 2 for x, width in zip(positions, widths)]
        labels = [frame.labels[b] for b in standing]
        one_row = sum(len(label) for label in labels) + max(0, len(labels) - 1) <= cols
        if one_row:
            for index, (b, x, width) in enumerate(zip(standing, positions, widths)):
                label = frame.labels[b]
                if index == 0:
                    left = 0
                else:
                    left = (centres[index - 1] + centres[index]) // 2 + 1
                if index == len(standing) - 1:
                    right = cols
                else:
                    # Leave one ground column between neighbouring label slots.
                    right = (centres[index] + centres[index + 1]) // 2
                room = max(1, right - left)
                if len(label) > room:
                    label = label[: max(1, room - 1)] + "…" if room > 1 else label[:1]
                centre = centres[index]
                lx = centre - len(label) // 2
                lx = max(left, min(lx, right - len(label)))
                self.draw_text(grid, lx, street_y + 1, label, "#c8c8d4", ground_bg, cols)
        else:
            # Narrow terminals get a second label row.  Labels are still
            # centred on their own building; the greedy row choice only
            # decides which of the two rows has room for the whole name.
            row_ends = [-1, -1]
            placements: list[tuple[int, int, str]] = []
            for index, (b, _x, _width) in enumerate(
                zip(standing, positions, widths)
            ):
                label = frame.labels[b]
                centre = centres[index]
                start = centre - len(label) // 2
                placed = False
                for row in (0, 1):
                    if (
                        start > row_ends[row]
                        and start >= 0
                        and start + len(label) <= cols
                    ):
                        placements.append((row, start, label))
                        row_ends[row] = start + len(label)
                        placed = True
                        break
                if placed:
                    continue
                best: tuple[int, int, int, int] | None = None
                for row in (0, 1):
                    left = max(0, row_ends[row] + 1, centre - 6)
                    right = min(cols, centre + 7)
                    room = right - left
                    if room > 0 and (best is None or room > best[0]):
                        best = (room, row, left, right)
                if best is None:
                    continue
                room, row, left, right = best
                text = label
                if len(text) > room:
                    text = text[: max(1, room - 1)] + "…" if room > 1 else text[:1]
                start = max(left, min(centre - len(text) // 2, right - len(text)))
                placements.append((row, start, text))
                row_ends[row] = start + len(text)
            for row, start, label in placements:
                y = street_y + row
                bg = street_bg if row == 0 else ground_bg
                self.draw_text(grid, start, y, label, "#c8c8d4", bg, cols)
        if frame.commit_index:
            commit = self.commits[frame.commit_index - 1]
            date_text = commit.date.date().isoformat()
            tz = commit.date.strftime("%z")
            tz = f"UTC{tz[:3]}:{tz[3:]}" if tz else ""
            time_text = f"{commit.date.strftime('%H:%M')} {tz}".strip()
            scale_text = f"1 floor = {scale_string(units)} files   commit {frame.commit_index}/{len(self.commits)}"
            self.draw_date(grid, date_text, time_text, scale_text, bg_rows, cols)
            self.draw_billboard(grid, frame, commit.author, bg_rows, cols, sky_rows)
        else:
            self.draw_date(grid, "----/--/--", "", f"1 floor = {scale_string(units)} files", bg_rows, cols)
        self.draw_ticker(grid, frame, cols, rows, banner=summary)
        if summary:
            self.draw_summary(grid, cols, rows)

        text = Text(no_wrap=True, overflow="crop")
        for y, row in enumerate(grid):
            if y:
                text.append("\n")
            run_style = row[0][1]
            run_chars = [row[0][0]]
            for char, style in row[1:]:
                if style == run_style:
                    run_chars.append(char)
                else:
                    text.append("".join(run_chars), style=run_style)
                    run_style = style
                    run_chars = [char]
            text.append("".join(run_chars), style=run_style)
        return text


# ---------------------------------------------------------------------------


def positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay a git repository's history as an animated city skyline."
    )
    parser.add_argument("repo", metavar="REPO", help="path to a local git repository")
    parser.add_argument("--since", metavar="YYYY-MM-DD")
    parser.add_argument("--until", metavar="YYYY-MM-DD")
    parser.add_argument("--duration", type=float, default=60.0, metavar="SECONDS")
    parser.add_argument("--fps", type=positive_int, default=12, metavar="N")
    parser.add_argument("--plain", action="store_true", help="print frames as text")
    args = parser.parse_args(argv)

    repo = os.path.abspath(args.repo)
    if not os.path.isdir(repo):
        print(f"skyline: not a directory: {args.repo}", file=sys.stderr)
        return 2
    try:
        commits = parse_history(repo, args.since, args.until)
    except subprocess.CalledProcessError as exc:
        print(f"skyline: git log failed: {exc}", file=sys.stderr)
        return 2

    initial = initial_files(repo, commits) if commits else set()
    final_paths = tree_files(repo, commits[-1].full) if commits else set()
    buildings, dir_index, root_index, suburb_index = choose_buildings(final_paths)
    city = City(buildings, dir_index, root_index, suburb_index, initial)
    actual_counts = [0] * len(buildings)
    for path in final_paths:
        actual_counts[city.building_for(path)] += 1

    frame_count = max(1, int(round(args.duration * args.fps)))
    plain = args.plain or not sys.stdout.isatty()
    frames, _ = simulate(commits, city, frame_count, collect_events=not plain)
    if commits:
        frames[-1].counts = actual_counts
    scales = camera_scales(frames)
    total_files = sum(actual_counts)

    if plain:
        print_plain(commits, city, frames, scales, total_files)
        return 0

    console = Console()
    renderer = Renderer(console, commits, city, frames, scales, args.fps, total_files)
    interval = 1.0 / args.fps
    try:
        with Live(console=console, screen=True, auto_refresh=False) as live:
            start = time.monotonic()
            for index in range(len(frames)):
                frame_start = time.monotonic()
                live.update(
                    renderer.render(index, summary=index == len(frames) - 1),
                    refresh=True,
                )
                target = start + (index + 1) * interval
                delay = target - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                elif time.monotonic() - frame_start > interval * 4:
                    # Stay close to the requested duration on slow terminals.
                    start = time.monotonic() - (index + 1) * interval
            live.update(renderer.render(len(frames) - 1, summary=True), refresh=True)
            time.sleep(3.0)
    except KeyboardInterrupt:
        pass
    finally:
        console.show_cursor(True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())