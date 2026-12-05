"""
skyline.py - Visualize a Git repository's history as an animated city skyline

Usage:
    uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD] \
        [--duration SECONDS] [--fps N] [--plain]
"""

import os
import sys
import subprocess
import time
import math
import argparse
import signal
from collections import defaultdict, Counter
from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional, Set
import json

# PEP 723 metadata for uv
# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "rich>=13.0.0",
# ]
# ///

try:
    from rich.console import Console
    from rich.color import Color
    from rich.style import Style
    from rich.live import Live
    from rich.panel import Panel
    from rich.text import Text
    from rich.layout import Layout
    import rich.box
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


# Constants
MIN_BUILDINGS = 12
MAX_BUILDINGS = 30
DEFAULT_DURATION = 60
DEFAULT_FPS = 12
INITIAL_SCALE = 20  # files per floor
MAX_SCALE_INCREASE = 1.25  # 25% max increase per frame
AUTHOR_COLORS = [
    "#FF5733", "#33FF57", "#3357FF", "#F3FF33", "#FF33F3",
    "#33FFF3", "#8A2BE2", "#FF7F50", "#6495ED", "#DC143C",
    "#00FFFF", "#FF00FF", "#FFFF00", "#0000FF", "#00FF00",
    "#FF0000", "#008080", "#800080", "#808000", "#008000"
]


@dataclass
class Building:
    name: str
    files: int = 0
    floors: int = 0
    windows: Dict[int, str] = None  # floor: author_color
    last_activity: float = 0.0  # timestamp for last window update
    file_set: Set[str] = None  # track which files are in this building
    
    def __post_init__(self):
        if self.windows is None:
            self.windows = {}
        if self.file_set is None:
            self.file_set = set()


@dataclass
class Author:
    name: str
    commits: int = 0
    color: str = ""
    last_activity: float = 0.0


