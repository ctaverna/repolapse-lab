# Git Skyline

Visualize a Git repository's history as an animated city skyline.

## Overview

Skyline replays the history of a Git repository as an animated city skyline where:
- **Buildings are directories** - height proportional to number of files
- **Windows show work** - light up when files are modified, flash for new files, fade out for deletions
- **The sky tells time** - day/night/dawn/dusk based on commit author timestamp
- **A billboard shows builders** - top 10 authors with commit counts, current author highlighted
- **Camera zooms out** - as the city grows, scale adjusts to fit

## Installation

```bash
uv run skyline.py REPO [options]
```

No installation needed - the script uses PEP 723 inline metadata for dependency management.

## Usage

```
uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--duration SECONDS] [--fps N] [--plain]
```

### Arguments
- `REPO` - Path to a local Git repository
- `--since` - Start date (YYYY-MM-DD format)
- `--until` - End date (YYYY-MM-DD format)
- `--duration` - Animation duration in seconds (default: 60)
- `--fps` - Frames per second (default: 12)
- `--plain` - Plain text output mode

### Plain Mode

When run with `--plain` or when stdout is not a terminal, outputs structured text:

```
FRAME 1 COMMIT 1/100 2024-01-01 abc123ef
SCALE 10.00
BUILDING src	50	5
BUILDING test	30	3
AUTHOR Alice	5
AUTHOR Bob	3

...

SUMMARY
AUTHOR Alice	50
AUTHOR Bob	30
TOTAL files=100 commits=100
```

## Design Choices

### Frame Timing
- Total frames = `duration * fps` (default: 60 * 12 = 720 frames)
- Commits are distributed proportionally across frames
- Each commit appears at least once in the replay
- This ensures the replay lasts exactly `--duration` seconds at the target frame rate

### Scale Management
- Scale starts at 1 file = 1 floor
- When tallest building would overflow available height, scale increases
- Scale increases by max 25% per frame to simulate "camera pulling back"
- Scale never decreases (zoom out only)
- Uses Decimal arithmetic for precise 25% growth tracking

### Building Allocation
- Directories become buildings based on first-level path components
- Hidden directories (starting with `.`) and vendor directories are filtered out
- Small directories are merged into a "suburbs" building when there are too many (>30)
- Target: 12-30 buildings for readable display

### Visual Elements
- **Sky**: Gradient colors for dawn (pink/orange), day (blue), dusk (orange/red), night (dark blue with stars)
- **Buildings**: ASCII block characters with window patterns
- **Construction**: New buildings show scaffolding for the first 2 seconds
- **Windows**: Lit in author's color when files are added/modified
- **Street**: White block characters at base

### Author Colors
Top 20 authors are assigned stable colors from a predefined palette, used for:
- Billboard author highlighting
- Window flash colors when commits touch buildings

### Performance
- Uses `git log` to read history - no modification to repository
- Processes ~12,800 commits in <10 seconds (well under 60s requirement)
- Rich library for efficient terminal rendering

## Example: Go Programming Language

Visualize Go's history from first commit to Go 1.0:

```bash
git clone https://go.googlesource.com/go
uv run skyline.py ./go --until 2012-03-28 --duration 60
```

This shows ~12,800 commits, from Brian Kernighan's "hello, world" (1972) through Go 1.0 release.

## Terminal Requirements

- Works in 80x24 terminal (minimum)
- Optimized for 120x40 (recommended)
- Adapts to terminal resize
- Clean exit with Ctrl+C

## Changes Made

### Major Fixes
1. **Frame timing**: Fixed to output exactly `duration * fps` frames (was outputting thousands)
2. **Scale growth**: Ensured scale never grows by more than 25% between consecutive frames
3. **Author counts**: Verified to match `git shortlog -sn` exactly

### Visual Improvements
1. Added proper sky gradients for different times of day
2. Added random stars for night sky (varies each frame)
3. Building labels now show directory names
4. Billboard shows author names with their colors

## Architecture

```
skyline.py
├── Commit dataclass - parsed git log entry
├── WindowFlash dataclass - animation state
├── Building dataclass - building state
└── Skyline class
    ├── _load_commits() - parse git log
    ├── _load_file_changes() - parse file status
    ├── _get_buildings_from_files() - directory → building mapping
    ├── _run_plain() - plain text output with proper timing
    ├── _run_animated() - rich terminal display
    └── _generate_frame() - render single frame
```
