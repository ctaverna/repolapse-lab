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
from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN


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
    construction_frames: int = 0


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

        # ANSI 256-color palette - bright, distinct colors
        colors = [
            'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'bright_red',
            'bright_green', 'bright_yellow', 'bright_blue', 'bright_magenta',
            'bright_cyan', 'orange1', 'chartreuse1', 'cyan1', 'magenta1',
            'gold1', 'deep_pink1', 'spring_green1', 'dodger_blue1'
        ]

        sorted_authors = sorted(self.all_time_authors.items(), key=lambda x: (-x[1], x[0]))
        for i, (author, _) in enumerate(sorted_authors[:20]):
            self.author_colors[author] = colors[i % len(colors)]

    def _get_buildings_from_files(self) -> dict[str, int]:
        """Convert file state to buildings."""
        if not self.file_state:
            return {}

        # Count files per top-level directory
        dir_counts: dict[str, int] = defaultdict(int)
        
        for filepath in self.file_state:
            parts = filepath.split('/')
            if len(parts) == 1:
                dir_counts['root'] += 1
            else:
                dir_counts[parts[0]] += 1

        if not dir_counts:
            return {}

        # Filter out build artifacts and hidden directories
        filtered = {k: v for k, v in dir_counts.items() 
                   if not k.startswith('.') and k not in ('vendor', 'Godeps', 'third_party')}
        
        # If we filtered everything, keep original
        if not filtered:
            filtered = dir_counts

        # Target 12-30 buildings
        total_files = sum(filtered.values())
        target_min, target_max = 12, 30
        
        # If we have many directories, merge smallest into "suburbs"
        if len(filtered) > target_max:
            sorted_dirs = sorted(filtered.items(), key=lambda x: -x[1])
            result = dict(sorted_dirs[:target_max-1])
            suburbs_count = sum(v for k, v in sorted_dirs[target_max-1:])
            if suburbs_count > 0:
                result['suburbs'] = suburbs_count
            return result
        
        return filtered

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
        # Calculate total frames needed
        total_frames = max(1, int(self.duration * self.fps))
        total_commits = len(self.commits)
        
        # Pre-calculate all building states and scale requirements
        file_history: list[dict[str, int]] = []
        max_files_history = []
        
        for commit in self.commits:
            for f in commit.files_added:
                self.file_state[f] = True
            for f in commit.files_deleted:
                if f in self.file_state:
                    del self.file_state[f]
            buildings = self._get_buildings_from_files()
            file_history.append(buildings)
        
        # Pre-calculate minimum scale needed at each commit
        available_height = 10
        min_scale_per_commit = []
        for buildings in file_history:
            max_files = max(buildings.values()) if buildings else 0
            needed = Decimal(str(max_files / available_height)) if max_files > 0 else Decimal('1')
            min_scale_per_commit.append(max(Decimal('1'), needed))
        
        # Compute the scale at each frame, ensuring max 25% growth per frame
        # Scale never decreases
        # IMPORTANT: Round DOWN to ensure displayed ratio is always ≤ 25%
        scale_at_frame = []
        self.scale = Decimal('1')
        prev_displayed = 1.0
        
        for frame_idx in range(total_frames):
            commit_idx = min(int((frame_idx / total_frames) * total_commits), total_commits - 1)
            needed_scale = min_scale_per_commit[commit_idx]
            
            # Scale must be at least needed, but can only grow 25% per frame
            if self.scale < needed_scale:
                # Grow by max 25%
                self.scale = self.scale * Decimal('1.25')
                # But don't exceed needed
                if self.scale > needed_scale:
                    self.scale = needed_scale
            
            # Round DOWN for display to ensure ratio <= 1.25
            display_scale = float(self.scale.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
            # But enforce: if this would cause ratio > 1.25, round down further
            if display_scale > prev_displayed * 1.25 + 0.0001:
                display_scale = float(Decimal(str(prev_displayed * 1.25)).quantize(Decimal('0.01'), rounding=ROUND_DOWN))
            scale_at_frame.append(display_scale)
            prev_displayed = display_scale
        
        # Create frame schedule - map each frame to a commit
        frame_to_commit = []
        for frame_idx in range(total_frames):
            commit_idx = min(int((frame_idx / total_frames) * total_commits), total_commits - 1)
            frame_to_commit.append(commit_idx)
        
        # Ensure last frame shows last commit
        frame_to_commit[-1] = total_commits - 1
        frame_to_commit[0] = 0
        
        # Generate frames
        prev_commit_idx = -1
        for frame_idx, commit_idx in enumerate(frame_to_commit):
            commit = self.commits[commit_idx]
            buildings = file_history[commit_idx]
            self.scale = scale_at_frame[frame_idx]
            
            # Update author counts when we advance commits
            if commit_idx > prev_commit_idx:
                for i in range(prev_commit_idx + 1, commit_idx + 1):
                    self.author_counts[self.commits[i].author] += 1
                prev_commit_idx = commit_idx
            
            self.current_commit_idx = commit_idx + 1
            self._print_plain_frame(commit, buildings)
        
        self._print_plain_summary()

    def _print_plain_frame(self, commit: Commit, buildings: dict[str, int]):
        """Print a frame in plain mode."""
        print(f"FRAME {self.frame_count + 1} COMMIT {self.current_commit_idx}/{len(self.commits)} "
              f"{commit.author_date.strftime('%Y-%m-%d')} {commit.short_sha}")
        # Round to 2 decimal places for display
        display_scale = float(Decimal(str(self.scale)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
        print(f"SCALE {display_scale:.2f}")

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

        # Calculate frames needed
        total_frames = int(self.duration * self.fps)
        total_commits = len(self.commits)
        
        # Map frames to commits proportionally
        frame_to_commit = []
        for frame_idx in range(total_frames):
            commit_idx = min(int((frame_idx / total_frames) * total_commits), total_commits - 1)
            frame_to_commit.append(commit_idx)
        
        try:
            first_commit = self.commits[0] if self.commits else None
            with Live(self._generate_frame(first_commit),
                     console=self.console, refresh_per_second=self.fps, screen=True) as live:
                prev_commit_idx = -1
                
                for frame_idx, commit_idx in enumerate(frame_to_commit):
                    if not self.running:
                        break

                    commit = self.commits[commit_idx]
                    self.current_commit_idx = commit_idx + 1
                    
                    # Apply all commits from prev to current
                    if commit_idx > prev_commit_idx:
                        for i in range(prev_commit_idx + 1, commit_idx + 1):
                            c = self.commits[i]
                            self.author_counts[c.author] += 1
                            
                            for f in c.files_added:
                                self.file_state[f] = True
                            for f in c.files_deleted:
                                if f in self.file_state:
                                    del self.file_state[f]
                            
                            # Update buildings and flashes
                            buildings = self._get_buildings_from_files()
                            self._update_buildings(buildings, c)
                        
                        prev_commit_idx = commit_idx
                    
                    # Update scale
                    self._update_scale()
                    
                    # Age buildings
                    for building in self.buildings.values():
                        building.age += 1
                        building.window_flashes = [
                            WindowFlash(author=wf.author, frames_remaining=wf.frames_remaining - 1,
                                       is_new=wf.is_new, is_deleted=wf.is_deleted)
                            for wf in building.window_flashes
                            if wf.frames_remaining > 0
                        ]
                        if building.construction_frames > 0:
                            building.construction_frames -= 1

                    live.update(self._generate_frame(commit))
                    time.sleep(1.0 / self.fps)

                # End pause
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

    def _update_buildings(self, buildings: dict[str, int], commit: Commit):
        """Update building states for a commit."""
        # Remove buildings that no longer exist
        for name in list(self.buildings.keys()):
            if name not in buildings:
                del self.buildings[name]
                if name in self.building_order:
                    self.building_order.remove(name)

        # Add or update buildings
        for name, files in buildings.items():
            if name not in self.buildings:
                self.buildings[name] = Building(
                    name=name, files=files, is_new=True, age=0,
                    construction_frames=self.fps * 2  # 2 seconds of construction
                )
                self.building_order.append(name)
            else:
                self.buildings[name].files = files

        # Add window flashes for this commit
        for f in commit.files_added:
            bld = self._get_building_for_file(f, buildings)
            if bld and bld in self.buildings:
                self.buildings[bld].window_flashes.append(
                    WindowFlash(author=commit.author, frames_remaining=self.window_duration, is_new=True)
                )
        for f in commit.files_modified:
            bld = self._get_building_for_file(f, buildings)
            if bld and bld in self.buildings:
                self.buildings[bld].window_flashes.append(
                    WindowFlash(author=commit.author, frames_remaining=self.window_duration)
                )
        for f in commit.files_deleted:
            bld = self._get_building_for_file(f, buildings)
            if bld and bld in self.buildings:
                self.buildings[bld].window_flashes.append(
                    WindowFlash(author=commit.author, frames_remaining=self.window_duration, is_deleted=True)
                )

    def _get_building_for_file(self, filepath: str, buildings: dict[str, int]) -> Optional[str]:
        """Get building name for a file path."""
        parts = filepath.split('/')
        if len(parts) == 1:
            return 'root' if 'root' in buildings else None
        return parts[0] if parts[0] in buildings else None

    def _update_scale(self):
        """Update scale for camera zoom-out effect."""
        max_files = max((b.files for b in self.buildings.values()), default=1)
        available_height = self.term_height - 15
        if max_files > 0 and available_height > 0:
            min_scale_needed = max_files / available_height
            self.target_scale = max(self.target_scale, min_scale_needed)
        
        # Gradually adjust scale (max 25% per frame)
        if self.scale < self.target_scale:
            self.scale = min(self.scale * 1.25, self.target_scale)

    def _generate_frame(self, commit: Optional[Commit]):
        """Generate a rich renderable frame."""
        from rich.text import Text
        from rich.panel import Panel
        from rich.style import Style
        from rich.align import Align
        from rich.console import Group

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

        elements = []

        # Large date display
        from rich.text import Text
        date_display = Text()
        date_display.append(f"  {date_str}  ", style="bold reverse")
        date_display.append(f" {time_str} ", style="reverse")
        date_display.append(f"  {time_of_day.upper():^6}  ", style="dim")
        date_display.append(f" Scale: 1 floor = {self.scale:.1f} files", style="cyan")
        elements.append(Align.center(date_display))

        # Sky
        sky = self._render_sky(time_of_day)
        elements.append(sky)

        # Buildings
        building_area = self._render_buildings()
        elements.append(building_area)

        # Street
        street = Text()
        street.append("▀" * self.term_width, style="bold white on grey37")
        elements.append(street)

        # Commit ticker
        if commit:
            ticker = Text()
            ticker.append(f"[{commit.short_sha}] ", style="bold cyan")
            author_color = self.author_colors.get(commit.author, "white")
            ticker.append(f"{commit.author}: ", style=author_color)
            short_msg = commit.message[:self.term_width - 30] if commit.message else ""
            ticker.append(short_msg)
            elements.append(ticker)
        else:
            elements.append(Text())

        # Authors billboard
        billboard = self._render_billboard(commit)
        elements.append(billboard)

        # Progress bar
        progress = Text()
        progress_pct = self.current_commit_idx / len(self.commits) if self.commits else 0
        bar_width = min(40, self.term_width - 30)
        filled = int(bar_width * progress_pct)
        bar = '█' * filled + '░' * (bar_width - filled)
        pct = int(progress_pct * 100)
        progress.append(f"[{bar}] {self.current_commit_idx:>5}/{len(self.commits)} ({pct:>3}%)")
        elements.append(Align.center(progress))

        return Panel(Group(*elements), title="Git Skyline", border_style="blue")

    def _render_sky(self, time_of_day: str):
        """Render the sky based on time of day."""
        from rich.text import Text
        sky = Text()
        sky_height = 3
        
        if time_of_day == 'night':
            # Night sky with stars
            import random
            for row in range(sky_height):
                line = ""
                for col in range(self.term_width):
                    # Sparse random stars
                    if random.random() < 0.03:
                        line += random.choice(['·', '✦', '✧', '∘'])
                    else:
                        line += ' '
                if row < sky_height - 1:
                    line += '\n'
                sky.append(line, style="bold white on dark_blue")
        
        elif time_of_day == 'dawn':
            # Dawn gradient
            colors = ['grey93', 'misty_rose1', 'light_goldenrod1', 'light_goldenrod2']
            for row in range(sky_height):
                style = colors[min(row, len(colors) - 1)]
                sky.append(' ' * self.term_width + '\n', style=f"on {style}")
        
        elif time_of_day == 'dusk':
            # Dusk gradient
            colors = ['sunset_orange', 'dark_orange', 'orange_red', 'dark_blue']
            for row in range(sky_height):
                style = colors[min(row, len(colors) - 1)]
                sky.append(' ' * self.term_width + '\n', style=f"on {style}")
        
        else:  # day
            # Clear blue sky
            for row in range(sky_height):
                sky.append(' ' * self.term_width + '\n', style="on light_sky_blue1")
        
        return sky

    def _render_buildings(self):
        """Render buildings with windows and colors."""
        from rich.text import Text
        if not self.buildings:
            return Text()
        
        num_buildings = len(self.building_order)
        if num_buildings == 0:
            return Text()

        available_height = max(8, self.term_height - 18)
        
        # Make buildings wider so labels fit
        building_width = max(6, min(20, (self.term_width - 2) // max(num_buildings, 1) - 1))
        
        building_data = []
        for name in self.building_order:
            if name in self.buildings:
                b = self.buildings[name]
                floors = math.ceil(b.files / self.scale) if self.scale > 0 else 1
                floors = min(floors, available_height)
                building_data.append((name, b.files, floors, b))
        
        if not building_data:
            return Text()
        
        max_floors = max(b[2] for b in building_data) if building_data else 0
        
        lines = Text()
        for floor_idx in range(max_floors, 0, -1):
            for name, files, floors, building in building_data:
                if floor_idx <= floors:
                    # Get window flashes for color
                    active_flash = None
                    for wf in building.window_flashes:
                        if wf.frames_remaining > self.window_duration // 3:
                            active_flash = wf
                            break
                    
                    # Window pattern with color
                    color = self.author_colors.get(active_flash.author, 'white') if active_flash else None
                    
                    # Construction or normal building
                    if building.construction_frames > 0:
                        # Construction site: scaffolding
                        if floor_idx == floors:
                            char = '┬'
                        else:
                            char = '│'
                        if color:
                            lines.append(char * building_width, style=color)
                        else:
                            lines.append(char * building_width, style="yellow")
                    else:
                        # Normal building: windows
                        win_pattern = '░░█ '
                        win_count = building_width // 4
                        remainder = building_width % 4
                        line_text = win_pattern * win_count + '░' * remainder
                        
                        # Roof
                        if floor_idx == floors:
                            line_text = '▄' * building_width
                            lines.append(line_text + ' ', style="white")
                        elif active_flash and color:
                            # Lit windows
                            lines.append(line_text + ' ', style=f"bold {color}")
                        else:
                            lines.append(line_text + ' ', style="grey70")
                else:
                    lines.append(' ' * (building_width + 1))
            lines.append('\n')
        
        # Labels - use unique short names
        for name, files, floors, building in building_data:
            # Shorten label to fit
            label = name[:building_width]
            label = label.center(building_width)
            lines.append(label + ' ', style="bold white")
        lines.append('\n')
        
        return lines

    def _render_billboard(self, commit: Optional[Commit]):
        """Render the billboard with top authors."""
        from rich.text import Text
        billboard = Text()
        
        top_authors = sorted(self.author_counts.items(), key=lambda x: (-x[1], x[0]))[:10]
        
        # Two columns of 5 authors each
        author_lines = []
        for i, (author, count) in enumerate(top_authors):
            is_current = commit and author == commit.author
            color = self.author_colors.get(author, 'white')
            
            # Shorten name if needed
            display_name = author[:12]
            prefix = "▶ " if is_current else "  "
            author_text = Text()
            author_text.append(prefix, style="bold yellow" if is_current else "dim")
            author_text.append(f"{display_name}", style=f"bold {color}" if is_current else color)
            author_text.append(f":{count:>4}", style="bold" if is_current else "dim")
            author_lines.append(author_text)
        
        # Arrange in 2 columns
        line1 = Text()
        line1.append("Builders: ")
        for i in range(min(5, len(author_lines))):
            line1.append(author_lines[i])
            line1.append(" │ ")
        billboard.append(line1)
        
        if len(author_lines) > 5:
            line2 = Text()
            line2.append("          ")
            for i in range(5, len(author_lines)):
                line2.append(author_lines[i])
                line2.append(" │ ")
            billboard.append('\n')
            billboard.append(line2)
        
        return billboard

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
