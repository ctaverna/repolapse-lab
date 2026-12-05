#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "rich>=13.0.0",
# ]
# ///

"""
skyline.py - Replay a Git repository's history as an animated city skyline.
Proper incremental implementation.
"""

import sys
import os
import subprocess
import argparse
import math
import time
from datetime import datetime
from typing import List, Dict, Set, Optional, Tuple
from collections import defaultdict
from dataclasses import dataclass, field
import signal


@dataclass
class Building:
    name: str
    file_count: int = 0
    floors: int = 0
    active: bool = True  # True if building currently exists


@dataclass
class Author:
    name: str
    commits: int = 0


def run_git(args: List[str], repo: str) -> str:
    """Run git command."""
    result = subprocess.run(["git", "-C", repo] + args,
                          capture_output=True, text=True)
    if result.returncode != 0:
        return ""
    return result.stdout


def load_commits(repo: str, since: Optional[str], until: Optional[str]) -> List[Dict]:
    """Load all commits with parents."""
    args = ["log", "--reverse", "--format=%H|%h|%aN|%ai|%s|%P"]
    
    if since:
        args.append(f"--since={since}")
    if until:
        args.append(f"--until={until}")
    args.append("HEAD")
    
    output = run_git(args, repo)
    commits = []
    
    for line in output.strip().split('\n'):
        if not line:
            continue
        
        parts = line.split('|', 5)
        if len(parts) < 6:
            continue
        
        hash_full, hash_short, author, date_str, message, parents = parts
        
        commits.append({
            'hash': hash_full,
            'short_hash': hash_short,
            'author': author.strip(),
            'date': date_str.split()[0],  # Just date
            'message': message.strip(),
            'parent': parents.split()[0] if parents.strip() else None
        })
    
    return commits


def get_files_at(repo: str, commit_hash: str) -> Set[str]:
    """Get all files at commit."""
    output = run_git(["ls-tree", "-r", "--name-only", commit_hash], repo)
    return set(line.strip() for line in output.strip().split('\n') if line.strip())


def get_author_counts(repo: str, since: Optional[str], until: Optional[str]) -> Dict[str, int]:
    """Get author commit counts."""
    args = ["shortlog", "-sn"]
    
    if since:
        args.append(f"--since={since}")
    if until:
        args.append(f"--until={until}")
    args.append("HEAD")
    
    output = run_git(args, repo)
    authors = {}
    
    for line in output.strip().split('\n'):
        if line.strip():
            parts = line.strip().split('\t', 1)
            if len(parts) == 2:
                count, name = parts
                authors[name.strip()] = int(count.strip())
    
    return authors


class SkylineTracker:
    """Track skyline state incrementally."""
    
    def __init__(self, repo: str):
        self.repo = repo
        self.files: Set[str] = set()
        self.buildings: Dict[str, Building] = {}
        self.scale = 1
        self.authors: Dict[str, int] = {}
        
    def update_from_commit(self, commit_hash: str, parent_hash: Optional[str]):
        """Update state from commit."""
        if parent_hash:
            # Get changes
            output = run_git(["diff-tree", "--no-commit-id", 
                            "--name-status", "-r", parent_hash, commit_hash], self.repo)
            
            added = set()
            removed = set()
            
            for line in output.strip().split('\n'):
                if not line:
                    continue
                
                parts = line.split('\t', 1)
                if len(parts) == 2:
                    status, filepath = parts
                    if status.startswith('A'):
                        added.add(filepath)
                    elif status.startswith('D'):
                        removed.add(filepath)
                    elif status.startswith('M'):
                        # Count as remove+add
                        removed.add(filepath)
                        added.add(filepath)
            
            # Apply changes
            self.files.difference_update(removed)
            self.files.update(added)
        else:
            # First commit
            self.files = get_files_at(self.repo, commit_hash)
    
    def get_buildings(self) -> List[Building]:
        """Get current buildings."""
        # Count files by directory
        counts = defaultdict(int)
        for f in self.files:
            if '/' in f:
                dir_name = f.split('/')[0]
            else:
                dir_name = "root"
            counts[dir_name] += 1
        
        # Update buildings
        current_dirs = set(counts.keys())
        
        # Mark inactive buildings
        for name, building in self.buildings.items():
            if name not in current_dirs:
                building.active = False
                building.file_count = 0
            else:
                building.active = True
                building.file_count = counts[name]
        
        # Add new buildings
        for dir_name, count in counts.items():
            if dir_name not in self.buildings:
                self.buildings[dir_name] = Building(
                    name=dir_name,
                    file_count=count,
                    active=True
                )
        
        # Return only active buildings
        active_buildings = [b for b in self.buildings.values() if b.active]
        
        # Ensure we have 12-30 buildings
        if len(active_buildings) > 30:
            # Keep largest 25, group rest
            active_buildings.sort(key=lambda b: b.file_count, reverse=True)
            top = active_buildings[:25]
            others = active_buildings[25:]
            
            other_count = sum(b.file_count for b in others)
            if other_count > 0:
                top.append(Building(
                    name="other",
                    file_count=other_count,
                    active=True
                ))
            
            active_buildings = top
        
        return sorted(active_buildings, key=lambda b: b.name)
    
    def update_scale(self, buildings: List[Building]) -> int:
        """Update scale with max 25% increase."""
        if not buildings:
            return self.scale
        
        max_files = max(b.file_count for b in buildings)
        needed = max(1, math.ceil(max_files / 12))  # Max 12 floors
        
        if needed > self.scale:
            max_increase = math.ceil(self.scale * 1.25)
            self.scale = min(needed, max_increase)
        
        return self.scale
    
    def update_floors(self, buildings: List[Building]):
        """Update floor counts."""
        for b in buildings:
            b.floors = math.ceil(b.file_count / self.scale) if self.scale > 0 else 0


