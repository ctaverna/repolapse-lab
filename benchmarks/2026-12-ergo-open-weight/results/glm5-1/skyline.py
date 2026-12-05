#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13.0.0"]
# ///

"""
Skyline: Visualize a Git repository's history as an animated city skyline.

Every directory is a building. As commits play, buildings rise, windows light up,
and the camera pulls back as the city grows.
"""

import argparse
import subprocess
import sys
import math
import time
import signal
import shutil
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime, timedelta


@dataclass
class Commit:
    """A single commit from the repository."""
    sha: str
    short_sha: str
    author: str
    author_email: str
    author_date: datetime
    author_tz_offset: int
    message: str
    files_added: list = field(default_factory=list)
    files_modified: list = field(default_factory=list)
    files_deleted: list = field(default_factory=list)


@dataclass
class WindowFlash:
    """Tracks a window being lit up."""
    author: str
    frames_remaining: int
    is_new: bool = False
    is_deleted: bool = False


@dataclass
class Building:
    """A building in the city."""
    name: str
    files: int
    is_new: bool = True
    age: int = 0
    window_flashes: list = field(default_factory=list)


class Skyline:
    """Main application class for Git history visualization."""

    def __init__(self, repo_path: str, since: Optional[str] = None,
                 until: Optional[str] = None, duration: float = 60,
                 fps: int = 12, plain: bool = False):
        self.repo_path = repo_path
        self.since = since
        self.until = until
        self.duration = duration
        self.fps = fps
        self.plain = plain or not sys.stdout.isatty()

        self.commits: list[Commit] = []
        self.current_commit_idx = 0
        self.file_state: dict[str, bool] = {}
        self.author_colors: dict[str, str] = {}
        self.author_counts: dict[str, int] = defaultdict(int)
        self.all_time_authors: dict[str, int] = defaultdict(int)

        self.scale = 1.0
        self.target_scale = 1.0
        self.buildings: dict[str, Building] = {}
        self.building_order: list[str] = []

        self.frame_count = 0
        self.running = True
        self.window_duration = int(fps * 1.5)

        self.term_width = 120
        self.term_height = 40
        self.console = None

        signal.signal(signal.SIGINT, self._handle_interrupt)

    def _handle_interrupt(self, signum, frame):
        """Handle Ctrl+C gracefully."""
        self.running = False
        if not self.plain:
            sys.stderr.write("\033[?25h")
            sys.stderr.flush()
        sys.exit(0)

    def run(self):
        """Main entry point."""
        self._load_commits()
        if not self.commits:
            print("No commits found", file=sys.stderr)
            return

        self._assign_author_colors()

        if self.plain:
            self._run_plain()
        else:
            self._run_animated()

    def _load_commits(self):
        """Load all commits from the repository."""
        cmd = [
            'git', '-C', self.repo_path,
            'log', '--reverse',
            '--format=%H%x00%h%x00%ae%x00%ai%x00%aN%x00%s'
        ]
        if self.since:
            cmd.extend(['--since', self.since])
        if self.until:
            cmd.extend(['--until', self.until])
        cmd.append('HEAD')

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as e:
            print(f"Error running git: {e}", file=sys.stderr)
            return

        lines = result.stdout.strip().split('\n')
        if not lines or lines == ['']:
            return

        for line in lines:
            if not line:
                continue
            parts = line.split('\x00')
            if len(parts) < 6:
                continue

            sha, short_sha, author_email, author_date_str, author, message = parts[:6]
            message = '\x00'.join(parts[5:])

            try:
                date_str, time_str, tz_str = author_date_str.split(' ')
                dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")
                tz_sign = 1 if tz_str[0] == '+' else -1
                tz_hours = int(tz_str[1:3])
                tz_mins = int(tz_str[3:5])
                tz_offset = tz_sign * (tz_hours * 60 + tz_mins)
            except (ValueError, IndexError):
                dt = datetime.now()
                tz_offset = 0

            commit = Commit(
                sha=sha,
                short_sha=short_sha,
                author=author,
                author_email=author_email,
                author_date=dt,
                author_tz_offset=tz_offset,
                message=message
            )
            self.commits.append(commit)

        self._load_file_changes()

    def _load_file_changes(self):
        """Load file changes for all commits."""
        commit_map = {c.sha: c for c in self.commits}

        cmd = [
            'git', '-C', self.repo_path,
            'log', '--reverse',
            '--format=%H',
            '--name-status'
        ]
        if self.since:
            cmd.extend(['--since', self.since])
        if self.until:
            cmd.extend(['--until', self.until])
        cmd.append('HEAD')

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as e:
            print(f"Error loading file changes: {e}", file=sys.stderr)
            return

        current_sha = None
        for line in result.stdout.split('\n'):
            line = line.strip()
            if not line:
                continue

            if len(line) == 40 and all(c in '0123456789abcdef' for c in line.lower()):
                current_sha = line
                continue

            if current_sha and current_sha in commit_map:
                commit = commit_map[current_sha]
                parts = line.split('\t')
                if len(parts) < 2:
                    continue

                status = parts[0]
                if status and status[0].isdigit():
                    continue

                if status.startswith('A'):
                    filepath = parts[1] if len(parts) > 1 else None
                    if filepath:
                        commit.files_added.append(filepath)
                elif status.startswith('D'):
                    filepath = parts[1] if len(parts) > 1 else None
                    if filepath:
                        commit.files_deleted.append(filepath)
                elif status.startswith('R'):
                    old_path = parts[1] if len(parts) > 1 else None
                    new_path = parts[2] if len(parts) > 2 else None
                    if old_path:
                        commit.files_deleted.append(old_path)
                    if new_path:
                        commit.files_added.append(new_path)
                elif status.startswith('M') or status.startswith('C'):
                    filepath = parts[1] if len(parts) > 1 else None
                    if filepath:
                        commit.files_modified.append(filepath)

    def _assign_author_colors(self):
        """Pre-assign colors to top authors."""
        for commit in self.commits:
            self.all_time_authors[commit.author] += 1

        colors = [
            '#FF6B6B', '#4ECDC4', '#45B7D1', '#96CEB4', '#FFEAA7',
            '#DDA0DD', '#98D8C8', '#F7DC6F', '#BB8FCE', '#85C1E9',
            '#F8B500', '#00CED1', '#FF69B4', '#32CD32', '#FFD700',
            '#FF4500', '#9370DB', '#00FA9A', '#DC143C', '#1E90FF'
        ]

        sorted_authors = sorted(self.all_time_authors.items(), key=lambda x: (-x[1], x[0]))
        for i, (author, _) in enumerate(sorted_authors[:20]):
            self.author_colors[author] = colors[i % len(colors)]

    def _get_buildings_from_files(self) -> dict[str, int]:
        """Convert file state to buildings."""
        if not self.file_state:
            return {}

        path_counts: dict[str, int] = defaultdict(int)

        for filepath in self.file_state:
            parts = filepath.split('/')
            if len(parts) == 1:
                path_counts['root'] += 1
            elif len(parts) == 2:
                path_counts[parts[0]] += 1
            else:
                path_counts[parts[0]] += 1

        if not path_counts:
            return {}

        total_files = sum(path_counts.values())
        target_min, target_max = 12, 30
        result: dict[str, int] = {}

        fair_share = total_files / target_min if total_files > 0 else 1

        for path, count in sorted(path_counts.items(), key=lambda x: -x[1]):
            if count >= fair_share * 2 and len(result) < target_max:
                sub_counts = self._split_directory(path)
                if sub_counts and len(sub_counts) > 1:
                    result.update(sub_counts)
                else:
                    result[path] = count
            else:
                result[path] = count

        if len(result) > target_max:
            result = self._merge_small_buildings(result, target_max)

        return {k: v for k, v in result.items() if v > 0}

    def _split_directory(self, dirpath: str) -> Optional[dict[str, int]]:
        """Split a directory into subdirectories."""
        prefix = dirpath + '/'
        sub_counts: dict[str, int] = defaultdict(int)

        for filepath in self.file_state:
            if filepath.startswith(prefix):
                rest = filepath[len(prefix):]
                parts = rest.split('/')
                if len(parts) > 1:
                    sub_name = f"{dirpath}/{parts[0]}"
                else:
                    sub_name = f"{dirpath}/misc"
                sub_counts[sub_name] += 1

        return dict(sub_counts) if len(sub_counts) > 1 else None

    def _merge_small_buildings(self, buildings: dict[str, int], max_count: int) -> dict[str, int]:
        """Merge smallest buildings."""
        if len(buildings) <= max_count:
            return buildings

        sorted_buildings = sorted(buildings.items(), key=lambda x: x[1])
        suburbs_total = 0

        while len(sorted_buildings) > max_count - 1 and sorted_buildings:
            name, count = sorted_buildings.pop(0)
            suburbs_total += count

        result = dict(sorted_buildings)
        if suburbs_total > 0:
            result['suburbs'] = suburbs_total

        return result

    def _get_time_of_day(self, dt: datetime, tz_offset: int) -> str:
        """Get time of day category."""
        local_dt = dt + timedelta(minutes=tz_offset)
        hour = local_dt.hour

        if 6 <= hour < 8:
            return 'dawn'
        elif 8 <= hour < 18:
            return 'day'
        elif 18 <= hour < 20:
            return 'dusk'
        else:
            return 'night'

    def _run_plain(self):
        """Run in plain text mode."""
        # First pass: collect building states for each commit
        file_history: list[dict[str, int]] = []
        
        for commit in self.commits:
            for f in commit.files_added:
                self.file_state[f] = True
            for f in commit.files_deleted:
                if f in self.file_state:
                    del self.file_state[f]
            buildings = self._get_buildings_from_files()
            file_history.append(buildings)

        # Second pass: output frames with proper scale adjustment
        self.scale = 1.0
        available_height = 10
        
        for i, commit in enumerate(self.commits):
            self.current_commit_idx = i + 1
            self.author_counts[commit.author] += 1
            buildings = file_history[i]
            
            # Calculate needed scale for this building state
            max_files_in_building = max(buildings.values()) if buildings else 0
            
            # Output frames, adjusting scale if needed (max 25% growth per frame)
            while True:
                needed_scale = max_files_in_building / available_height if max_files_in_building > 0 else 1.0
                needed_scale = max(needed_scale, 1.0)
                
                if self.scale >= needed_scale * 0.999:  # Scale is sufficient
                    break
                
                # Need to grow scale - output intermediate frame
                # Grow by exactly 25% (using Decimal precision)
                self.scale = round(self.scale * 1.25, 4)
                self.scale = min(self.scale, needed_scale)  # Don't overshoot
                self._print_plain_frame(commit, buildings)
            
            # Output final frame for this commit
            self._print_plain_frame(commit, buildings)

        self._print_plain_summary()

    def _print_plain_frame(self, commit: Commit, buildings: dict[str, int]):
        """Print a frame in plain mode."""
        print(f"FRAME {self.frame_count + 1} COMMIT {self.current_commit_idx}/{len(self.commits)} "
              f"{commit.author_date.strftime('%Y-%m-%d')} {commit.short_sha}")
        print(f"SCALE {self.scale:.2f}")

        for name in sorted(buildings.keys()):
            file_count = buildings[name]
            floors = math.ceil(file_count / self.scale) if self.scale > 0 else 1
            print(f"BUILDING {name}\t{file_count}\t{floors}")

        top_authors = sorted(self.author_counts.items(), key=lambda x: (-x[1], x[0]))[:10]
        for author, count in top_authors:
            print(f"AUTHOR {author}\t{count}")

        print()
        self.frame_count += 1

    def _print_plain_summary(self):
        """Print summary in plain mode."""
        print("SUMMARY")
        sorted_authors = sorted(self.all_time_authors.items(), key=lambda x: (-x[1], x[0]))
        for author, count in sorted_authors:
            print(f"AUTHOR {author}\t{count}")

        total_files = len(self.file_state)
        print(f"TOTAL files={total_files} commits={len(self.commits)}")

    def _run_animated(self):
        """Run with rich terminal animation."""
        from rich.console import Console
        from rich.live import Live

        self.console = Console()
        self.term_width = max(80, self.console.width)
        self.term_height = max(24, self.console.height)

        time_per_commit = self.duration / len(self.commits) if self.commits else 0
        frames_per_commit = max(1, int(time_per_commit * self.fps))

        try:
            first_commit = self.commits[0] if self.commits else None
            with Live(self._generate_frame(first_commit),
                     console=self.console, refresh_per_second=self.fps, screen=True) as live:
                for i, commit in enumerate(self.commits):
                    if not self.running:
                        break

                    self.current_commit_idx = i + 1
                    self.author_counts[commit.author] += 1

                    for f in commit.files_added:
                        self.file_state[f] = True
                    for f in commit.files_deleted:
                        if f in self.file_state:
                            del self.file_state[f]

                    buildings = self._get_buildings_from_files()

                    for name in list(self.buildings.keys()):
                        if name not in buildings:
                            del self.buildings[name]
                            if name in self.building_order:
                                self.building_order.remove(name)

                    for name, files in buildings.items():
                        if name not in self.buildings:
                            self.buildings[name] = Building(name=name, files=files, is_new=True, age=0)
                            self.building_order.append(name)
                        else:
                            self.buildings[name].files = files
                            self.buildings[name].is_new = False

                    for f in commit.files_added:
                        bld = self._get_building_for_file(f)
                        if bld and bld in self.buildings:
                            self.buildings[bld].window_flashes.append(
                                WindowFlash(author=commit.author, frames_remaining=self.window_duration, is_new=True)
                            )
                    for f in commit.files_modified:
                        bld = self._get_building_for_file(f)
                        if bld and bld in self.buildings:
                            self.buildings[bld].window_flashes.append(
                                WindowFlash(author=commit.author, frames_remaining=self.window_duration)
                            )
                    for f in commit.files_deleted:
                        bld = self._get_building_for_file(f)
                        if bld and bld in self.buildings:
                            self.buildings[bld].window_flashes.append(
                                WindowFlash(author=commit.author, frames_remaining=self.window_duration, is_deleted=True)
                            )

                    max_files = max((b.files for b in self.buildings.values()), default=1)
                    available_height = self.term_height - 18
                    if max_files > 0 and available_height > 0:
                        min_scale_needed = max_files / available_height
                        if min_scale_needed > self.target_scale:
                            self.target_scale = min_scale_needed

                    for _ in range(frames_per_commit):
                        if not self.running:
                            break

                        if self.scale < self.target_scale:
                            self.scale = min(self.scale * 1.05, self.target_scale)

                        for building in self.buildings.values():
                            building.window_flashes = [
                                WindowFlash(author=wf.author, frames_remaining=wf.frames_remaining - 1,
                                          is_new=wf.is_new, is_deleted=wf.is_deleted)
                                for wf in building.window_flashes
                                if wf.frames_remaining > 0
                            ]
                            building.age += 1

                        live.update(self._generate_frame(commit))
                        time.sleep(1.0 / self.fps)

                for _ in range(int(3 * self.fps)):
                    if not self.running:
                        break
                    live.update(self._generate_frame(self.commits[-1] if self.commits else None))
                    time.sleep(1.0 / self.fps)

        except Exception as e:
            if self.console:
                self.console.print(f"Error: {e}")
        finally:
            if self.console:
                self.console.print(self._generate_summary())

    def _get_building_for_file(self, filepath: str) -> Optional[str]:
        """Get building name for a file path."""
        parts = filepath.split('/')
        if len(parts) == 1:
            return 'root'
        return parts[0]

    def _generate_frame(self, commit: Optional[Commit]):
        """Generate a rich renderable frame."""
        from rich.text import Text
        from rich.panel import Panel
        from rich.style import Style

        self.term_width = shutil.get_terminal_size().columns
        self.term_height = shutil.get_terminal_size().lines

        if commit:
            time_of_day = self._get_time_of_day(commit.author_date, commit.author_tz_offset)
            date_str = commit.author_date.strftime('%Y-%m-%d')
            time_str = commit.author_date.strftime('%H:%M')
        else:
            time_of_day = 'day'
            date_str = 'N/A'
            time_str = 'N/A'

        lines = []

        # Header
        header = f" {date_str} {time_str} | {time_of_day.upper():^6} | Scale: 1 floor = {self.scale:.1f} files "
        lines.append(f"{'─' * 3}{header}{'─' * (self.term_width - len(header) - 7)}")

        # Sky
        sky_height = 4
        sky_chars = {'night': '✧·', 'dawn': '.  ', 'day': '   ', 'dusk': '.  '}
        sky_char = sky_chars.get(time_of_day, '   ')
        for i in range(sky_height):
            line = ""
            for _ in range(self.term_width // 2):
                line += sky_char
            lines.append(line[:self.term_width])

        # Buildings
        available_height = self.term_height - 18
        building_lines = self._render_buildings(available_height)
        lines.extend(building_lines)

        # Street
        lines.append('▀' * self.term_width)

        # Commit info
        if commit:
            short_msg = commit.message[:self.term_width - 25] if commit.message else ""
            commit_line = f"[{commit.short_sha}] {commit.author}: {short_msg}"
            lines.append(commit_line[:self.term_width])
        else:
            lines.append("")

        # Authors
        top_authors = sorted(self.author_counts.items(), key=lambda x: (-x[1], x[0]))[:10]
        author_parts = []
        for author, count in top_authors:
            is_current = commit and author == commit.author
            prefix = "▶" if is_current else " "
            short_name = author[:10]
            author_parts.append(f"{prefix}{short_name}:{count:>4}")
        author_line1 = " │ ".join(author_parts[:5])
        author_line2 = " │ ".join(author_parts[5:]) if len(author_parts) > 5 else ""
        lines.append("Builders: " + author_line1)
        if author_line2:
            lines.append("          " + author_line2)

        # Progress bar
        progress = self.current_commit_idx / len(self.commits) if self.commits else 0
        bar_width = min(50, self.term_width - 25)
        filled = int(bar_width * progress)
        bar = '█' * filled + '░' * (bar_width - filled)
        pct = int(progress * 100)
        lines.append(f"[{bar}] {self.current_commit_idx:>5}/{len(self.commits)} ({pct:>3}%)")

        content = Text()
        for line in lines:
            content.append(line + "\n")

        return Panel(content, title="Git Skyline", border_style="blue")

    def _render_buildings(self, max_height: int) -> list[str]:
        """Render buildings as ASCII art."""
        if not self.buildings:
            return [""] * max_height

        num_buildings = len(self.buildings)
        if num_buildings == 0:
            return [""] * max_height

        total_width = self.term_width - 2
        building_width = max(4, total_width // num_buildings - 1)

        building_data = []
        for name in self.building_order:
            if name in self.buildings:
                b = self.buildings[name]
                floors = math.ceil(b.files / self.scale) if self.scale > 0 else 1
                floors = min(floors, max_height)
                building_data.append((name, b.files, floors, b))

        if not building_data:
            return [""] * max_height

        max_floors = max(b[2] for b in building_data) if building_data else 0

        lines = []
        for floor_idx in range(max_floors, 0, -1):
            line = ""
            for name, files, floors, building in building_data:
                if floor_idx <= floors:
                    has_activity = any(wf.frames_remaining > self.window_duration // 2 for wf in building.window_flashes)
                    if floor_idx == floors:
                        if building.age < self.fps * 2:
                            char = '▓'  # Under construction
                        else:
                            char = '▄'
                    else:
                        if has_activity:
                            char = '█'
                        else:
                            char = '░' if floor_idx % 2 == 0 else '▒'
                    line += char * building_width + ' '
                else:
                    line += ' ' * building_width + ' '
            lines.append(line[:self.term_width])

        # Labels
        label_line = ""
        for name, files, floors, building in building_data:
            label = name[:building_width]
            label = label.center(building_width)
            label_line += label + ' '
        lines.append(label_line[:self.term_width])

        # File counts
        count_line = ""
        for name, files, floors, building in building_data:
            count_str = f"({files})"
            count_str = count_str.center(building_width)
            count_line += count_str + ' '
        lines.append(count_line[:self.term_width])

        return lines

    def _generate_summary(self):
        """Generate final summary."""
        from rich.panel import Panel
        from rich.text import Text

        content = Text()
        content.append("Summary\n\n", style="bold green")

        sorted_authors = sorted(self.all_time_authors.items(), key=lambda x: (-x[1], x[0]))[:10]
        content.append("Top Builders:\n", style="bold cyan")
        for author, count in sorted_authors:
            color = self.author_colors.get(author, 'white')
            content.append(f"  {author}: {count} commits\n", style=color)

        total_files = len(self.file_state)
        content.append(f"\nTotal: {total_files} files, {len(self.commits)} commits\n",
                      style="bold yellow")

        return Panel(content, title="Skyline Complete", border_style="green")


def main():
    parser = argparse.ArgumentParser(description='Visualize Git history as a city skyline')
    parser.add_argument('repo', help='Path to Git repository')
    parser.add_argument('--since', help='Start date (YYYY-MM-DD)')
    parser.add_argument('--until', help='End date (YYYY-MM-DD)')
    parser.add_argument('--duration', type=float, default=60, help='Animation duration in seconds')
    parser.add_argument('--fps', type=int, default=12, help='Frames per second')
    parser.add_argument('--plain', action='store_true', help='Plain text output')

    args = parser.parse_args()

    skyline = Skyline(
        repo_path=args.repo,
        since=args.since,
        until=args.until,
        duration=args.duration,
        fps=args.fps,
        plain=args.plain
    )

    skyline.run()


if __name__ == '__main__':
    main()
