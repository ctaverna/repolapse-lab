#!/usr/bin/env python3
"""
skyline.py - Replay a Git repository's history as an animated city skyline.

Every directory becomes a building, windows light up where work happens,
and the city grows as the codebase evolves.

Author: 
Date: 2025

Usage:
    uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD]
        [--duration SECONDS] [--fps N] [--plain] [--limit N]
"""

# Script metadata block (PEP 723)
"""
/// script
requires-python = ">=3.12"
dependencies = [
    "rich>=13.0.0",
]
///
"""

import sys
import os
import subprocess
import argparse
import math
import time
import json
from datetime import datetime
from typing import List, Dict, Optional, Any
from collections import defaultdict
from dataclasses import dataclass, field
import random
import signal


# ANSI color codes for terminal output
class TermColor:
    RESET = '\033[0m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    
    # Foreground colors
    BLACK = '\033[30m'
    RED = '\033[31m'
    GREEN = '\033[32m'
    YELLOW = '\033[33m'
    BLUE = '\033[34m'
    MAGENTA = '\033[35m'
    CYAN = '\033[36m'
    WHITE = '\033[37m'
    BRIGHT_RED = '\033[91m'
    BRIGHT_GREEN = '\033[92m'
    BRIGHT_YELLOW = '\033[93m'
    BRIGHT_BLUE = '\033[94m'
    BRIGHT_MAGENTA = '\033[95m'
    BRIGHT_CYAN = '\033[96m'


@dataclass
class Author:
    """Represents a commit author."""
    name: str
    commit_count: int = 0
    color: str = TermColor.WHITE


@dataclass
class Building:
    """Represents a building (directory) in the skyline."""
    name: str
    file_count: int = 0
    floors: int = 0
    windows: List[bool] = field(default_factory=list)
    construction: bool = False
    demolition: bool = False


@dataclass 
class Commit:
    """Represents a git commit."""
    hash: str
    short_hash: str
    author_name: str
    author_date: datetime
    message: str


class GitReader:
    """Read git history efficiently."""
    
    def __init__(self, repo_path: str):
        self.repo_path = repo_path
    
    def get_commits(self, since: Optional[str] = None, until: Optional[str] = None, 
                   limit: Optional[int] = None) -> List[Commit]:
        """Get commit metadata efficiently."""
        cmd = ["git", "-C", self.repo_path, "log", "--reverse", "--format=%H|%h|%aN|%ai|%s"]
        
        if since:
            cmd.append(f"--since={since}")
        if until:
            cmd.append(f"--until={until}")
        if limit:
            cmd.append(f"-n{limit}")
        cmd.append("HEAD")
        
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as e:
            print(f"Git error: {e.stderr}", file=sys.stderr)
            sys.exit(1)
        
        commits = []
        for line in result.stdout.strip().split('\n'):
            if not line.strip():
                continue
            
            parts = line.split('|', 4)
            if len(parts) < 5:
                continue
            
            hash_full, hash_short, author_name, date_str, message = parts
            
            # Parse date (handle multiple formats)
            try:
                # Common format: 2012-03-27 00:17:50 -0400
                if ' ' in date_str:
                    date_part, time_part, tz_part = date_str.split()
                    dt_str = f"{date_part}T{time_part}{tz_part}"
                    dt = datetime.fromisoformat(dt_str)
                else:
                    dt = datetime.fromisoformat(date_str)
            except Exception:
                # Fallback
                dt = datetime.now()
            
            commits.append(Commit(
                hash=hash_full,
                short_hash=hash_short,
                author_name=author_name.strip(),
                author_date=dt,
                message=message.strip()
            ))
        
        return commits
    
    def get_files_at_commit(self, commit_hash: str) -> List[str]:
        """Get all files at a specific commit."""
        cmd = ["git", "-C", self.repo_path, "ls-tree", "-r", "--name-only", commit_hash]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            return []
        return [f.strip() for f in result.stdout.split('\n') if f.strip()]


