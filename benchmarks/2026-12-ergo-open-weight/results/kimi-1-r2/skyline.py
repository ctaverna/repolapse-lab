# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13.0"]
# ///
"""Replay a Git repository's history as an animated terminal city."""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Sequence

from rich.console import Console
from rich.live import Live
from rich.style import Style
from rich.text import Text


FORMAT = "%x1e%H%x1f%h%x1f%aN%x1f%aI%x1f%s"
MAX_FLOORS = 10
TARGET_DISTRICTS = 20
AUTHOR_PALETTE = (
    "#ff6b6b", "#4ecdc4", "#ffd166", "#a78bfa", "#66d9ef",
    "#f78fb3", "#a3e635", "#ffa94d", "#70a1ff", "#e599f7",
    "#00d2d3", "#ff9f43", "#badc58", "#c7ecee",
)
BUILDING_PALETTE = (
    "#6b7c85", "#7d6b85", "#627d86", "#857765", "#5f7a70",
    "#7c6f61", "#66738c", "#866b70", "#5f8089", "#7a8061",
)


@dataclass(slots=True, frozen=True)
class Change:
    status: str
    path: str


@dataclass(slots=True, frozen=True)
class Commit:
    full_hash: str
    short_hash: str
    author: str
    authored: str
    subject: str
    changes: tuple[Change, ...]

    @property
    def date(self) -> str:
        return self.authored[:10]


@dataclass(slots=True)
class FrameState:
    applied: int
    counts: tuple[int, ...]
    scale: int
    authors: tuple[tuple[str, int], ...]


@dataclass(slots=True)
class Replay:
    commits: list[Commit]
    districts: list[str]
    frames: list[FrameState]
    final_authors: list[tuple[str, int]]
    final_files: int
    author_colors: dict[str, str]

    def building_for(self, path: str) -> int:
        # Nested parent/child districts partition a tree by longest prefix.
        best = -1
        best_len = -1
        for i, name in enumerate(self.districts[:-1]):
            if (path.startswith(name) and len(path) > len(name) and path[len(name)] == "/"):
                if len(name) > best_len:
                    best, best_len = i, len(name)
        return best if best >= 0 else len(self.districts) - 1


@dataclass(slots=True)
class Pulse:
    author: str
    added: int
    deleted: int
    modified: int
    seed: int
    born: int


@dataclass(slots=True)
class Ghost:
    name: str
    files: int
    died: int


class GitError(RuntimeError):
    pass


def git_environment() -> dict[str, str]:
    env = os.environ.copy()
    # In particular, do not let a partial clone lazily fetch missing blobs.
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_NO_LAZY_FETCH"] = "1"
    return env