def simulate_frames(commits: List[Dict], tracker: SkylineTracker, 
                   total_frames: int, author_counts: Dict[str, int]) -> List[Dict]:
    """Simulate frames."""
    frames = []
    commits_per_frame = max(1.0, len(commits) / total_frames)
    
    for frame_idx in range(total_frames):
        commit_idx = min(int(frame_idx * commits_per_frame), len(commits) - 1)
        commit = commits[commit_idx]
        
        # Update tracker up to this commit
        if commit_idx == 0:
            tracker.update_from_commit(commit['hash'], None)
        else:
            parent = commits[commit_idx - 1]['hash']
            tracker.update_from_commit(commit['hash'], parent)
        
        # Get buildings
        buildings = tracker.get_buildings()
        
        # Update scale
        tracker.update_scale(buildings)
        
        # Update floors
        tracker.update_floors(buildings)
        
        frames.append({
            'frame': frame_idx + 1,
            'commit_idx': commit_idx,
            'commit': commit,
            'buildings': buildings,
            'scale': tracker.scale
        })
    
    return frames


def output_frame(frame_data: Dict, total_commits: int, author_counts: Dict[str, int]) -> str:
    """Output a plain text frame."""
    lines = [
        f"FRAME {frame_data['frame']} COMMIT {frame_data['commit_idx'] + 1}/{total_commits} "
        f"{frame_data['commit']['date']} {frame_data['commit']['short_hash']}",
        f"SCALE {frame_data['scale']}"
    ]
    
    for building in frame_data['buildings']:
        lines.append(f"BUILDING {building.name}\t{building.file_count}\t{building.floors}")
    
    # Top 10 authors
    top_authors = sorted(author_counts.items(),
                       key=lambda x: (-x[1], x[0]))[:10]
    for author, count in top_authors:
        lines.append(f"AUTHOR {author}\t{count}")
    
    lines.append("")
    return "\n".join(lines)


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
        print("Terminal animation requires --plain for now", file=sys.stderr)
        sys.exit(1)
    
    # Load data
    print("Loading commits...", file=sys.stderr)
    start = time.time()
    
    commits = load_commits(args.repo, args.since, args.until)
    if not commits:
        print("No commits found", file=sys.stderr)
        sys.exit(1)
    
    author_counts = get_author_counts(args.repo, args.since, args.until)
    
    print(f"Loaded {len(commits)} commits in {time.time() - start:.2f}s", file=sys.stderr)
    
    # Simulate frames
    total_frames = max(1, int(args.duration * args.fps))
    
    tracker = SkylineTracker(args.repo)
    
    print(f"Simulating {total_frames} frames...", file=sys.stderr)
    sim_start = time.time()
    
    frames = simulate_frames(commits, tracker, total_frames, author_counts)
    
    print(f"Simulated {len(frames)} frames in {time.time() - sim_start:.2f}s", file=sys.stderr)
    
    # Output frames
    for frame_data in frames:
        print(output_frame(frame_data, len(commits), author_counts))
    
    # Summary
    print("SUMMARY")
    
    for author, count in sorted(author_counts.items(),
                              key=lambda x: (-x[1], x[0])):
        print(f"AUTHOR {author}\t{count}")
    
    # Final file count
    final_files = get_files_at(args.repo, commits[-1]['hash'])
    print(f"TOTAL files={len(final_files)} commits={len(commits)}")


if __name__ == "__main__":
    main()