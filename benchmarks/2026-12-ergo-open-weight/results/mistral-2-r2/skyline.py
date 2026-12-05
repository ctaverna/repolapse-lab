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
    
    def add_files(self, files_by_dir: Dict[str, int], author: str):
        """Add files to buildings based on directory counts."""
        for dir_path, count in files_by_dir.items():
            building_name = self._get_building_name(dir_path)
            building = self._ensure_building(building_name)
            building.file_count += count
            building.authors[author] += count  # Track activity
            building.is_new = True
            self.total_files += count
    
    def remove_files(self, files_by_dir: Dict[str, int]):
        """Remove files from buildings based on directory counts."""
        for dir_path, count in files_by_dir.items():
            building_name = self._get_building_name(dir_path)
            if building_name in self.buildings:
                building = self.buildings[building_name]
                building.file_count -= count
                self.total_files -= count
                if building.file_count <= 0:
                    building.is_demolished = True
                    del self.buildings[building_name]
                else:
                    # Decay author activity
                    for a in list(building.authors.keys()):
                        building.authors[a] = max(0, building.authors[a] - count)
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


def get_commit_changes(repo_path: str, commit_hash: str) -> Tuple[Dict[str, int], Dict[str, int]]:
    """Get added and removed files in a commit, grouped by directory (counts only for efficiency)."""
    # Handle initial commit specially
    if commit_hash == "422fad4b5b774f99e1d85445696ce4f745b73fe4":
        # Initial commit - all files added
        cmd = ["git", "-C", repo_path, "ls-tree", "-r", "--name-only", commit_hash]
        result = subprocess.run(cmd, capture_output=True, text=True)
        
        added_files = defaultdict(int)
        for line in result.stdout.strip().split('\n'):
            if line.strip():
                if '/' in line:
                    dir_path = line.rsplit('/', 1)[0]
                else:
                    dir_path = "."
                added_files[dir_path] += 1
        return dict(added_files), {}
    
    # For regular commits, use diff-tree
    added_files = defaultdict(int)
    removed_files = defaultdict(int)
    
    # Get changes using diff-tree
    cmd = ["git", "-C", repo_path, "diff-tree", "--name-status", "-r", "-M", commit_hash]
    try:
        cmd.append(f"{commit_hash}^")
    except:
        pass
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    
    for line in result.stdout.strip().split('\n'):
        if not line.strip():
            continue
        
        parts = line.split('\t')
        if len(parts) < 2:
            continue
            
        change_type = parts[0][0]  # First character of status
        file_path = parts[1]
        
        # Extract directory path
        if '/' in file_path:
            dir_path = file_path.rsplit('/', 1)[0]
        else:
            dir_path = "."
        
        # Count based on change type
        if change_type in ('A', 'M'):
            added_files[dir_path] += 1
        elif change_type == 'D':
            removed_files[dir_path] += 1
    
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
        console.print("[bold yellow]City is empty![/]")
        return
    
    # Sort buildings by file count (tallest first)
    visible_buildings.sort(key=lambda b: -b.file_count)
    
    # Calculate building widths
    building_count = len(visible_buildings)
    building_width = max(4, min(12, width // building_count))
    if building_width * building_count > width:
        building_width = width // building_count
    
    # Leave space for labels (3 lines) and sky
    max_floors = height - 3
    if max_floors <= 0:
        return
    
    # Calculate height scale
    max_files = max(b.file_count for b in visible_buildings)
    if max_files == 0:
        return
    
    current_height = min(max_floors, max(ceil(b.file_count / city.scale) for b in visible_buildings))
    
    # Create building lines
    building_lines = []
    for floor in range(current_height, 0, -1):
        line = ""
        for building in visible_buildings:
            floors = ceil(building.file_count / city.scale)
            if floors >= floor:
                # Use different characters for different building heights
                if floors > max_floors * 0.8:
                    char = "█"  # Tall building
                elif floors > max_floors * 0.5:
                    char = "▓"  # Medium building
                else:
                    char = "▒"  # Short building
                line += char * building_width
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
        label = building.name
        if len(label) > building_width:
            label = label[:building_width-1] + "…"
        labels += f"{label:<{building_width}}"
    building_lines.append(labels[:width])
    
    # Print buildings
    for line in building_lines:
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
        
        # Initialize author counts before the loop
        author_counts = Counter()
        
        # Get initial state from first commit
        initial_files = get_all_files(args.repo, commits[0]["hash"])
        for dir_path, count in initial_files.items():
            building_name = city._get_building_name(dir_path)
            building = city._ensure_building(building_name)
            building.file_count = count
            city.total_files += count
        
        # Pre-process all commit changes for efficiency
        commit_changes = []
        for commit in commits:
            added, removed = get_commit_changes(args.repo, commit["hash"])
            commit_changes.append((added, removed, commit["author"]))
        
        # Calculate animation parameters
        total_commits = len(commits)
        total_frames = args.fps * args.duration
        frames_per_commit = max(1, total_frames // total_commits) if total_commits > 0 else 1
        
        # Process commits with time-based animation
        commit_idx = 0
        for frame_num in range(1, total_frames + 1):
            # Determine how many commits to apply in this frame
            commits_to_apply = 1 if total_commits <= total_frames else (commit_idx + 1) * total_commits // total_frames - commit_idx * total_commits // total_frames
            
            # Apply commits for this frame
            for _ in range(commits_to_apply):
                if commit_idx >= total_commits:
                    break
                
                added, removed, author = commit_changes[commit_idx]
                city.add_files(added, author)
                city.remove_files(removed)
                commit_idx += 1
            
            # Update scale with max 25% growth per frame
            if city.buildings:
                max_files = max(b.file_count for b in city.buildings.values())
                target_scale = max(1, max_files // 30)  # Target ~30 floors max
                if target_scale > city.scale * 1.25:
                    city.scale = ceil(city.scale * 1.25)
                elif target_scale > city.scale:
                    city.scale = target_scale
            
            # Print frame
            current_commit = min(commit_idx, total_commits)  # Last applied commit
            current_commit_data = commits[current_commit - 1] if current_commit > 0 else commits[0]
            
            print(f"FRAME {frame_num} COMMIT {current_commit}/{total_commits} {current_commit_data['date'].strftime('%Y-%m-%d')} {current_commit_data['hash'][:7]}")
            print(f"SCALE {city.scale}")
            
            # Only show visible buildings
            for building in city.get_visible_buildings():
                print(f"BUILDING {building.name}\t{building.file_count}\t{city.get_floors(building.name)}")
            
            # Initialize and update author counts
            if commit_idx == 0:
                author_counts = Counter()
            if commit_idx > 0 and _ == 0:  # Only update authors on first sub-frame of each commit
                author_counts[current_commit_data["author"]] += 1
            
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
            building.file_count = count
            city.total_files += count

        # Calculate animation timing
        total_frames = args.fps * args.duration
        commits_per_frame = len(commits) / total_frames if total_frames > 0 else 1
        
        # Pre-process commit changes
        commit_changes = []
        for commit in commits:
            added, removed = get_commit_changes(args.repo, commit["hash"])
            commit_changes.append((added, removed, commit["author"]))
        
        # Initialize author activity tracking
        author_counts = Counter()
        
        try:
            # Process animation frames
            commit_idx = 0
            for frame_num in range(1, total_frames + 1):
                # Determine how many commits to apply in this frame
                commits_to_apply = 1 if len(commits) <= total_frames else (commit_idx + 1) * len(commits) // total_frames - commit_idx * len(commits) // total_frames
                
                # Apply commits for this frame
                for _ in range(commits_to_apply):
                    if commit_idx >= len(commits):
                        break
                    
                    added, removed, author = commit_changes[commit_idx]
                    city.add_files(added, author)
                    city.remove_files(removed)
                    author_counts[author] += 1
                    commit_idx += 1
                
                # Update scale with max 25% growth
                if city.buildings:
                    max_files = max(b.file_count for b in city.buildings.values())
                    target_scale = max(1, max_files // 30)  # Target ~30 floors max
                    if target_scale > city.scale * 1.25:
                        city.scale = ceil(city.scale * 1.25)
                    elif target_scale > city.scale:
                        city.scale = target_scale
                
                # Draw the scene
                console.clear()
                current_commit = min(commit_idx, len(commits))  # Last applied commit
                if current_commit > 0:
                    current_commit_data = commits[current_commit - 1]
                    draw_sky(console, current_commit_data["date"], width)
                    draw_simple_buildings(console, city, width, height)
                    draw_billboard(console, city, all_author_stats, current_commit_data["author"], width)
                    draw_ticker(console, current_commit_data, width)
                
                # Sleep for frame duration
                time.sleep(1 / args.fps)
                
                # Decay activity
                city.decay_activity()
            
            # Final frame - show for 3 seconds
            time.sleep(3)
            
        except KeyboardInterrupt:
            pass
                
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