def run_git(repo: str, args: Sequence[str], *, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    proc = subprocess.run(
        ["git", "-C", repo, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=git_environment(),
    )
    if check and proc.returncode:
        message = proc.stderr.decode("utf-8", "replace").strip()
        raise GitError(message or f"git {' '.join(args)} failed")
    return proc


def decode(value: bytes) -> str:
    return value.decode("utf-8", "replace")


def load_commits(repo: str, since: str | None, until: str | None) -> list[Commit]:
    args = ["log", "--reverse"]
    if since is not None:
        args.append(f"--since={since}")
    if until is not None:
        args.append(f"--until={until}")
    # first-parent diffs include changes brought in by a merge without adding
    # any commits to the selection made by the specified git log invocation.
    args.extend([
        "--diff-merges=first-parent", "--no-renames", "--name-status", "-z",
        f"--format={FORMAT}", "HEAD",
    ])
    data = run_git(repo, args).stdout
    commits: list[Commit] = []
    for record in data.split(b"\x1e"):
        if not record:
            continue
        header, nul, body = record.partition(b"\0")
        fields = header.split(b"\x1f")
        if not nul or len(fields) != 5:
            raise GitError("could not parse git log output")
        full_hash, short_hash, author, authored, subject = map(decode, fields)
        tokens = body.split(b"\0") if body else []
        changes: list[Change] = []
        i = 0
        while i < len(tokens):
            status = tokens[i].lstrip(b"\r\n")
            if not status:
                i += 1
                continue
            if i + 1 >= len(tokens):
                raise GitError("truncated path in git log output")
            status_text = decode(status)
            path = decode(tokens[i + 1])
            # --no-renames means ordinary entries have exactly one path. Keep
            # a defensive rename parser for compatibility with unusual Git builds.
            if status_text[:1] in "RC" and i + 2 < len(tokens):
                old_path = path
                path = decode(tokens[i + 2])
                changes.append(Change("D", old_path))
                changes.append(Change("A", path))
                i += 3
            else:
                changes.append(Change(status_text[:1], path))
                i += 2
        commits.append(Commit(full_hash, short_hash, author, authored, subject, tuple(changes)))
    return commits


def tree_files(repo: str, revision: str) -> set[str]:
    output = run_git(repo, ["ls-tree", "-r", "-z", "--full-tree", revision]).stdout
    result: set[str] = set()
    for entry in output.split(b"\0"):
        if not entry:
            continue
        _metadata, tab, path = entry.partition(b"\t")
        if tab:
            result.add(decode(path))
    return result


def baseline_files(repo: str, commits: list[Commit]) -> set[str]:
    if not commits:
        return set()
    parent = run_git(repo, ["rev-parse", "--verify", f"{commits[0].full_hash}^"], check=False)
    if parent.returncode:
        return set()
    revision = parent.stdout.strip().decode("ascii")
    return tree_files(repo, revision)


def choose_districts(files: set[str], commits: list[Commit]) -> list[str]:
    """Build a fixed, balanced hierarchy of directory districts.

    A selected parent keeps its own files and smaller children. A busy child
    can subsequently become a building of its own; longest-prefix assignment
    keeps every file in exactly one district. Only unselected top-level
    directories and root files fall through to the shared suburbs.
    """
    activity: Counter[str] = Counter()
    children: dict[str, set[str]] = {}
    all_paths = set(files)
    for commit in commits:
        for change in commit.changes:
            all_paths.add(change.path)
    for path in all_paths:
        parts = path.split("/")
        for depth in range(1, len(parts)):
            parent = "/".join(parts[:depth])
            children.setdefault(parent, set()).add("/".join(parts[:depth + 1]))

    current = set(files)
    for commit in commits:
        for change in commit.changes:
            parts = change.path.split("/")
            for depth in range(1, len(parts)):
                activity["/".join(parts[:depth])] += 1
            if change.status == "A":
                current.add(change.path)
            elif change.status == "D":
                current.discard(change.path)
    final_counts: Counter[str] = Counter()
    for path in current:
        parts = path.split("/")
        for depth in range(1, len(parts)):
            final_counts["/".join(parts[:depth])] += 1

    def score(name: str) -> int:
        return activity[name] + 10 * final_counts[name]

    top = {path.split("/", 1)[0] for path in all_paths if "/" in path}
    if not top:
        return ["suburbs"]
    largest_top = max(score(name) for name in top)
    significant = [name for name in top if score(name) >= max(2, largest_top * 0.005)]
    significant.sort(key=lambda name: (-score(name), name))
    selected = set(significant[: TARGET_DISTRICTS - 1])
    if not selected:
        selected.add(max(top, key=lambda name: (score(name), name)))

    def remainder(name: str) -> int:
        # Selected descendants are already excluded through their immediate
        # selected ancestor, so subtract direct selected children only.
        return final_counts[name] - sum(
            final_counts[child] for child in children.get(name, ()) if child in selected
        )

    # Splitting off a child of size k from a remainder of size r changes the
    # sum of squared building sizes by k² - 2rk. Repeatedly take the split
    # with the greatest reduction: this produces a varied city rather than
    # one huge catch-all beside many one-floor buildings. Activity breaks ties
    # in favour of directories that were important earlier in the history.
    while len(selected) < TARGET_DISTRICTS - 1:
        best: tuple[int, int, str] | None = None
        for parent in selected:
            r = remainder(parent)
            for child in children.get(parent, ()):
                if child in selected:
                    continue
                k = final_counts[child]
                if k <= 0:
                    continue
                gain = k * (2 * r - k)
                if gain <= 0:
                    continue
                candidate = (gain, score(child), child)
                if best is None or candidate > best:
                    best = candidate
        if best is None:
            break
        selected.add(best[2])

    return [*sorted(selected), "suburbs"]


def distribute_commits(commit_count: int, frame_count: int, frame: int) -> int:
    # Ceil division puts the first commit in frame 1 even for very short histories.
    # Long histories ease in quadratically: Go's four pre-2008 commits should be
    # visible, not disappear into the first eighteen-commit batch. Short histories
    # stay linear so their final commits do not all bunch into the final frame.
    if commit_count > frame_count * 4:
        numerator = commit_count * (frame + 1) ** 2
        denominator = frame_count**2
        return (numerator + denominator - 1) // denominator
    return ((frame + 1) * commit_count + frame_count - 1) // frame_count


def plan_scales(needs: list[int]) -> list[int]:
    """Plan a nondecreasing zoom, including anticipation of large imports.

    Backwards planning guarantees both constraints at once: every skyline fits
    MAX_FLOORS, and each integer scale is at most 1.25 times the previous one.
    """
    if not needs:
        return [1]
    running = 0
    required: list[int] = []
    for need in needs:
        running = max(running, need)
        required.append(running)
    scales = [1] * len(needs)
    scales[-1] = required[-1]
    for i in range(len(needs) - 2, -1, -1):
        predecessor = (4 * scales[i + 1] + 4) // 5  # ceil(next / 1.25)
        scales[i] = max(1, required[i], predecessor)
    return scales


def apply_change(files: set[str], counts: list[int], building: int, change: Change) -> None:
    status, path = change.status, change.path
    if status == "A":
        if path not in files:
            files.add(path)
            counts[building] += 1
    elif status == "D":
        if path in files:
            files.remove(path)
            counts[building] -= 1
    elif status not in {"M", "T"}:
        # Type changes retain the path. Unknown unmerged statuses are safest to
        # treat as modifications too; ordinary Git histories never take this branch.
        return


def prepare_replay(repo: str, since: str | None, until: str | None, duration: float, fps: int) -> Replay:
    commits = load_commits(repo, since, until)
    files = baseline_files(repo, commits)
    districts = choose_districts(files, commits)
    district_for = {name: i for i, name in enumerate(districts)}

    def building_for(path: str) -> int:
        # This local copy avoids constructing a Replay before its frames exist.
        best = -1
        best_len = -1
        for name in districts[:-1]:
            if path.startswith(name) and len(path) > len(name) and path[len(name)] == "/":
                if len(name) > best_len:
                    best, best_len = district_for[name], len(name)
        return best if best >= 0 else len(districts) - 1

    counts = [0] * len(districts)
    for path in files:
        counts[building_for(path)] += 1
    author_counts: Counter[str] = Counter()
    frame_count = max(1, round(duration * fps))
    states: list[FrameState] = []
    needs: list[int] = []
    applied = 0

    for frame in range(frame_count):
        target = distribute_commits(len(commits), frame_count, frame)
        while applied < target:
            commit = commits[applied]
            author_counts[commit.author] += 1
            for change in commit.changes:
                apply_change(files, counts, building_for(change.path), change)
            applied += 1
        snapshot = tuple(counts)
        states.append(FrameState(applied, snapshot, 1, tuple(sorted(author_counts.items(), key=lambda item: (-item[1], item[0]))[:10])))
        needs.append(max(1, math.ceil(max(snapshot, default=0) / MAX_FLOORS)))

    scales = plan_scales(needs)
    for state, scale in zip(states, scales):
        state.scale = scale

    final_tree = tree_files(repo, commits[-1].full_hash) if commits else set()
    if files != final_tree:
        missing = len(final_tree - files)
        extra = len(files - final_tree)
        raise GitError(f"replay did not reproduce final tree (missing={missing}, extra={extra})")
    final_authors = sorted(author_counts.items(), key=lambda item: (-item[1], item[0]))
    author_colors: dict[str, str] = {}
    for i, (author, _count) in enumerate(final_authors[:10]):
        author_colors[author] = AUTHOR_PALETTE[i % len(AUTHOR_PALETTE)]
    for author in author_counts:
        if author not in author_colors:
            digest = hashlib.sha1(author.encode("utf-8", "replace")).digest()
            author_colors[author] = AUTHOR_PALETTE[digest[0] % len(AUTHOR_PALETTE)]
    return Replay(commits, districts, states, final_authors, len(final_tree), author_colors)


def safe_text(value: str) -> str:
    return "".join(char if char.isprintable() and char not in "\t\r\n\x1b" else " " for char in value)


def print_plain(replay: Replay) -> None:
    output = sys.stdout
    total = len(replay.commits)
    for number, state in enumerate(replay.frames, 1):
        if state.applied:
            commit = replay.commits[state.applied - 1]
            header = f"FRAME {number} COMMIT {state.applied}/{total} {commit.date} {commit.short_hash}"
        else:
            header = f"FRAME {number} COMMIT 0/{total} - -"
        lines = [header, f"SCALE {state.scale}"]
        for name, files in zip(replay.districts, state.counts):
            if files > 0:
                floors = math.ceil(files / state.scale)
                lines.append(f"BUILDING {name}\t{files}\t{floors}")
        for author, count in state.authors:
            lines.append(f"AUTHOR {safe_text(author)}\t{count}")
        output.write("\n".join(lines) + "\n\n")
    output.write("SUMMARY\n")
    for author, count in replay.final_authors:
        output.write(f"AUTHOR {safe_text(author)}\t{count}\n")
    output.write(f"TOTAL files={replay.final_files} commits={total}\n")


def short_name(name: str, all_names: Sequence[str]) -> str:
    if name == "src/runtime" and "src/pkg/runtime" in all_names:
        return "old runtime"
    parts = name.split("/")
    alias = parts[-1]
    if sum(1 for other in all_names if other.split("/")[-1] == alias) > 1:
        alias = "/".join(parts[-2:])
    return alias


def clip(value: str, width: int) -> str:
    if width <= 0:
        return ""
    if len(value) <= width:
        return value
    if width == 1:
        return value[-1:]
    return value[: width - 1] + "…"


def center(value: str, width: int) -> str:
    return clip(value, width).center(width)


@lru_cache(maxsize=128)
def solid(color: str, background: str | None = None, bold: bool = False, dim: bool = False) -> Style:
    return Style(color=color, bgcolor=background, bold=bold, dim=dim)


RGB = tuple[int, int, int]


def rgb(value: str) -> RGB:
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def color_hex(color: Sequence[float]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(channel))) for channel in color)


