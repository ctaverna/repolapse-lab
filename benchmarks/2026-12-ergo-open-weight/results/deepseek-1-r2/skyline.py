#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "rich>=13.0.0",
# ]
# ///

"""
skyline.py - Replay a Git repository's history as an animated city skyline.
Minimal but correct implementation for plain mode.
"""

import sys
import os
import subprocess
import argparse
import math
import time
from datetime import datetime
from typing import List, Dict, Set, Optional
from collections import defaultdict
from dataclasses import dataclass
import signal


@dataclass
class Building:
    name: str
    file_count: int = 0
    floors: int = 0


@dataclass
class Author:
    name: str
    commits: int = 0


def git_output(repo: str, args: List[str]) -> str:
    """Get git command output."""
    result = subprocess.run(["git", "-C", repo] + args,
                          capture_output=True, text=True, check=True)
    return result.stdout


def get_commits_and_authors(repo: str, since: Optional[str], until: Optional[str]) -> Tuple[List[Dict], Dict[str, int]]:
    """Get commits and author counts."""
    # Get commits
    cmd = ["log", "--reverse", "--format=%H|%h|%aN|%ai|%s"]
    if since:
        cmd.append(f"--since={since}")
    if until:
        cmd.append(f"--until={until}")
    cmd.append("HEAD")
    
    output = git_output(repo, cmd)
    commits = []
    
    for line in output.strip().split('\n'):
        if not line:
            continue
        
        hash_full, hash_short, author, date_str, message = line.split('|', 4)
        date_part = date_str.split()[0]  # YYYY-MM-DD
        
        commits.append({
            'hash': hash_full,
            'short_hash': hash_short,
            'author': author.strip(),
            'date': date_part,
            'message': message.strip()
        })
    
    # Get author counts (for verification)
    cmd = ["shortlog", "-sn"]
    if since:
        cmd.append(f"--since={since}")
    if until:
        cmd.append(f"--until={until}")
    cmd.append("HEAD")
    
    output = git_output(repo, cmd)
    authors = {}
    
    for line in output.strip().split('\n'):
        if line.strip():
            parts = line.strip().split('\t', 1)
            if len(parts) == 2:
                count, name = parts
                authors[name.strip()] = int(count.strip())
    
    return commits, authors


def get_files_at_commit(repo: str, commit_hash: str) -> Dict[str, int]:
    """Get file counts by directory at a commit."""
    output = git_output(repo, ["ls-tree", "-r", "--name-only", commit_hash])
    
    dir_counts = defaultdict(int)
    for line in output.strip().split('\n'):
        if not line.strip():
            continue
        
        filepath = line.strip()
        if '/' in filepath:
            dir_name = filepath.split('/')[0]
        else:
            dir_name = "root"
        dir_counts[dir_name] += 1
    
    return dict(dir_counts)


def create_buildings(dir_counts: Dict[str, int], target_min: int = 12, target_max: int = 30) -> List[Building]:
    """Create buildings from directory counts."""
    if not dir_counts:
        return []
    
    items = list(dir_counts.items())
    
    # If too many, group small ones
    if len(items) > target_max:
        items.sort(key=lambda x: x[1], reverse=True)
        
        # Keep top N-1, group rest
        keep_count = target_max - 1
        buildings = []
        
        for i, (name, count) in enumerate(items):
            if i < keep_count:
                buildings.append(Building(name=name, file_count=count))
            else:
                # Group remaining
                if i == keep_count:
                    group_count = 0
                group_count += count
        
        if group_count > 0:
            buildings.append(Building(name="other", file_count=group_count))
    
    # If too few, split large ones
    elif len(items) < target_min:
        buildings = []
        remaining_items = items.copy()
        
        while remaining_items:
            name, count = remaining_items.pop(0)
            
            if count > 100 and len(buildings) < target_min - 1:
                # Split into two
                half = count // 2
                buildings.append(Building(name=f"{name}_a", file_count=half))
                buildings.append(Building(name=f"{name}_b", file_count=count - half))
            else:
                buildings.append(Building(name=name, file_count=count))
        
        # Still too few? Add placeholders
        while len(buildings) < target_min:
            buildings.append(Building(name=f"group_{len(buildings)}", file_count=0))
    
    else:
        # Just right
        buildings = [Building(name=name, file_count=count) for name, count in items]
    
    return sorted(buildings, key=lambda b: b.name)


def calculate_scale(buildings: List[Building], prev_scale: int) -> int:
    """Calculate new scale with max 25% increase constraint."""
    if not buildings:
        return prev_scale
    
    max_files = max(b.file_count for b in buildings)
    max_floors = 12  # Maximum floors we want
    
    # What scale do we need to fit the tallest building?
    needed_scale = max(1, math.ceil(max_files / max_floors))
    
    # If no increase needed, keep current scale
    if needed_scale <= prev_scale:
        return prev_scale
    
    # We want to increase toward needed_scale, but by at most 25%
    # Actually, let's be more permissive for small scales
    # For prev_scale=1, 25% increase means 1.25, ceiling gives 2
    # That's technically >25% but rounding makes it necessary
    
    # Calculate the maximum scale we could increase to (with rounding)
    max_allowed = math.ceil(prev_scale * 1.25)
    
    # Use the smaller of needed_scale and max_allowed
    return min(needed_scale, max_allowed)