class SkylineEngine:
    """Main simulation engine for the skyline visualization."""
    
    def __init__(self, repo_path: str):
        self.reader = GitReader(repo_path)
        self.commits: List[Commit] = []
        
        # Current state
        self.files_by_dir = defaultdict(set)  # directory -> set of files
        self.authors: Dict[str, Author] = {}
        self.author_colors = [
            TermColor.BRIGHT_RED, TermColor.BRIGHT_GREEN, TermColor.BRIGHT_YELLOW,
            TermColor.BRIGHT_BLUE, TermColor.BRIGHT_MAGENTA, TermColor.BRIGHT_CYAN,
            TermColor.RED, TermColor.GREEN, TermColor.YELLOW, TermColor.CYAN
        ]
        self.scale = 1  # files per floor
        self.current_commit_idx = 0
        
        # Building grouping parameters
        self.target_building_count = 20  # Aim for 12-30 buildings
        self.min_building_size = 10  # Minimum files to be standalone building
        
        # Window states
        self.window_decay_rate = 0.1  # Chance a lit window goes dark each frame
    
    def load_commits(self, since: Optional[str] = None, until: Optional[str] = None, 
                    limit: Optional[int] = None):
        """Load commits from repository."""
        print(f"Loading commits...", file=sys.stderr)
        self.commits = self.reader.get_commits(since, until, limit)
        print(f"Loaded {len(self.commits)} commits", file=sys.stderr)
    
    def _get_dir_from_path(self, filepath: str) -> str:
        """Extract top-level directory from file path."""
        if '/' in filepath:
            return filepath.split('/')[0]
        return "root"
    
    def process_up_to_commit(self, commit_idx: int, animation_time: float = 0.0) -> Dict[str, Any]:
        """Process all commits up to given index."""
        # Process commits in range
        start_idx = self.current_commit_idx
        for i in range(start_idx, min(commit_idx, len(self.commits))):
            commit = self.commits[i]
            
            # Update author statistics
            if commit.author_name not in self.authors:
                color_idx = len(self.authors) % len(self.author_colors)
                self.authors[commit.author_name] = Author(
                    name=commit.author_name,
                    color=self.author_colors[color_idx]
                )
            author = self.authors[commit.author_name]
            author.commit_count += 1
            
            # Get files at this commit
            files = self.reader.get_files_at_commit(commit.hash)
            
            # Update directory tracking
            current_dirs = set()
            for f in files:
                dir_name = self._get_dir_from_path(f)
                self.files_by_dir[dir_name].add(f)
                current_dirs.add(dir_name)
            
            # Remove directories that are now empty
            for dir_name in list(self.files_by_dir.keys()):
                if dir_name not in current_dirs:
                    self.files_by_dir.pop(dir_name, None)
        
        self.current_commit_idx = min(commit_idx, len(self.commits))
        
        # Create frame data for current state
        return self._create_frame_data(commit_idx - 1 if commit_idx > 0 else 0, animation_time)
    
    def _create_frame_data(self, commit_idx: int, animation_time: float) -> Dict[str, Any]:
        """Create frame data for current state."""
        if not self.commits:
            return {
                "commit_index": 0,
                "total_commits": 0,
                "scale": self.scale,
                "buildings": [],
                "authors": [],
                "current_author": None,
                "commit_date": datetime.now(),
                "commit_hash": "",
                "commit_message": ""
            }
        
        commit = self.commits[commit_idx] if commit_idx < len(self.commits) else self.commits[-1]
        
        # Create buildings based on current directory structure
        buildings = self._create_buildings(animation_time)
        
        # Update scale based on tallest building
        if buildings:
            max_files = max(b.file_count for b in buildings)
            self._update_scale(max_files)
            
            # Update floors with new scale
            for b in buildings:
                b.floors = math.ceil(b.file_count / self.scale) if self.scale > 0 else 0
                # Initialize windows if needed
                if len(b.windows) != b.floors * 3:
                    b.windows = [False] * (b.floors * 3)
                # Randomly light some windows based on file count
                if b.file_count > 0:
                    for i in range(len(b.windows)):
                        if not b.windows[i] and random.random() < 0.05:
                            b.windows[i] = True
                        elif b.windows[i] and random.random() < self.window_decay_rate:
                            b.windows[i] = False
        
        # Get top authors (most commits)
        top_authors = sorted(self.authors.values(), 
                           key=lambda a: a.commit_count, 
                           reverse=True)[:10]
        
        return {
            "commit_index": commit_idx + 1,
            "total_commits": len(self.commits),
            "scale": self.scale,
            "buildings": buildings,
            "top_authors": top_authors,
            "current_author": commit.author_name,
            "commit_date": commit.author_date,
            "commit_hash": commit.short_hash,
            "commit_message": commit.message[:100] + ("..." if len(commit.message) > 100 else "")
        }
    
    def _create_buildings(self, animation_time: float) -> List[Building]:
        """Create buildings from directories, grouping small ones."""
        dir_sizes = {dir_name: len(files) for dir_name, files in self.files_by_dir.items()}
        
        if not dir_sizes:
            return []
        
        # Sort directories by size (largest first)
        sorted_dirs = sorted(dir_sizes.items(), key=lambda x: x[1], reverse=True)
        
        buildings_dict = {}
        
        # Always include largest directories as standalone buildings
        num_standalone = min(self.target_building_count - 1, len(sorted_dirs))
        for i in range(num_standalone):
            dir_name, size = sorted_dirs[i]
            if size >= self.min_building_size:
                buildings_dict[dir_name] = Building(
                    name=dir_name,
                    file_count=size,
                    floors=math.ceil(size / self.scale) if self.scale > 0 else 0,
                    construction=(size < self.min_building_size * 2)
                )
        
        # Group remaining small directories
        remaining = sorted_dirs[num_standalone:]
        if remaining:
            # Group by first letter for readability
            groups = defaultdict(list)
            for dir_name, size in remaining:
                if dir_name:
                    prefix = dir_name[0].lower()
                else:
                    prefix = "other"
                groups[prefix].append((dir_name, size))
            
            for prefix, dirs in groups.items():
                total_files = sum(size for _, size in dirs)
                if total_files > 0:
                    if len(dirs) > 1:
                        # Create grouped building
                        name = f"{prefix}_group"
                        members = [d[0] for d in dirs if d[0]]
                        buildings_dict[name] = Building(
                            name=name,
                            file_count=total_files,
                            floors=math.ceil(total_files / self.scale) if self.scale > 0 else 0
                        )
                    else:
                        # Single directory, use its name
                        dir_name = dirs[0][0]
                        buildings_dict[dir_name] = Building(
                            name=dir_name,
                            file_count=total_files,
                            floors=math.ceil(total_files / self.scale) if self.scale > 0 else 0,
                            construction=(total_files < self.min_building_size)
                        )
        
        # Mark empty directories for demolition
        for building in buildings_dict.values():
            if building.file_count == 0 and not building.demolition:
                building.demolition = True
        
        return list(buildings_dict.values())
    
    def _update_scale(self, max_files: int):
        """Update files per floor scale. Only increases, never decreases."""
        if max_files == 0:
            return
        
        target_max_floors = 15  # Aim for maximum 15 floors tall
        needed_scale = max(1, math.ceil(max_files / target_max_floors))
        
        # Only increase scale, and limit growth to 25% per update
        if needed_scale > self.scale:
            max_increase = math.ceil(self.scale * 1.25)
            self.scale = min(needed_scale, max_increase)
    
    def get_final_summary(self) -> Dict[str, Any]:
        """Get summary after processing all commits."""
        # Process all commits
        frame_data = self.process_up_to_commit(len(self.commits), 0.0)
        
        # Count total files across all buildings
        total_files = sum(b.file_count for b in frame_data["buildings"])
        
        # Get all authors sorted by commit count, then name
        all_authors = sorted(self.authors.items(), 
                           key=lambda x: (-x[1].commit_count, x[0]))
        
        return {
            "total_files": total_files,
            "total_commits": len(self.commits),
            "final_scale": self.scale,
            "building_count": len(frame_data["buildings"]),
            "authors": [(name, author.commit_count) for name, author in all_authors]
        }