def blend(a: RGB, b: RGB, amount: float) -> RGB:
    amount = max(0.0, min(1.0, amount))
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))  # type: ignore[return-value]


@lru_cache(maxsize=4096)
def sky_cell_style(upper: RGB, lower: RGB) -> Style:
    # Two independently coloured half cells make the vertical gradient twice
    # as fine as the terminal's character grid, without horizontal colour bands.
    return Style(color=color_hex(upper), bgcolor=color_hex(lower))


# Local solar time, zenith colour, horizon colour. Smoothstep interpolation
# avoids a discontinuity at the boundaries between dawn, day, dusk, and night.
SKY_KEYFRAMES: tuple[tuple[float, str, str], ...] = (
    (0.0, "#050b1c", "#101d38"),
    (4.5, "#0b1530", "#26304f"),
    (6.0, "#3c345c", "#d17a6f"),
    (7.5, "#34648b", "#e6aa7c"),
    (9.0, "#17658f", "#77bdd0"),
    (16.0, "#225b84", "#8ac6d4"),
    (18.0, "#493554", "#d77865"),
    (19.5, "#171c3c", "#67465d"),
    (21.0, "#071127", "#182c4a"),
    (24.0, "#050b1c", "#101d38"),
)


def sky_colors(hour: float) -> tuple[RGB, RGB]:
    hour = hour % 24
    for (ha, top_a, bottom_a), (hb, top_b, bottom_b) in zip(SKY_KEYFRAMES, SKY_KEYFRAMES[1:]):
        if ha <= hour <= hb:
            t = (hour - ha) / (hb - ha)
            t = t * t * (3 - 2 * t)
            return blend(rgb(top_a), rgb(top_b), t), blend(rgb(bottom_a), rgb(bottom_b), t)
    return rgb(SKY_KEYFRAMES[0][1]), rgb(SKY_KEYFRAMES[0][2])