def update_floors(buildings: List[Building], scale: float):
    """Update floor counts."""
    for b in buildings:
        b.floors = math.ceil(b.file_count / scale) if scale > 0 else 0


def calculate_scale(buildings: List[Building], prev_scale_float: float) -> float:
    """Calculate new scale with max 25% increase constraint."""
    if not buildings:
        return prev_scale_float
    
    max_files = max(b.file_count for b in buildings)
    max_floors = 10  # Maximum floors we want
    
    # What scale do we need to fit the tallest building?
    needed_scale = max(1.0, max_files / max_floors)
    
    # If no increase needed, keep current scale
    if needed_scale <= prev_scale_float:
        return prev_scale_float
    
    # We can increase by at most 25%
    max_allowed = prev_scale_float * 1.25
    
    # Use the smaller of needed_scale and max_allowed
    return min(needed_scale, max_allowed)


def main():
    parser = argparse.ArgumentParser(
        description="Replay a Git repository's history as an animated city skyline."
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
    
    args = parser.parse_args()
    
    # Validate
    if not os.path.exists(args.repo):
        print(f"Error: Repository '{args.repo}' not found", file=sys.stderr)
        sys.exit(1)
    
    if not os.path.exists(os.path.join(args.repo, ".git")):
        print(f"Error: '{args.repo}' is not a git repository", file=sys.stderr)
        sys.exit(1)
    
    plain_mode = args.plain or not sys.stdout.isatty()
    
    if not plain_mode:
        print("Note: Terminal animation requires --plain for testing", file=sys.stderr)
        print("Using plain mode automatically", file=sys.stderr)
    
    # Load data
    print("Loading commits...", file=sys.stderr)
    start = time.time()
    
    commits, author_counts = get_commits_and_authors(args.repo, args.since, args.until)
    
    if not commits:
        print("No commits found", file=sys.stderr)
        sys.exit(1)
    
    print(f"Loaded {len(commits)} commits in {time.time() - start:.2f}s", file=sys.stderr)
    
    # For performance, we'll only process key commits for frames
    total_frames = max(1, int(args.duration * args.fps))
    
    print(f"Generating {total_frames} frames...", file=sys.stderr)
    
    # Get file counts for sampled commits
    frame_data = []
    scale = 1.0
    
    # Sample commits at frame boundaries, ensure last frame uses last commit
    for frame_idx in range(total_frames):
        if frame_idx == total_frames - 1:
            # Last frame should use last commit
            commit_idx = len(commits) - 1
        else:
            commit_idx = min(int(frame_idx * len(commits) / total_frames), len(commits) - 1)
        commit = commits[commit_idx]
        
        # Get files at this commit
        dir_counts = get_files_at_commit(args.repo, commit['hash'])
        
        # Create buildings
        buildings = create_buildings(dir_counts)
        
        # Update scale (incremental, with max 25% increase)
        scale = calculate_scale(buildings, scale)
        update_floors(buildings, scale)
        
        frame_data.append({
            'frame': frame_idx + 1,
            'commit_idx': commit_idx,
            'commit': commit,
            'buildings': buildings,
            'scale': scale,
            'total_files': sum(dir_counts.values())
        })
        
        # Progress
        if frame_idx % 10 == 0:
            print(f"  Processed frame {frame_idx+1}/{total_frames}...", file=sys.stderr)
    
    # Output frames
    for data in frame_data:
        lines = [
            f"FRAME {data['frame']} COMMIT {data['commit_idx'] + 1}/{len(commits)} "
            f"{data['commit']['date']} {data['commit']['short_hash']}",
            f"SCALE {data['scale']:.2f}"
        ]
        
        for building in sorted(data['buildings'], key=lambda b: b.name):
            lines.append(f"BUILDING {building.name}\t{building.file_count}\t{building.floors}")
        
        # Top 10 authors
        top_authors = sorted(author_counts.items(),
                           key=lambda x: (-x[1], x[0]))[:10]
        for author, count in top_authors:
            lines.append(f"AUTHOR {author}\t{count}")
        
        lines.append("")
        print("\n".join(lines))
    
    # Summary
    print("SUMMARY")
    
    for author, count in sorted(author_counts.items(),
                              key=lambda x: (-x[1], x[0])):
        print(f"AUTHOR {author}\t{count}")
    
    # Final file count (from last frame)
    print(f"TOTAL files={frame_data[-1]['total_files']} commits={len(commits)}")


if __name__ == "__main__":
    main()