class GitSkyline:
    def __init__(self, repo_path: str, since: Optional[str] = None, until: Optional[str] = None,
                 duration: float = DEFAULT_DURATION, fps: int = DEFAULT_FPS, plain: bool = False):
        self.repo_path = repo_path
        self.since = since
        self.until = until
        self.duration = duration
        self.fps = fps
        self.plain = plain or not RICH_AVAILABLE
        
        # State
        self.console = Console() if not self.plain and RICH_AVAILABLE else None
        self.width = 80
        self.height = 24
        
        # Git data
        self.commits: List[Dict] = []
        self.authors: Dict[str, Author] = {}
        self.buildings: Dict[str, Building] = {}
        self.suburbs = Building("suburbs")
        
        # Animation state
        self.current_commit_idx = 0
        self.scale = INITIAL_SCALE  # files per floor
        self.frame_count = 0
        self.start_time = 0
        self.last_frame_time = 0
        self.window_fade_duration = 1.0  # seconds
        
        # Statistics
        self.total_commits = 0
        self.total_files = 0
        
        # Pre-fetch commit data
        self.commit_data_cache = {}
    
    def run(self):
        """Main entry point"""
        self._load_git_history()
        self._initialize_buildings()
        
        if self.plain:
            self._run_plain()
        else:
            self._run_rich()
        
    def _load_git_history(self):
        """Load commit history using git command"""
        cmd = ["git", "log", "--reverse", "--pretty=format:%H %aN %aI %s"]
        if self.since:
            cmd.append(f"--since={self.since}")
        if self.until:
            cmd.append(f"--until={self.until}")
        cmd.append("HEAD")
        
        try:
            # Start timing
            start_time = time.time()
            
            result = subprocess.run(
                cmd, 
                cwd=self.repo_path, 
                capture_output=True, 
                text=True, 
                check=True
            )
            
            # Parse commits
            self.commits = []
            for line in result.stdout.splitlines():
                parts = line.split(" ", 3)
                if len(parts) >= 4:
                    commit_hash, author_name, date, message = parts
                    # Clean author name for consistency
                    author_name = author_name.strip()
                    self.commits.append({
                        "hash": commit_hash,
                        "author": author_name,
                        "date": date,
                        "message": message
                    })
            
            self.total_commits = len(self.commits)
            
            # Preload author stats from git shortlog
            self._load_author_stats()
            
            # Assign colors to top authors
            self._assign_author_colors()
            
            # Print performance info
            elapsed = time.time() - start_time
            if not self.plain:
                print(f"Loaded {self.total_commits} commits in {elapsed:.2f} seconds")
            
        except subprocess.CalledProcessError as e:
            print(f"Error loading git history: {e}", file=sys.stderr)
            sys.exit(1)
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
    
    def _load_author_stats(self):
        """Load author statistics"""
        cmd = ["git", "shortlog", "-sn"]
        if self.since:
            cmd.append(f"--since={self.since}")
        if self.until:
            cmd.append(f"--until={self.until}")
        cmd.append("HEAD")
        
        try:
            result = subprocess.run(
                cmd, 
                cwd=self.repo_path, 
                capture_output=True, 
                text=True, 
                check=True
            )
            
            # Initialize authors
            self.authors = {}
            
            # Parse author stats
            for line in result.stdout.splitlines():
                parts = line.strip().split("\t")
                if len(parts) == 2:
                    commits, author_name = parts
                    author_name = author_name.strip()
                    self.authors[author_name] = Author(name=author_name, commits=int(commits))
                    
        except subprocess.CalledProcessError as e:
            print(f"Error loading author stats: {e}", file=sys.stderr)
            sys.exit(1)
    
    def _assign_author_colors(self):
        """Assign colors to top authors"""
        # Sort authors by commit count
        sorted_authors = sorted(
            self.authors.values(), 
            key=lambda a: (-a.commits, a.name)
        )
        
        # Assign colors to top 20 authors
        for i, author in enumerate(sorted_authors[:20]):
            if i < len(AUTHOR_COLORS):
                author.color = AUTHOR_COLORS[i]
            else:
                # Generate a random color if we run out of predefined ones
                import random
                author.color = f"#{''.join(random.choices('0123456789ABCDEF', k=6))}"
    
    def _initialize_buildings(self):
        """Initialize the building structure"""
        # Start with empty buildings
        self.buildings = {}
        
        # Create some initial buildings based on typical Git repo structure
        initial_buildings = ["src", "tests", "docs", "misc", "scripts"]
        for building in initial_buildings:
            if building not in self.buildings:
                self.buildings[building] = Building(building)
    
    def _get_building_for_file(self, file_path: str) -> Optional[str]:
        """Determine which building a file belongs to"""
        if not file_path:
            return None
        
        # Remove leading ./ if present
        file_path = file_path.lstrip("./")
        
        # Skip git-related files
        if file_path.startswith(".git") or file_path in {".gitattributes", ".gitignore", "codereview.cfg"}:
            return None
            
        # Handle top-level files
        top_level_files = {"README.md", "LICENSE", "PATENTS", "CONTRIBUTING.md", "go.env", "SECURITY.md"}
        if "/" not in file_path:
            return "docs" if file_path in top_level_files else "suburbs"
        
        # Main directories
        parts = file_path.split("/")
        if parts[0] == "src":
            # For src, use subdirectories for major components
            if len(parts) > 1:
                # Group some common subdirectories
                if parts[1] in {"cmd", "pkg", "lib9", "libbio", "libmach", "libcgo"}:
                    return f"src/{parts[1]}"
                else:
                    # Group other src files into src/core
                    return "src/core"
            return "src"
        elif parts[0] == "doc":
            return "docs"
        elif parts[0] == "test":
            return "tests"
        elif parts[0] == "misc":
            return "misc"
        elif parts[0] == ".github":
            return "infra"
        else:
            # Everything else goes to suburbs
            return "suburbs"
    
    def _update_terminal_size(self):
        """Update terminal dimensions"""
        if self.console:
            try:
                self.width = min(self.console.width, 120)  # Limit to 120 columns
                self.height = min(self.console.height, 40)  # Limit to 40 rows
                # Ensure minimum size
                self.width = max(self.width, 40)
                self.height = max(self.height, 12)
            except:
                # Fallback if console size detection fails
                self.width = 80
                self.height = 24
        else:
            self.width = 80
            self.height = 24
    
    def _process_commit(self, commit: Dict):
        """Process a single commit"""
        # Get changed files for this commit
        try:
            # Try to use cached data
            if commit['hash'] in self.commit_data_cache:
                added_files, deleted_files = self.commit_data_cache[commit['hash']]
            else:
                # For the first commit, use ls-tree instead of diff
                if self.current_commit_idx == 0:
                    cmd = ["git", "ls-tree", "-r", "--name-only", commit['hash']]
                    result = subprocess.run(
                        cmd, 
                        cwd=self.repo_path, 
                        capture_output=True, 
                        text=True,
                        check=True,
                        timeout=10
                    )
                    current_files = set([f for f in result.stdout.splitlines() if not f.startswith(".git")])
                    added_files = current_files
                    deleted_files = set()
                else:
                    # Get previous commit's files
                    prev_commit = self.commits[self.current_commit_idx - 1]
                    cmd = ["git", "diff", "--name-status", prev_commit['hash'], commit['hash']]
                    result = subprocess.run(
                        cmd, 
                        cwd=self.repo_path, 
                        capture_output=True, 
                        text=True,
                        check=True,
                        timeout=10
                    )
                    
                    # Parse diff output
                    added_files = set()
                    deleted_files = set()
                    
                    for line in result.stdout.splitlines():
                        if line.startswith('A'):
                            file_path = line[1:].strip().split()[-1]
                            added_files.add(file_path)
                        elif line.startswith('D'):
                            file_path = line[1:].strip().split()[-1]
                            deleted_files.add(file_path)
                
                # Cache the result
                self.commit_data_cache[commit['hash']] = (added_files, deleted_files)
            
            # Process changes
            self._update_buildings_from_changes(commit, added_files, deleted_files)
            
        except subprocess.CalledProcessError as e:
            print(f"Error getting changes for commit {commit['hash']}: {e}", file=sys.stderr)
        except subprocess.TimeoutExpired:
            print(f"Timeout getting changes for commit {commit['hash']}", file=sys.stderr)
        except Exception as e:
            print(f"Error processing commit {commit['hash']}: {e}", file=sys.stderr)
    
    def _update_buildings_from_changes(self, commit: Dict, added_files: Set[str], deleted_files: Set[str]):
        """Update buildings based on file changes"""
        # Update author activity
        author = self.authors.get(commit['author'])
        if author:
            author.last_activity = time.time()
        
        current_time = time.time()
        
        # Process added files
        for file_path in added_files:
            building_name = self._get_building_for_file(file_path)
            if not building_name:
                continue
                
            # Create building if needed
            if building_name not in self.buildings:
                self.buildings[building_name] = Building(building_name)
            
            building = self.buildings[building_name]
            
            # Add file to building
            if file_path not in building.file_set:
                building.files += 1
                building.file_set.add(file_path)
                
                # Mark window as active
                if author and author.color:
                    building.windows[building.floors] = author.color
                    building.last_activity = current_time
        
        # Process deleted files
        for file_path in deleted_files:
            building_name = self._get_building_for_file(file_path)
            if not building_name or building_name not in self.buildings:
                continue
                
            building = self.buildings[building_name]
            if file_path in building.file_set:
                building.files -= 1
                building.file_set.remove(file_path)
                # Note: Don't remove windows on deletion - they'll fade
        
        # Update total files
        self.total_files = sum(b.files for b in self.buildings.values())
    
    def _update_buildings(self):
        """Update building state (floors, window fading, etc.)"""
        current_time = time.time()
        
        # Calculate new floors based on current scale
        for building in self.buildings.values():
            # Store old floors for window position adjustment
            old_floors = building.floors
            
            # Update floors
            building.floors = max(0, math.ceil(building.files / self.scale))
            
            # Handle window fading
            if building.windows:
                # Remove windows that have faded
                faded_windows = [floor for floor, timestamp in building.windows.items() 
                                if current_time - building.last_activity > self.window_fade_duration]
                
                for floor in faded_windows:
                    del building.windows[floor]
        
        # Remove buildings with no files
        empty_buildings = [name for name, b in self.buildings.items() if b.files == 0]
        for name in empty_buildings:
            del self.buildings[name]
        
        # Adjust scale if needed
        self._adjust_scale()
        
        # Recalculate floors with new scale
        for building in self.buildings.values():
            building.floors = max(0, math.ceil(building.files / self.scale))
    
    def _adjust_scale(self):
        """Adjust scale to keep tallest building visible"""
        if not self.buildings:
            return
        
        # Filter out suburbs for scale calculation
        regular_buildings = [b for b in self.buildings.values() if b.name != "suburbs"]
        
        if not regular_buildings:
            return
        
        max_floors = max(b.floors for b in regular_buildings) if regular_buildings else 0
        available_height = self.height - 8  # Leave room for UI
        
        if max_floors > available_height:
            # Calculate new scale that would make max_floors fit
            tallest_building = max(regular_buildings, key=lambda b: b.floors)
            new_scale = (tallest_building.files / available_height) * 1.1  # Add 10% margin
            
            # Limit scale increase to MAX_SCALE_INCREASE
            max_allowed_scale = self.scale * MAX_SCALE_INCREASE
            self.scale = min(math.ceil(new_scale), math.ceil(max_allowed_scale))
    
    def _run_plain(self):
        """Run in plain text mode"""
        # Process commits with timing
        for i, commit in enumerate(self.commits):
            self.current_commit_idx = i
            self._process_commit(commit)
            self._update_buildings()
            
            # Print frame
            self._print_plain_frame(commit)
        
        # Print summary
        self._print_plain_summary()
    
    def _print_plain_frame(self, commit):
        """Print a frame in plain text format"""
        # Frame header
        print(f"FRAME {self.frame_count + 1} COMMIT {self.current_commit_idx + 1}/{self.total_commits} {commit['date'][:10]} {commit['hash'][:7]}")
        print(f"SCALE {self.scale}")
        
        # Sort buildings by size descending
        sorted_buildings = sorted(
            self.buildings.values(), 
            key=lambda b: (-b.floors, b.name)
        )
        
        # Buildings
        for building in sorted_buildings:
            print(f"BUILDING {building.name}\t{building.files}\t{building.floors}")
        
        # Authors
        sorted_authors = sorted(
            self.authors.values(), 
            key=lambda a: (-a.commits, a.name)
        )[:10]
        
        for author in sorted_authors:
            print(f"AUTHOR {author.name}\t{author.commits}")
        
        # Empty line
        print()
        
        self.frame_count += 1
    
    def _print_plain_summary(self):
        """Print summary in plain text format"""
        print("SUMMARY")
        
        # All authors sorted by commits then name
        sorted_authors = sorted(
            self.authors.values(), 
            key=lambda a: (-a.commits, a.name)
        )
        
        for author in sorted_authors:
            print(f"AUTHOR {author.name}\t{author.commits}")
        
        # Total stats
        # Count actual files by getting current commit's file list
        if self.commits:
            try:
                cmd = ["git", "ls-tree", "-r", "--name-only", self.commits[-1]['hash']]
                result = subprocess.run(
                    cmd, 
                    cwd=self.repo_path, 
                    capture_output=True, 
                    text=True,
                    check=True
                )
                total_files = len([f for f in result.stdout.splitlines() 
                                 if not f.startswith(".git")])
            except subprocess.CalledProcessError:
                total_files = self.total_files
        else:
            total_files = 0
        
        print(f"TOTAL files={total_files} commits={self.total_commits}")
    
    def _run_rich(self):
        """Run with rich visualization"""
        if not self.console:
            print("Rich not available", file=sys.stderr)
            return
            
        # Set up terminal
        self._update_terminal_size()
        
        # Handle terminal resize
        def handle_resize(signum, frame):
            self._update_terminal_size()
        
        try:
            signal.signal(signal.SIGWINCH, handle_resize)
        except:
            pass
            
        # Process commits with timing
        self.start_time = time.time()
        time_per_commit = self.duration / len(self.commits) if self.commits else 0
        frame_duration = 1.0 / self.fps
        self.last_frame_time = self.start_time
        
        with Live(
            auto_refresh=False, 
            console=self.console, 
            refresh_per_second=self.fps,
            screen=True
        ) as live:
            for i, commit in enumerate(self.commits):
                self.current_commit_idx = i
                target_time = self.start_time + i * time_per_commit
                
                # Process commit
                self._process_commit(commit)
                self._update_buildings()
                
                # Update display
                self._render_rich_frame(live, commit)
                live.refresh()
                
                self.frame_count += 1
                self.last_frame_time = time.time()
                
                # Wait for next frame
                next_frame_time = self.last_frame_time + frame_duration
                sleep_time = max(0, next_frame_time - time.time())
                if sleep_time > 0:
                    time.sleep(sleep_time)
            
            # Final frame
            if self.commits:
                self._render_rich_frame(live, self.commits[-1])
                live.refresh()
                time.sleep(3)
    
    def _render_rich_frame(self, live, commit: Dict):
        """Render a frame using rich"""
        # Update terminal size
        self._update_terminal_size()
        
        # Create layout
        layout = Layout()
        layout.split_column(
            Layout(name="main"),
            Layout(name="footer", size=8)
        )
        
        # Render city
        city_panel = self._render_city()
        layout["main"].update(city_panel)
        
        # Render footer
        footer_panel = self._render_footer(commit)
        layout["footer"].update(footer_panel)
        
        # Update live display
        live.update(layout)
    
    def _render_city(self) -> Panel:
        """Render the city skyline with rich ASCII art"""
        # Get terminal dimensions
        width = self.width
        height = self.height - 8  # Leave room for UI
        
        if height < 5 or width < 20:
            return Panel("Terminal too small", title="City Skyline")
        
        # Sort buildings by size (descending)
        regular_buildings = [b for b in self.buildings.values() if b.name != "suburbs" and b.floors > 0]
        sorted_buildings = sorted(
            regular_buildings,
            key=lambda b: (-b.floors, b.name)
        )
        
        # Add suburbs if there are any
        if "suburbs" in self.buildings and self.buildings["suburbs"].floors > 0:
            sorted_buildings.append(self.buildings["suburbs"])
        
        # Limit to what fits on screen
        max_buildings = min(len(sorted_buildings), max(1, width // 3))
        buildings_to_show = sorted_buildings[:max_buildings]
        
        # Create a grid for the city
        city_grid = [[' ' for _ in range(width)] for _ in range(height)]
        
        # Building width - ensure minimum width
        building_width = max(3, width // len(buildings_to_show)) if buildings_to_show else 3
        
        # Draw buildings
        for i, building in enumerate(buildings_to_show):
            # Calculate building position
            x_start = i * building_width
            x_end = min((i + 1) * building_width, width)
            if x_end <= x_start:
                x_end = x_start + 3  # Ensure minimum width
            
            # Building height in grid rows (minimum 1)
            building_height = min(max(1, building.floors), height - 2)
            building_base = height - 1  # Bottom of the screen
            
            # Draw building outline
            for y in range(building_base, building_base - building_height, -1):
                for x in range(x_start, x_end):
                    # Skip if outside grid
                    if y < 0 or y >= len(city_grid) or x < 0 or x >= len(city_grid[y]):
                        continue
                        
                    # Different characters for different parts of the building
                    if x == x_start or x == x_end - 1:  # Sides
                        city_grid[y][x] = '│'
                    elif y == building_base - building_height:  # Top
                        city_grid[y][x] = '─'
                    else:  # Interior
                        # Check if this position has a window
                        floor_num = building_base - y - 1
                        if floor_num in building.windows:
                            # Active window
                            city_grid[y][x] = '█'
                        elif floor_num < building.floors:
                            # Faded window or empty
                            city_grid[y][x] = '▓'
                        else:
                            city_grid[y][x] = ' '
                            
            # Add building label at base
            name = building.name
            street_level = height - 1
            label_x = min(x_start + 1, x_end - len(name) - 1)
            label_x = max(x_start + 1, label_x)
            
            for j, char in enumerate(name):
                if label_x + j < x_end and label_x + j < width:
                    city_grid[street_level][label_x + j] = char
                    
            # Add construction indicator for new buildings
            if building.floors <= 1 and building.files > 0:
                if building_base - building_height - 1 >= 0:
                    crane_x = min(x_start + building_width // 2, x_end - 1)
                    if crane_x < len(city_grid[building_base - building_height - 1]):
                        city_grid[building_base - building_height - 1][crane_x] = '🏗️'
        
        # Draw street
        for x in range(width):
            street_level = height - 1
            if 0 <= street_level < len(city_grid) and 0 <= x < len(city_grid[street_level]):
                if city_grid[street_level][x] == ' ':
                    city_grid[street_level][x] = '▁'
        
        # Draw moon/sun based on time of day
        date_str = self.commits[self.current_commit_idx]['date'] if self.commits and self.current_commit_idx < len(self.commits) else ""
        if date_str and width > 0:
            try:
                # Extract time from ISO format
                time_part = date_str.split('T')[1]
                hour = int(time_part[:2])
                
                # Day/night indicator
                sky_char = '🌙' if 18 <= hour or hour < 6 else '☀️'
                city_grid[0][width - 1] = sky_char
                
                # Add some stars at night
                if sky_char == '🌙' and height > 1 and width > 1:
                    import random
                    for _ in range(min(5, width // 10)):
                        star_x = random.randint(0, width - 2)
                        star_y = random.randint(0, height // 3)
                        if city_grid[star_y][star_x] == ' ':
                            city_grid[star_y][star_x] = '✦'
            except:
                pass
        
        # Convert grid to rich Text with styling
        text = Text()
        for y in range(len(city_grid)):
            for x in range(len(city_grid[y])):
                char = city_grid[y][x]
                style = None
                
                # Apply styles based on content
                if char == '█':  # Active windows
                    for building in buildings_to_show:
                        b_idx = buildings_to_show.index(building)
                        b_start = b_idx * building_width
                        b_end = min((b_idx + 1) * building_width, width)
                        
                        if b_start <= x < b_end:
                            # Inside this building
                            building_base = height - 1
                            floor_num = building_base - y - 1
                            
                            if floor_num in building.windows:
                                style = Style(color=building.windows[floor_num], bold=True)
                                break
                elif char == '▓':  # Inactive windows
                    style = Style(color="#444444")
                elif char == '│' or char == '─':  # Building outlines
                    style = Style(color="#888888")
                elif char == '🏗️':  # Construction
                    style = Style(color="yellow")
                elif char == '🌙' or char == '☀️':  # Sky
                    if char == '🌙':
                        style = Style(color="#FFFF66")
                    else:
                        style = Style(color="#FFFF00")
                elif char == '✦':  # Stars
                    style = Style(color="white")
                
                if style:
                    text.append(char, style=style)
                else:
                    text.append(char)
            
            if y < len(city_grid) - 1:
                text.append("\n")
        
        # Add date and scale info
        if date_str:
            date_display = date_str[:10] 
            text.append(f"\n{date_display} | Scale: 1 floor = {self.scale} files | {len(regular_buildings)} buildings")
        
        # Create a title
        title = f"Go City ({self.current_commit_idx + 1}/{self.total_commits})"
        if commit:
            title += f" - {commit['author']}: {commit['message'][:50]}"
        
        return Panel(
            text, 
            title=title,
            title_align="left",
            border_style="bold blue",
            expand=True
        )
    
    def _render_footer(self, commit: Dict) -> Panel:
        """Render the footer with commit info, authors, etc."""
        # Layout for footer
        footer_grid = Layout()
        footer_grid.split_row(
            Layout(name="commit"),
            Layout(name="authors")
        )
        
        # Commit info
        commit_info = Text()
        commit_info.append(f"Commit: {commit['hash'][:7]} ", style="bold")
        commit_info.append(f"{commit['date'][:10]} ")
        commit_info.append(f"{commit['author']}\n")
        commit_info.append(commit['message'][:50], style="dim")
        
        footer_grid["commit"].update(Panel(
            commit_info,
            title="Commit",
            width=min(60, self.width // 2),
            border_style="green"
        ))
        
        # Authors information
        authors_info = Text()
        sorted_authors = sorted(
            [a for a in self.authors.values() if a.commits > 0],
            key=lambda a: (-a.commits, a.name)
        )[:10]
        
        # Highlight current author
        current_author = commit['author']
        for author in sorted_authors:
            if len(authors_info) > 0:
                authors_info.append("\n")
            
            if author.name == current_author:
                authors_info.append(f"● ", style=f"bold {author.color}")
                authors_info.append(f"{author.name} ", style=f"bold {author.color}")
                authors_info.append(f"({author.commits})", style="bold")
            else:
                authors_info.append(f"  {author.name} ", style=f"{author.color}")
                authors_info.append(f"({author.commits})")
        
        footer_grid["authors"].update(Panel(
            authors_info,
            title="Top Authors",
            border_style="yellow"
        ))
        
        return footer