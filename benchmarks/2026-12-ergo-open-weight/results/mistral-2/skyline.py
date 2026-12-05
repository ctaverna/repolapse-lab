# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "rich>=13.0.0",
# ]
# ///

import argparse
import subprocess
import sys
import time
from collections import defaultdict, Counter
from datetime import datetime
from math import ceil
from typing import Dict, List, Tuple


class Building:
    def __init__(self, name: str):
        self.name = name
        self.file_count = 0
        self.authors = Counter()  # Track recent activity
        self.is_new = False
        self.is_demolished = False


class City:
    def __init__(self, max_buildings: int = 20):
        self.buildings: Dict[str, Building] = {}  # building name -> Building object
        self.scale: int = 1  # files per floor
        self.max_buildings = max_buildings
        self.total_files = 0
        
    def _get_building_name(self, dir_path: str) -> str:
        """Determine the building name for a directory path."""
        if dir_path == ".":
            return "root"
        
        # Special case for src/pkg - treat each subdirectory as a building
        if dir_path.startswith("src/pkg/"):
            parts = dir_path.split('/')
            if len(parts) >= 3:
                return parts[2]  # src/pkg/<name>
        
        # For other directories, use the first-level directory
        parts = dir_path.split('/')
        if len(parts) > 1:
            return parts[0]
        
        return dir_path
    
    def _ensure_building(self, name: str) -> Building:
        """Ensure a building exists."""
        if name not in self.buildings:
            self.buildings[name] = Building(name)
        return self.buildings[name]
    
    def add_files(self, files_by_dir: Dict[str, List[str]], author: str):
        """Add files to buildings."""
        for dir_path, files in files_by_dir.items():
            building_name = self._get_building_name(dir_path)
            building = self._ensure_building(building_name)
            building.file_count += len(files)
            building.authors[author] += 1
            building.is_new = True
            self.total_files += len(files)
    
    def remove_files(self, files_by_dir: Dict[str, List[str]]):
        """Remove files from buildings."""
        for dir_path, files in files_by_dir.items():
            building_name = self._get_building_name(dir_path)
            if building_name in self.buildings:
                building = self.buildings[building_name]
                building.file_count -= len(files)
                self.total_files -= len(files)
                if building.file_count <= 0:
                    building.is_demolished = True
                    del self.buildings[building_name]
                else:
                    # Decay author activity
                    for a in list(building.authors.keys()):
                        building.authors[a] = max(0, building.authors[a] - 1)
                        if building.authors[a] == 0:
                            del building.authors[a]
    
    def decay_activity(self):
        """Decay recent activity for all buildings."""
        for building in self.buildings.values():
            for a in list(building.authors.keys()):
                building.authors[a] = max(0, building.authors[a] - 1)
                if building.authors[a] == 0:
                    del building.authors[a]
            building.is_new = False
    
    def update_scale(self, target_height: int = 30) -> bool:
        """Update scale if needed to keep tallest building at target height."""
        if not self.buildings:
            return False
            
        max_files = max(b.file_count for b in self.buildings.values())
        current_height = ceil(max_files / self.scale)
        
        if current_height <= target_height:
            return False
            
        # Calculate new scale that would make the tallest building target_height
        new_scale = ceil(max_files / target_height)
        
        # Don't increase scale by more than 25% at a time
        max_increase = self.scale * 1.25
        self.scale = max(self.scale + 1, min(new_scale, ceil(max_increase)))
        
        return True
    
    def get_floors(self, building_name: str) -> int:
        """Get number of floors for a building."""
        return ceil(self.buildings[building_name].file_count / self.scale)
    
    def get_visible_buildings(self) -> List[Building]:
        """Get buildings that should be visible."""
        # Return top buildings by file count
        sorted_buildings = sorted(
            self.buildings.values(), 
            key=lambda b: (-b.file_count, b.name)
        )
        return sorted_buildings[:self.max_buildings]


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Replay Git history as a city skyline.")
    parser.add_argument("repo", help="Path to Git repository")
    parser.add_argument("--since", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--until", help="End date (YYYY-MM-DD)")
    parser.add_argument("--duration", type=int, default=60, help="Duration in seconds")
    parser.add_argument("--fps", type=int, default=12, help="Frames per second")
    parser.add_argument("--plain", action="store_true", help="Plain text output mode")
    return parser.parse_args()


def get_git_log(repo_path: str, since: str = None, until: str = None) -> List[Dict]:
    """Get git log as a list of commits, oldest first."""
    cmd = ["git", "-C", repo_path, "log", "--reverse", "--format=%H\t%aN\t%ai\t%s"]
    if since:
        cmd.append(f"--since={since}")
    if until:
        cmd.append(f"--until={until}")
    cmd.append("HEAD")
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    commits = []
    
    for line in result.stdout.strip().split('\n'):
        if not line.strip():
            continue
        parts = line.split('\t', 3)
        commit_hash = parts[0]
        author = parts[1]
        date_str = parts[2]
        message = parts[3] if len(parts) > 3 else ""
        
        # Parse date
        date = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S %z")
        
        commits.append({
            "hash": commit_hash,
            "author": author,
            "date": date,
            "message": message
        })
    
    return commits


def get_commit_changes(repo_path: str, commit_hash: str) -> Tuple[Dict[str, List[str]], Dict[str, List[str]]]:
    """Get added and removed files in a commit, grouped by directory."""
    # Get added files
    cmd = ["git", "-C", repo_path, "show", "--name-only", "--pretty=format:", commit_hash]
    result = subprocess.run(cmd, capture_output=True, text=True)
    
    added_files = defaultdict(list)
    for line in result.stdout.strip().split('\n'):
        if not line.strip():
            continue
        # Extract directory path
        if '/' in line:
            dir_path = line.rsplit('/', 1)[0]
        else:
            dir_path = "."
        added_files[dir_path].append(line)
    
    # Get removed files (using parent commit)
    try:
        cmd = ["git", "-C", repo_path, "show", "--name-only", "--pretty=format:", f"{commit_hash}^"]
        result = subprocess.run(cmd, capture_output=True, text=True)
        
        all_prev_files = set()
        for line in result.stdout.strip().split('\n'):
            if line.strip():
                all_prev_files.add(line)
        
        # Files that were in previous commit but not in current are deleted
        deleted_files = all_prev_files - set(file for files in added_files.values() for file in files)
        removed_files = defaultdict(list)
        for line in deleted_files:
            if '/' in line:
                dir_path = line.rsplit('/', 1)[0]
            else:
                dir_path = "."
            removed_files[dir_path].append(line)
    except:
        # Initial commit - no parent
        removed_files = defaultdict(list)
    
    return dict(added_files), dict(removed_files)


def get_author_stats(repo_path: str, since: str = None, until: str = None) -> Dict[str, int]:
    """Get commit counts per author."""
    cmd = ["git", "-C", repo_path, "shortlog", "-sn"]
    if since:
        cmd.append(f"--since={since}")
    if until:
        cmd.append(f"--until={until}")
    cmd.append("HEAD")
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    author_stats = {}
    
    for line in result.stdout.strip().split('\n'):
        if not line.strip():
            continue
        parts = line.strip().split('\t')
        count = int(parts[0])
        author = parts[1]
        author_stats[author] = count
    
    return author_stats


def get_all_files(repo_path: str, commit_hash: str = "HEAD") -> Dict[str, int]:
    """Get all files in the repository at a specific commit."""
    cmd = ["git", "-C", repo_path, "ls-tree", "-r", "--name-only", commit_hash]
    result = subprocess.run(cmd, capture_output=True, text=True)
    
    files_by_dir = defaultdict(int)
    for line in result.stdout.strip().split('\n'):
        if not line.strip():
            continue
        # Extract directory path
        if '/' in line:
            dir_path = line.rsplit('/', 1)[0]
        else:
            dir_path = "."
        files_by_dir[dir_path] += 1
    
    return dict(files_by_dir)


def draw_sky(console, date: datetime, width: int):
    """Draw the sky based on time of day."""
    hour = date.hour
    
    # Determine time of day
    if 5 <= hour < 12:
        # Morning
        sky_color = "#87CEEB"  # Light blue
    elif 12 <= hour < 18:
        # Afternoon
        sky_color = "#1E90FF"  # Deep sky blue
    elif 18 <= hour < 21:
        # Evening
        sky_color = "#4682B4"  # Steel blue
    else:
        # Night
        sky_color = "#000080"  # Navy
    
    console.print("\n" * 2, end="")
    console.print(f"[{sky_color}]" + " " * width + "[/]")
    
    # Add stars at night
    if hour < 5 or hour >= 21:
        stars = "✦✧*" * (width // 3)
        console.print(f"[bold white]{stars[:width]}[/]")
    
    # Show date
    date_str = date.strftime("%Y-%m-%d")
    console.print(f"[bold white reverse]{date_str:^{width}}[/]")
    
    console.print()


def draw_simple_buildings(console, city: City, width: int, height: int):
    """Draw the city skyline using simple text representation."""
    visible_buildings = city.get_visible_buildings()
    if not visible_buildings:
        return
    
    # Calculate building widths
    max_name_length = max(len(b.name) for b in visible_buildings)
    building_width = max(4, min(12, max_name_length + 2))
    total_width = len(visible_buildings) * building_width
    
    # Adjust if too wide
    if total_width > width:
        building_width = max(3, width // len(visible_buildings))
    
    # Draw buildings from tallest to shortest
    max_floors = max(city.get_floors(b.name) for b in visible_buildings) if visible_buildings else 0
    max_floors = min(max_floors, height - 3)  # Leave room for labels
    
    # Create building lines
    building_lines = []
    for floor in range(max_floors, 0, -1):
        line = ""
        for building in visible_buildings:
            floors = city.get_floors(building.name)
            if floors >= floor:
                line += "█" * building_width
            else:
                line += " " * building_width
        building_lines.append(line[:width])
    
    # Draw foundation
    foundation = ""
    for building in visible_buildings:
        foundation += "─" * (building_width - 1) + "┐"
    building_lines.append(foundation[:width])
    
    # Draw labels
    labels = ""
    for building in visible_buildings:
        # Truncate label if needed
        label = building.name
        if len(label) > building_width:
            label = label[:building_width-1] + "…"
        labels += f"{label:<{building_width}}"
    building_lines.append(labels[:width])
    
    # Print buildings
    for line in building_lines[:height-3]:
        console.print(line)


def draw_ticker(console, commit: Dict, width: int):
    """Draw the commit ticker."""
    hash_short = commit["hash"][:7]
    author = commit["author"]
    message = commit["message"]
    
    # Truncate message if needed
    if len(message) > width - len(hash_short) - len(author) - 10:
        message = message[:width - len(hash_short) - len(author) - 13] + "…"
    
    ticker_text = f"{hash_short} {author}: {message}"
    console.print(f"[bold reverse]{ticker_text[:width]:<{width}}[/]")


def draw_billboard(console, city: City, all_authors: Dict[str, int], current_author: str, width: int):
    """Draw the author billboard."""
    # Get all authors with activity
    author_activity = Counter()
    for building in city.buildings.values():
        for author, count in building.authors.items():
            author_activity[author] += count
    
    # Add commits
    for author in all_authors:
        author_activity[author] += 0  # Ensure all authors are included
    
    # Get top 10 authors
    top_authors = author_activity.most_common(10)
    
    console.print("[bold]Top Authors:[/]")
    
    for i, (author, count) in enumerate(top_authors):
        if i >= 10:
            break
        
        # Highlight current author
        if author == current_author:
            author_text = f"▶ {author}: {count}"
            console.print(f"[bold yellow]{author_text:<{width}}[/]")
        else:
            author_text = f"  {author}: {count}"
            console.print(f"[white]{author_text:<{width}}[/]")
    
    # Fill remaining slots
    for i in range(len(top_authors), 10):
        console.print()


def main():
    args = parse_arguments()
    
    # Get commit history
    commits = get_git_log(args.repo, args.since, args.until)
    if not commits:
        print("No commits found in the specified range.")
        return
    
    # Get total author stats for final summary
    all_author_stats = get_author_stats(args.repo, args.since, args.until)
    
    # Initialize city
    city = City(max_buildings=15)
    
    if args.plain:
        # Plain mode: process all commits and print frames
        frame_num = 0
        
        # Get initial state
        initial_files = get_all_files(args.repo, commits[0]["hash"])
        for dir_path, count in initial_files.items():
            building_name = city._get_building_name(dir_path)
            building = city._ensure_building(building_name)
            building.file_count += count
            city.total_files += count
        
        # Print initial frame
        frame_num += 1
        print(f"FRAME {frame_num} COMMIT 0/0 {commits[0]['date'].strftime('%Y-%m-%d')} {commits[0]['hash'][:7]}")
        print(f"SCALE {city.scale}")
        for building in city.get_visible_buildings():
            print(f"BUILDING {building.name}\t{building.file_count}\t{city.get_floors(building.name)}")
        
        # Top authors so far (none at start)
        author_counts = Counter()
        top_authors = author_counts.most_common(10)
        for author, count in top_authors:
            print(f"AUTHOR {author}\t{count}")
        print()
        
        # Process commits
        for i, commit in enumerate(commits):
            frame_num += 1
            added, removed = get_commit_changes(args.repo, commit["hash"])
            
            # Apply changes
            city.add_files(added, commit["author"])
            city.remove_files(removed)
            
            # Update scale if needed
            city.update_scale()
            
            # Print frame
            print(f"FRAME {frame_num} COMMIT {i+1}/{len(commits)} {commit['date'].strftime('%Y-%m-%d')} {commit['hash'][:7]}")
            print(f"SCALE {city.scale}")
            for building in city.get_visible_buildings():
                print(f"BUILDING {building.name}\t{building.file_count}\t{city.get_floors(building.name)}")
            
            # Top authors so far
            author_counts[commit["author"]] += 1
            top_authors = author_counts.most_common(10)
            for author, count in top_authors:
                print(f"AUTHOR {author}\t{count}")
            print()
        
        # Print summary
        print("SUMMARY")
        # Sort authors by commit count (descending), then by name
        sorted_authors = sorted(all_author_stats.items(), key=lambda x: (-x[1], x[0]))
        for author, count in sorted_authors:
            print(f"AUTHOR {author}\t{count}")
        total_files = city.total_files
        total_commits = len(commits)
        print(f"TOTAL files={total_files} commits={total_commits}")
        
    else:
        # Rich mode implementation
        from rich.console import Console
        from rich.live import Live
        import os
        
        console = Console()
        console.clear()
        
        # Get terminal size
        width = console.size.width
        if width == 0:
            width = 80
        height = console.size.height - 8  # Leave space for sky, ticker, billboard
        if height < 10:
            height = 20
        
        # Get initial state
        initial_files = get_all_files(args.repo, commits[0]["hash"])
        for dir_path, count in initial_files.items():
            building_name = city._get_building_name(dir_path)
            building = city._ensure_building(building_name)
            building.file_count += count
            city.total_files += count
        
        # Calculate frame timing
        total_frames = len(commits)
        frame_duration = args.duration / total_frames if total_frames > 0 else 0.1
        
        try:
            with Live(console=console, refresh_per_second=args.fps, screen=True) as live:
                # Process commits
                for i, commit in enumerate(commits):
                    # Apply changes
                    added, removed = get_commit_changes(args.repo, commit["hash"])
                    city.add_files(added, commit["author"])
                    city.remove_files(removed)
                    
                    # Update scale if needed
                    city.update_scale()
                    
                    # Create a layout
                    console.clear()
                    
                    # Draw sky and date
                    draw_sky(console, commit["date"], width)
                    
                    # Draw buildings
                    draw_simple_buildings(console, city, width, height)
                    
                    # Draw ticker
                    draw_ticker(console, commit, width)
                    
                    # Draw billboard
                    draw_billboard(console, city, all_author_stats, commit["author"], width)
                    
                    # Decay activity for next frame
                    city.decay_activity()
                    
                    # Sleep to control animation speed
                    time.sleep(frame_duration)
                
                # Final frame - show for 3 seconds
                time.sleep(3)
                
        except KeyboardInterrupt:
            pass
        
        # Print summary
        console.clear()
        console.print("[bold]Animation Summary:[/]", justify="center")
        console.print()
        
        # Show top authors
        console.print("[bold]Top Authors:[/]")
        sorted_authors = sorted(all_author_stats.items(), key=lambda x: (-x[1], x[0]))
        for author, count in sorted_authors:
            console.print(f"  {author}: {count} commits")
        
        # Show statistics
        console.print()
        total_files = city.total_files
        console.print(f"Total files: {total_files}")
        console.print(f"Total commits: {len(commits)}")
        console.print(f"Final scale: 1 floor = {city.scale} files")
        
        # Keep summary visible
        time.sleep(5)


if __name__ == "__main__":
    main()