class Grid:
    def __init__(self, width: int, height: int, sky_top: RGB, sky_bottom: RGB):
        self.width = width
        self.height = height
        self.cells: list[list[list[object]]] = []
        for y in range(height):
            upper_t = 2 * y / max(1, 2 * height - 1)
            lower_t = (2 * y + 1) / max(1, 2 * height - 1)
            style = sky_cell_style(blend(sky_top, sky_bottom, upper_t), blend(sky_top, sky_bottom, lower_t))
            self.cells.append([["▀", style] for _ in range(width)])

    def put(self, x: int, y: int, char: str, style: Style | None = None) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            old_style = self.cells[y][x][1]
            if style is not None and style.bgcolor is None and isinstance(old_style, Style):
                # Sky objects and glyphs inherit the exact local sky colour;
                # explicitly painted panels and buildings still replace it.
                style = old_style + style
            self.cells[y][x] = [char, style or old_style]

    def text(self, x: int, y: int, value: str, style: Style | None = None, max_width: int | None = None) -> None:
        if max_width is not None:
            value = clip(value, max_width)
        for offset, char in enumerate(value):
            self.put(x + offset, y, char, style)

    def fill(self, x: int, y: int, width: int, char: str, style: Style) -> None:
        for xx in range(max(0, x), min(self.width, x + width)):
            self.put(xx, y, char, style)

    def to_text(self) -> Text:
        result = Text(no_wrap=True, overflow="crop")
        for y, row in enumerate(self.cells):
            start = 0
            while start < self.width:
                style = row[start][1]
                end = start + 1
                while end < self.width and row[end][1] == style:
                    end += 1
                result.append("".join(str(cell[0]) for cell in row[start:end]), style=style)
                start = end
            if y + 1 < self.height:
                result.append("\n")
        return result


BIG_DIGITS = {
    "0": ("███", "█ █", "█ █", "█ █", "███"),
    "1": (" █ ", "██ ", " █ ", " █ ", "███"),
    "2": ("███", "  █", "███", "█  ", "███"),
    "3": ("███", "  █", "███", "  █", "███"),
    "4": ("█ █", "█ █", "███", "  █", "  █"),
    "5": ("███", "█  ", "███", "  █", "███"),
    "6": ("███", "█  ", "███", "█ █", "███"),
    "7": ("███", "  █", "  █", "  █", "  █"),
    "8": ("███", "█ █", "███", "█ █", "███"),
    "9": ("███", "█ █", "███", "  █", "███"),
    "-": ("   ", "   ", "███", "   ", "   "),
    " ": ("   ", "   ", "   ", "   ", "   "),
}


def phase_for(commit: Commit | None) -> tuple[str, str, str]:
    if commit is None:
        return "night", "00:00", "UTC+00:00"
    try:
        authored = datetime.fromisoformat(commit.authored)
        hour = authored.hour + authored.minute / 60
        if 5 <= hour < 8:
            phase = "dawn"
        elif 8 <= hour < 17:
            phase = "day"
        elif 17 <= hour < 20:
            phase = "dusk"
        else:
            phase = "night"
        offset = authored.strftime("%z")
        zone = f"UTC{offset[:3]}:{offset[3:]}" if offset else "UTC"
        return phase, authored.strftime("%H:%M"), zone
    except ValueError:
        return "day", "--:--", ""