class SkylineRenderer:
    """Handle rendering in both plain and terminal modes."""
    
    def __init__(self, plain_mode: bool = False, fps: int = 12, use_ansi: bool = True):
        self.plain_mode = plain_mode
        self.fps = fps
        self.frame_time = 1.0 / fps
        self.current_frame = 0
        self.use_ansi = use_ansi and not plain_mode
        self.term_width = 80
        self.term_height = 24
    
    def _colorize(self, text: str, color: str) -> str:
        """Apply ANSI color if enabled."""
        if self.use_ansi:
            return f"{color}{text}{TermColor.RESET}"
        return text
    
    def render_plain_frame(self, frame_data: Dict[str, Any]) -> str:
        """Render frame in plain text format (for --plain mode)."""
        self.current_frame += 1
        
        output_lines = []
        
        # Frame header
        output_lines.append(f"FRAME {self.current_frame} COMMIT {frame_data['commit_index']}/{frame_data['total_commits']} "
                         f"{frame_data['commit_date'].strftime('%Y-%m-%d')} {frame_data['commit_hash']}")
        
        # Scale
        output_lines.append(f"SCALE {frame_data['scale']}")
        
        # Buildings
        for building in sorted(frame_data['buildings'], key=lambda b: b.name):
            output_lines.append(f"BUILDING {building.name}\t{building.file_count}\t{building.floors}")
        
        # Top authors
        for author in frame_data['top_authors'][:10]:
            output_lines.append(f"AUTHOR {author.name}\t{author.commit_count}")
        
        # Empty line separator
        output_lines.append("")
        
        return "\n".join(output_lines)
    
    def render_terminal_frame(self, frame_data: Dict[str, Any]) -> str:
        """Render frame for terminal display with basic ASCII art."""
        self.current_frame += 1
        
        # Try to get terminal dimensions
        try:
            import shutil
            self.term_width, self.term_height = shutil.get_terminal_size()
        except:
            pass  # Use defaults
        
        lines = []
        
        # Header with frame number
        header_text = f" Git Skyline - Frame {self.current_frame} "
        header = self._colorize(header_text, TermColor.BOLD)
        lines.append(header.center(self.term_width, '='))
        
        # Commit information
        date_str = frame_data['commit_date'].strftime('%Y-%m-%d %H:%M')
        commit_line = f"Commit {frame_data['commit_index']}/{frame_data['total_commits']} | {date_str} | {frame_data['commit_hash']}"
        lines.append(commit_line)
        
        # Scale and statistics
        stats_line = f"Scale: 1 floor = {frame_data['scale']} files | "
        stats_line += f"Buildings: {len(frame_data['buildings'])}"
        lines.append(stats_line)
        
        # Commit message (truncated)
        msg = frame_data['commit_message']
        if len(msg) > self.term_width - 4:
            msg = msg[:self.term_width - 7] + "..."
        lines.append(f"> {msg}")
        
        lines.append("")  # Blank line
        
        # Draw skyline
        buildings = frame_data['buildings']
        if buildings:
            # Limit number of buildings to fit screen
            display_buildings = buildings[:min(30, len(buildings))]
            
            # Calculate maximum floors for scaling
            max_floors = max(b.floors for b in display_buildings) if display_buildings else 0
            skyline_height = min(12, max_floors, self.term_height - 15)
            
            if skyline_height > 0:
                # Draw from top to bottom
                for level in range(skyline_height - 1, -1, -1):
                    row_parts = []
                    for building in display_buildings:
                        if building.floors > level:
                            # Draw building at this level
                            window_start = level * 3
                            windows = []
                            for i in range(3):
                                idx = window_start + i
                                if idx < len(building.windows):
                                    if building.windows[idx]:
                                        windows.append(self._colorize('█', TermColor.BRIGHT_YELLOW))
                                    else:
                                        windows.append('□')
                                else:
                                    windows.append(' ')
                            
                            if building.construction:
                                row_parts.append(self._colorize('[++]', TermColor.YELLOW))
                            elif building.demolition:
                                row_parts.append(self._colorize('[XX]', TermColor.RED))
                            else:
                                row_parts.append(f'[{ "".join(windows) }]')
                        else:
                            row_parts.append('    ')
                    
                    # Join with single space if room, otherwise concatenate
                    if self.term_width >= len(''.join(row_parts)) + len(row_parts) - 1:
                        lines.append(' '.join(row_parts))
                    else:
                        lines.append(''.join(row_parts))
                
                # Building labels (truncated)
                labels = []
                for building in display_buildings:
                    label = building.name[:4]
                    if len(label) < 4:
                        label = label + ' ' * (4 - len(label))
                    labels.append(label)
                
                if self.term_width >= len(''.join(labels)) + len(labels) - 1:
                    lines.append(' '.join(labels))
                else:
                    lines.append(''.join(labels))
            else:
                lines.append("No buildings yet (city under construction)...")
        else:
            lines.append("No buildings yet...")
        
        lines.append("")  # Blank line
        
        # Authors section
        lines.append(self._colorize("Top Contributors:", TermColor.BOLD))
        
        top_authors = frame_data['top_authors'][:5]
        for i, author in enumerate(top_authors):
            # Highlight current author
            is_current = author.name == frame_data['current_author']
            indicator = "▶" if is_current else " "
            
            # Format author line with color
            author_color = author.color if self.use_ansi else ""
            author_reset = TermColor.RESET if self.use_ansi else ""
            
            author_line = f"{indicator} {author_color}{author.name[:25]:25}{author_reset} {author.commit_count:4} commits"
            
            if is_current and self.use_ansi:
                author_line = self._colorize(author_line, TermColor.BOLD)
            
            lines.append(author_line)
        
        if frame_data['current_author'] and frame_data['current_author'] not in [a.name for a in top_authors]:
            lines.append(f"{self._colorize('Currently working:', TermColor.DIM)} {frame_data['current_author']}")
        
        return "\n".join(lines)
    
    def render_summary(self, summary: Dict[str, Any]) -> str:
        """Render final summary."""
        if self.plain_mode:
            output = ["SUMMARY"]
            for author_name, count in summary['authors']:
                output.append(f"AUTHOR {author_name}\t{count}")
            output.append(f"TOTAL files={summary['total_files']} commits={summary['total_commits']}")
            return "\n".join(output)
        else:
            lines = []
            lines.append(self._colorize("=" * self.term_width, TermColor.BOLD))
            lines.append(self._colorize(" FINAL SUMMARY ", TermColor.BOLD).center(self.term_width, ' '))
            lines.append(self._colorize("=" * self.term_width, TermColor.BOLD))
            
            lines.append(f"Total commits processed: {summary['total_commits']}")
            lines.append(f"Files in final repository: {summary['total_files']}")
            lines.append(f"Buildings in final city: {summary['building_count']}")
            lines.append(f"Final scale: 1 floor = {summary['final_scale']} files")
            
            lines.append("")
            lines.append(self._colorize("All Contributors:", TermColor.BOLD))
            
            for i, (author_name, count) in enumerate(summary['authors'][:15]):
                rank = f"{i+1:2}."
                lines.append(f"  {rank} {author_name[:30]:30} {count:6} commits")
            
            if len(summary['authors']) > 15:
                lines.append(f"  ... and {len(summary['authors']) - 15} more contributors")
            
            return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Replay a Git repository's history as an animated city skyline.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # 60-second animation of Go history up to Go 1.0
  uv run skyline.py ./go --until=2012-03-28 --duration=60
  
  # Plain text output for verification
  uv run skyline.py ./go --until=2012-03-28 --duration=10 --plain --limit=100
  
  # Quick test with 50 commits
  uv run skyline.py ./go --limit=50 --duration=5 --fps=10
        """
    )
    
    parser.add_argument("repo", help="Path to Git repository")
    parser.add_argument("--since", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--until", help="End date (YYYY-MM-DD)")
    parser.add_argument("--duration", type=float, default=60.0, 
                       help="Animation duration in seconds (default: 60)")
    parser.add_argument("--fps", type=int, default=12,
                       help="Frames per second (default: 12)")
    parser.add_argument("--plain", action="store_true",
                       help="Plain text output mode (no animation)")
    parser.add_argument("--limit", type=int, 
                       help="Limit number of commits (for testing)")
    
    args = parser.parse_args()
    
    # Validate repository exists
    if not os.path.exists(args.repo):
        print(f"Error: Directory '{args.repo}' does not exist", file=sys.stderr)
        sys.exit(1)
    
    git_dir = os.path.join(args.repo, ".git")
    if not os.path.exists(git_dir):
        print(f"Error: '{args.repo}' is not a git repository", file=sys.stderr)
        sys.exit(1)
    
    # Determine output mode
    plain_mode = args.plain or not sys.stdout.isatty()
    
    try:
        # Initialize engine and renderer
        engine = SkylineEngine(args.repo)
        renderer = SkylineRenderer(plain_mode, args.fps, use_ansi=True)
        
        # Load commits
        engine.load_commits(args.since, args.until, args.limit)
        
        if not engine.commits:
            print("Error: No commits found in the specified range", file=sys.stderr)
            sys.exit(1)
        
        # Calculate animation timing
        total_frames = int(args.duration * args.fps)
        commits_per_frame = max(1.0, len(engine.commits) / total_frames)
        
        print(f"Animating {len(engine.commits)} commits over {args.duration}s "
              f"({total_frames} frames @ {args.fps}fps)", file=sys.stderr)
        
        # Set up Ctrl+C handler
        def handle_interrupt(signum, frame):
            print(f"\n\nAnimation interrupted at frame {renderer.current_frame}", file=sys.stderr)
            sys.exit(0)
        
        signal.signal(signal.SIGINT, handle_interrupt)
        
        # Main animation loop
        animation_time = 0.0
        
        for frame_idx in range(total_frames + 1):  # +1 ensures we show final state
            # Calculate which commit we're at
            commit_idx = min(int(frame_idx * commits_per_frame), len(engine.commits))
            
            # Get frame data for current state
            frame_data = engine.process_up_to_commit(commit_idx, animation_time)
            
            # Render frame
            if plain_mode:
                output = renderer.render_plain_frame(frame_data)
                print(output)
            else:
                output = renderer.render_terminal_frame(frame_data)
                print("\033[2J\033[H", end="")  # Clear screen
                print(output)
                
                # Sleep between frames (except last one)
                if frame_idx < total_frames:
                    time.sleep(renderer.frame_time)
            
            animation_time += renderer.frame_time
            
            # Stop if we've processed all commits
            if commit_idx >= len(engine.commits):
                break
        
        # Show final summary
        summary = engine.get_final_summary()
        summary_output = renderer.render_summary(summary)
        
        print("\n" + summary_output)
        
        # Pause at end if interactive
        if not plain_mode:
            print("\n" + "=" * renderer.term_width)
            print("Animation complete. Press Ctrl+C to exit.")
            try:
                time.sleep(5.0)  # Show final state for 5 seconds
            except KeyboardInterrupt:
                pass
            
    except KeyboardInterrupt:
        print("\nExiting...", file=sys.stderr)
    except Exception as e:
        print(f"Error: {str(e)}", file=sys.stderr)
        if not plain_mode:
            print("\nDebug info: ", file=sys.stderr)
            import traceback
            traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()