class CityRenderer:
    def __init__(self, replay: Replay, fps: int):
        self.replay = replay
        self.fps = fps
        self.aliases = [short_name(name, replay.districts) for name in replay.districts]
        self.births: dict[int, int] = {}
        self.ghosts: dict[int, Ghost] = {}
        self.pulses: dict[int, list[Pulse]] = {}
        self.previous_counts = (0,) * len(replay.districts)
        self.current_frame = 0
        self.complete = False
        self.sky_top = (0.0, 0.0, 0.0)
        self.sky_bottom = (0.0, 0.0, 0.0)
        self._sky_ready = False

    def apply_frame(self, frame_index: int) -> None:
        state = self.replay.frames[frame_index]
        previous_applied = self.replay.frames[frame_index - 1].applied if frame_index else 0
        self.current_frame = frame_index
        for i, (before, after) in enumerate(zip(self.previous_counts, state.counts)):
            if before == 0 and after > 0:
                self.births[i] = frame_index
                self.ghosts.pop(i, None)
            elif before > 0 and after == 0:
                self.ghosts[i] = Ghost(self.replay.districts[i], before, frame_index)
                self.births.pop(i, None)
        for commit in self.replay.commits[previous_applied:state.applied]:
            grouped: dict[tuple[int, str], list[int]] = {}
            for change in commit.changes:
                building = self.replay.building_for(change.path)
                key = (building, commit.author)
                bucket = grouped.setdefault(key, [0, 0, 0, 0])
                if change.status == "A":
                    bucket[0] += 1
                elif change.status == "D":
                    bucket[1] += 1
                else:
                    bucket[2] += 1
                bucket[3] ^= int.from_bytes(hashlib.blake2s(change.path.encode("utf-8", "replace"), digest_size=4).digest(), "little")
            for (building, author), (added, deleted, modified, seed) in grouped.items():
                pulses = self.pulses.setdefault(building, [])
                pulses.append(Pulse(author, added, deleted, modified, seed, frame_index))
                if len(pulses) > 6:
                    del pulses[:-6]
        fade = max(2, round(self.fps * 1.8))
        self.pulses = {
            i: [pulse for pulse in pulses if frame_index - pulse.born < fade]
            for i, pulses in self.pulses.items()
        }
        self.pulses = {i: pulses for i, pulses in self.pulses.items() if pulses}
        self.previous_counts = state.counts
        commit = self.replay.commits[state.applied - 1] if state.applied else None
        self._advance_sky(commit)

    def _advance_sky(self, commit: Commit | None) -> None:
        if commit is None:
            target_top, target_bottom = sky_colors(0)
        else:
            try:
                authored = datetime.fromisoformat(commit.authored)
                hour = authored.hour + authored.minute / 60 + authored.second / 3600
            except ValueError:
                hour = 12
            target_top, target_bottom = sky_colors(hour)
        if not self._sky_ready:
            self.sky_top = tuple(float(c) for c in target_top)
            self.sky_bottom = tuple(float(c) for c in target_bottom)
            self._sky_ready = True
            return
        # Exponential easing makes changes feel atmospheric; the per-channel
        # rate limit also prevents a bright commit following a dark one from
        # producing a visible flash in a recorded GIF.
        def eased(current: Sequence[float], target: RGB) -> tuple[float, ...]:
            values = []
            for old, new in zip(current, target):
                step = max(-2.5, min(2.5, (new - old) * 0.12))
                values.append(old + step)
            return tuple(values)
        self.sky_top = eased(self.sky_top, target_top)
        self.sky_bottom = eased(self.sky_bottom, target_bottom)

    def advance_hold(self, step: int) -> None:
        # Visual-only time during the three-second final hold. No Git state moves.
        self.current_frame = len(self.replay.frames) + step
        self.complete = True

    def render(self, width: int, height: int) -> Text:
        width = max(40, width)
        height = max(16, height)
        state = self.replay.frames[min(len(self.replay.frames) - 1, self.current_frame)]
        commit = self.replay.commits[state.applied - 1] if state.applied else None
        phase, clock, zone = phase_for(commit)
        grid = Grid(
            width,
            height,
            tuple(round(c) for c in self.sky_top),
            tuple(round(c) for c in self.sky_bottom),
        )
        ground = height - 6
        floor_height = 2 if height >= 32 else 1
        city_top = ground - MAX_FLOORS * floor_height - 1
        bright = solid("#f5f1dc", bold=True)
        muted = solid("#d3d9dc")

        self._draw_sky(grid, phase, city_top)
        self._draw_date(grid, commit.date if commit else "----------", clock, zone, phase, bright, muted)
        self._draw_billboard(grid, state, city_top)
        self._draw_city(grid, state, ground, floor_height)
        self._draw_ticker(grid, state, commit)
        return grid.to_text()

    def _draw_sky(self, grid: Grid, phase: str, city_top: int) -> None:
        if grid.width < 50:
            return
        horizon = tuple(round(c) for c in self.sky_bottom)
        luminance = sum(horizon) / 3
        night = max(0.0, min(1.0, (125 - luminance) / 80))
        daylight = max(0.0, min(1.0, (luminance - 65) / 75))
        count = grid.width // 4
        for i in range(count):
            x = (i * 37 + 11) % grid.width
            y = (i * 17 + 2) % max(1, city_top)
            if y <= 6 and x < 43:
                continue
            # Fixed positions avoid sparkling noise when unrelated commits
            # arrive. Only the brightness of a star changes, very gently.
            twinkle = 0.82 + 0.18 * math.sin(self.current_frame * 0.07 + i * 1.7)
            strength = night * twinkle
            if strength < 0.035:
                continue
            char = "✦" if i % 9 == 0 else "·"
            base = rgb("#ffe9a8" if char == "✦" else "#9bb2c7")
            color = blend(horizon, base, strength)
            grid.put(x, y, char, solid(color_hex(color), dim=strength < 0.3))
        # The sun and moon cross-fade instead of popping between phase boxes.
        if city_top > 8:
            x = int(grid.width * 0.53)
            y = max(2, city_top // 3)
            if daylight > 0.03:
                color = blend(horizon, rgb("#ffe8a3"), daylight)
                grid.put(x, y, "☀", solid(color_hex(color), bold=daylight > 0.5))
            if night > 0.03:
                color = blend(horizon, rgb("#d9e5ef"), night)
                grid.put(x + 1, y, "◐", solid(color_hex(color), bold=night > 0.5))

    def _draw_date(self, grid: Grid, date: str, clock: str, zone: str, phase: str, bright: Style, muted: Style) -> None:
        x = 2
        for char in date:
            glyph = BIG_DIGITS.get(char, BIG_DIGITS[" "])
            for y, line in enumerate(glyph, 1):
                grid.text(x, y, line, bright)
            x += 4
        grid.text(2, 6, f"{clock} {zone}  {phase.upper()}", muted, max_width=42)

    def _draw_billboard(self, grid: Grid, state: FrameState, city_top: int) -> None:
        if grid.width < 68 or city_top < 4:
            return
        # On a wide screen two short columns keep all ten authors above the
        # skyline. A narrow screen uses a single, necessarily shorter column.
        columns = 2 if grid.width >= 96 and city_top >= 9 else 1
        rows = 5 if columns == 2 else min(10, max(0, city_top - 4))
        if rows <= 0:
            return
        box_width = min(75 if columns == 2 else 39, grid.width - 45)
        if box_width < (47 if columns == 2 else 23):
            return
        x = grid.width - box_width - 1
        y = 1
        bottom = y + rows + 1
        border = solid("#8c9aa5", "#152430")
        background = solid("#d7e0e5", "#152430")
        current = self.replay.commits[state.applied - 1].author if state.applied else ""
        grid.text(x, y, "╭" + "─ BUILDERS " + "─" * max(0, box_width - 14) + "╮", border, max_width=box_width)
        col_width = (box_width - 3) // columns if columns == 2 else box_width - 2
        for row in range(rows):
            yy = y + 1 + row
            grid.fill(x, yy, box_width, " ", background)
            grid.put(x, yy, "│", border)
            grid.put(x + box_width - 1, yy, "│", border)
            for column in range(columns):
                cell_x = x + 1 + column * (col_width + 1)
                if column:
                    grid.put(cell_x - 1, yy, "│", border)
                index = row + column * rows
                if index >= len(state.authors):
                    continue
                author, count = state.authors[index]
                color = self.replay.author_colors.get(author, "#ffffff")
                highlighted = author == current
                style = solid(color, "#152430", bold=highlighted)
                grid.text(cell_x, yy, "▶" if highlighted else " ", style)
                grid.put(cell_x + 2, yy, "■", style)
                count_text = str(count)
                count_x = cell_x + col_width - len(count_text) - 1
                name_width = max(1, count_x - cell_x - 5)
                grid.text(cell_x + 4, yy, clip(safe_text(author), name_width), style, max_width=name_width)
                grid.text(count_x, yy, count_text, style)
        grid.text(x, bottom, "╰" + "─" * (box_width - 2) + "╯", border, max_width=box_width)

    def _widths(self, records: list[tuple[int, int, bool]], width: int) -> list[int]:
        n = len(records)
        if not n:
            return []
        gap = 1 if width >= 100 else 0
        available = max(n, width - gap * (n - 1))
        base = min(14, max(2, available // n))
        widths = [base] * n
        used = base * n + gap * (n - 1)
        extras = max(0, width - used)
        # Give extra columns to districts with long names, then to tall ones.
        order = sorted(range(n), key=lambda i: (-len(self.aliases[records[i][0]]), -records[i][1], i))
        while extras and any(widths[i] < 14 for i in range(n)):
            progressed = False
            for i in order:
                if extras and widths[i] < 14:
                    widths[i] += 1
                    extras -= 1
                    progressed = True
            if not progressed:
                break
        return widths

    def _draw_city(self, grid: Grid, state: FrameState, ground: int, floor_height: int) -> None:
        demolition_frames = max(3, round(self.fps * 1.1))
        self.ghosts = {i: ghost for i, ghost in self.ghosts.items() if self.current_frame - ghost.died < demolition_frames}
        records: list[tuple[int, int, bool]] = []
        for i, files in enumerate(state.counts):
            if files > 0:
                records.append((i, files, False))
        for i, ghost in self.ghosts.items():
            if state.counts[i] == 0:
                records.append((i, ghost.files, True))
        records.sort(key=lambda record: self.replay.districts[record[0]])
        widths = self._widths(records, grid.width)
        gap = 1 if records and grid.width >= 100 else 0
        street = solid("#8d8068", "#201e1c")
        grid.fill(0, ground, grid.width, "═", street)
        grid.fill(0, ground + 1, grid.width, " ", solid("#d7d4ca", "#201e1c"))
        grid.fill(0, ground + 2, grid.width, " ", solid("#d7d4ca", "#201e1c"))
        occupied = sum(widths) + gap * max(0, len(records) - 1)
        x = max(0, (grid.width - occupied) // 2)
        placements: list[tuple[int, int, int, bool]] = []
        for (i, files, dying), building_width in zip(records, widths):
            if x >= grid.width:
                break
            w = min(building_width, grid.width - x)
            if w < 2:
                continue
            actual_files = state.counts[i]
            floors = math.ceil(actual_files / state.scale) if actual_files else math.ceil(files / state.scale)
            if dying:
                age = self.current_frame - self.ghosts[i].died
                visible_floors = max(0, floors * (demolition_frames - age) // demolition_frames)
            elif i in self.births:
                construction_frames = max(4, round(self.fps * 1.35))
                age = self.current_frame - self.births[i]
                if age >= construction_frames:
                    self.births.pop(i, None)
                    visible_floors = floors
                else:
                    visible_floors = max(1, math.ceil(floors * (age + 1) / construction_frames))
            else:
                visible_floors = floors
            visible_floors = min(MAX_FLOORS, visible_floors)
            self._draw_building(grid, i, x, ground, w, visible_floors, floor_height, dying)
            placements.append((x, w, i, dying))
            x += w + gap

        # Adjacent names use alternate street rows. Each may extend halfway
        # into its neighbours' slots, roughly doubling the room for a complete
        # directory name without widening the building itself.
        centers = [x + w // 2 for x, w, _i, _dying in placements]
        for j, (x, w, i, dying) in enumerate(placements):
            left = centers[j - 1] if j else x
            right = centers[j + 1] if j + 1 < len(placements) else x + w
            right = max(right, x + w)
            alias = self.aliases[i]
            label_style = solid("#ffd166" if i in self.births else "#d7d4ca", "#201e1c", bold=i in self.births)
            if dying:
                alias = "rubble"
                label_style = solid("#c48a70", "#201e1c", dim=True)
            elif i in self.births:
                alias = "*" + alias
            grid.text(left, ground + 1 + j % 2, center(alias, right - left), label_style, max_width=right - left)
        if not records:
            grid.text(3, ground - 2, "The first commit will found a city here…", solid("#c8d1d4", dim=True))

    def _draw_building(self, grid: Grid, index: int, x: int, ground: int, width: int, floors: int, floor_height: int, dying: bool) -> None:
        name = self.replay.districts[index]
        digest = hashlib.sha1(name.encode()).digest()
        edge = BUILDING_PALETTE[digest[0] % len(BUILDING_PALETTE)]
        background = "#182229" if not dying else "#2a211f"
        wall = solid(edge, background)
        dark = solid("#34444c", background, dim=True)
        construction = index in self.births and not dying
        if construction:
            wall = solid("#d6a84a", "#2b2922")
        roof_y = ground - floors * floor_height - 1
        if floors <= 0:
            grid.fill(x, ground - 1, width, "░", solid("#9a715c", background))
            return
        roof = "╒" + "═" * (width - 2) + "╕" if construction else "┌" + "─" * (width - 2) + "┐"
        if construction and width >= 4:
            roof = roof[:-2] + "⚑" + roof[-1]
        grid.text(x, roof_y, roof, wall, max_width=width)
        for floor in range(floors):
            for subrow in range(floor_height):
                y = ground - 1 - floor * floor_height - subrow
                grid.fill(x, y, width, " ", wall)
                grid.put(x, y, "├" if construction else "│", wall)
                grid.put(x + width - 1, y, "┤" if construction else "│", wall)
                if subrow == 0:
                    for xx in range(x + 1, x + width - 1):
                        char = "▒" if construction or dying else ("·" if (xx - x) % 2 else " ")
                        grid.put(xx, y, char, dark)
                    if not construction and not dying and width >= 4:
                        self._light_windows(grid, index, x, y, width, floor, background)
                else:
                    for xx in range(x + 1, x + width - 1):
                        grid.put(xx, y, "─" if not dying else "░", dark)

    def _light_windows(self, grid: Grid, index: int, x: int, y: int, width: int, floor: int, background: str) -> None:
        slots = list(range(x + 1, x + width - 1, 2))
        # A lived-in city never becomes a set of hollow outlines. These dim,
        # stable windows are distinct from the brighter, short-lived work pulses.
        for slot_number, xx in enumerate(slots):
            value = (index * 1009 + floor * 131 + slot_number * 47 + 17) & 0xFFFF
            if value % 100 < 42:
                color = "#9a875b" if value % 3 else "#668895"
                grid.put(xx, y, "▪", solid(color, background))
            else:
                grid.put(xx, y, "·", solid("#34444c", background, dim=True))

        fade_frames = max(2, round(self.fps * 1.8))
        for pulse in reversed(self.pulses.get(index, ())):
            age = max(0, self.current_frame - pulse.born)
            remaining = max(0.0, 1 - age / fade_frames)
            if remaining <= 0:
                continue
            activity = pulse.added + pulse.deleted + pulse.modified
            # Even a large import lights only a scattering of windows. Multiple
            # authors therefore read as individual activity, not a painted wall.
            probability = min(0.26, (0.045 + math.log2(activity + 1) * 0.022) * remaining)
            total = max(1, activity)
            author_rgb = rgb(self.replay.author_colors.get(pulse.author, "#ffffff"))
            color = blend(rgb(background), author_rgb, min(1.0, remaining * 1.35))
            for slot_number, xx in enumerate(slots):
                value = (pulse.seed + floor * 131 + slot_number * 47 + index * 19) & 0xFFFFFFFF
                if value % 1000 >= probability * 1000:
                    continue
                choice = (value // 1000) % total
                if choice < pulse.added:
                    char = "◆"
                elif choice < pulse.added + pulse.deleted:
                    char = "×" if remaining > 0.3 else " "
                else:
                    char = "■"
                grid.put(xx, y, char, solid(color_hex(color), background, bold=remaining > 0.55))

    def _draw_ticker(self, grid: Grid, state: FrameState, commit: Commit | None) -> None:
        y = grid.height - 3
        background = "#11191f"
        grid.fill(0, y, grid.width, " ", solid("#d8e0e5", background))
        grid.fill(0, y + 1, grid.width, " ", solid("#d8e0e5", background))
        grid.fill(0, y + 2, grid.width, " ", solid("#d8e0e5", background))
        total = len(self.replay.commits)
        if self.complete:
            meta = f" COMPLETE  {total:,} commits · {self.replay.final_files:,} files · {len(self.replay.final_authors):,} authors"
        elif commit:
            meta = f" {commit.short_hash} · {safe_text(commit.author)}"
        else:
            meta = " No matching commits"
        grid.text(0, y, clip(meta, grid.width), solid("#e8edf0", background, bold=True), max_width=grid.width)
        message = f" {safe_text(commit.subject)}" if commit else " Try a different date range."
        grid.text(0, y + 1, clip(message, grid.width), solid("#bdc9cf", background), max_width=grid.width)
        scale_text = f" 1 FLOOR = {state.scale} FILES "
        progress_text = f" {state.applied}/{total} "
        bar_width = max(5, min(28, grid.width - len(scale_text) - len(progress_text) - 22))
        filled = round(bar_width * state.applied / total) if total else bar_width
        bar = "█" * filled + "░" * (bar_width - filled)
        legend = " ◆ new  ■ work  × gone " if grid.width >= 100 else " "
        status = scale_text + legend + bar + progress_text
        grid.text(0, y + 2, clip(status, grid.width), solid("#ffd166", background, bold=True), max_width=grid.width)


def run_animation(replay: Replay, fps: int) -> None:
    console = Console()
    renderer = CityRenderer(replay, fps)
    size = shutil.get_terminal_size(fallback=(120, 40))
    renderer.apply_frame(0)
    live = Live(renderer.render(size.columns, size.lines), console=console, auto_refresh=False, vertical_overflow="crop")
    start = time.monotonic()
    try:
        with live:
            for frame in range(len(replay.frames)):
                if frame:
                    renderer.apply_frame(frame)
                size = shutil.get_terminal_size(fallback=(120, 40))
                live.update(renderer.render(size.columns, size.lines), refresh=True)
                delay = start + (frame + 1) / fps - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            hold_frames = max(1, round(3 * fps))
            for step in range(hold_frames):
                renderer.advance_hold(step)
                size = shutil.get_terminal_size(fallback=(120, 40))
                live.update(renderer.render(size.columns, size.lines), refresh=True)
                time.sleep(1 / fps)
    except KeyboardInterrupt:
        # Live's context manager restores the cursor and leaves the last city.
        pass
    finally:
        console.show_cursor()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Replay a Git repository as an animated city skyline.")
    parser.add_argument("repo", metavar="REPO", help="path to a local Git repository")
    parser.add_argument("--since", metavar="YYYY-MM-DD")
    parser.add_argument("--until", metavar="YYYY-MM-DD")
    parser.add_argument("--duration", type=float, default=60.0, metavar="SECONDS")
    parser.add_argument("--fps", type=int, default=12, metavar="N")
    parser.add_argument("--plain", action="store_true", help="print deterministic text frames without sleeping")
    args = parser.parse_args(argv)
    if not math.isfinite(args.duration) or args.duration <= 0:
        parser.error("--duration must be a positive finite number")
    if args.fps <= 0:
        parser.error("--fps must be positive")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    plain = args.plain or not sys.stdout.isatty()
    try:
        replay = prepare_replay(args.repo, args.since, args.until, args.duration, args.fps)
        if plain:
            print_plain(replay)
        else:
            run_animation(replay, args.fps)
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130
    except (GitError, OSError) as error:
        print(f"skyline: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
