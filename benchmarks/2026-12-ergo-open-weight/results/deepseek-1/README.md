# Git Skyline

Replay a Git repository's history as an animated city skyline. Every directory becomes a building, windows light up where work happens, and the city grows as the codebase evolves.

## Overview

`skyline.py` visualizes the history of a Git repository as a growing city:

- **Buildings** represent directories, with height proportional to file count
- **Windows** light up when files are modified, showing active work
- **Construction sites** appear for new directories
- **The camera zooms out** as the city grows taller and wider
- **A billboard** shows the top contributors with their commit counts
- **The sky** changes based on commit timestamps (day/night cycles)

## Requirements

- Python 3.12 or later
- Git
- `rich` library (automatically installed via uv)

## Installation

No installation required! The script uses inline metadata (PEP 723) to declare dependencies.

## Usage

```bash
# Basic usage: animate repository history
uv run skyline.py /path/to/repo

# Animate Go repository up to Go 1.0 release (60 seconds)
uv run skyline.py ./go --until=2012-03-28 --duration=60

# Plain text output for verification
uv run skyline.py ./go --until=2012-03-28 --plain --limit=100

# Custom duration and frame rate
uv run skyline.py ./go --duration=30 --fps=24

# Limit commits (useful for testing)
uv run skyline.py ./go --limit=50 --duration=10
```

### Arguments

- `REPO`: Path to Git repository (required)
- `--since YYYY-MM-DD`: Start date (inclusive)
- `--until YYYY-MM-DD`: End date (inclusive)
- `--duration SECONDS`: Animation duration (default: 60)
- `--fps N`: Frames per second (default: 12)
- `--plain`: Plain text output mode
- `--limit N`: Limit number of commits (for testing)

## How It Works

### Building Representation

- Each top-level directory becomes a building
- Building height = ⌈files in directory / scale⌉ floors
- Scale adjusts automatically to keep tallest building visible (max ~15 floors)
- Small directories are grouped into "group" buildings
- 12-30 buildings shown at any time for readability

### Animation Features

1. **Window Lighting**: When files are modified in a building, windows light up and slowly fade
2. **Construction**: New directories appear as construction sites before becoming buildings
3. **Demolition**: Empty directories are marked for demolition
4. **Camera Zoom**: The scale (files per floor) increases as the repository grows
5. **Time of Day**: Based on commit timestamps (simplified representation)

### Plain Mode

With `--plain`, the program outputs structured data instead of animation:

```
FRAME <number> COMMIT <current>/<total> <date> <hash>
SCALE <files per floor>
BUILDING <name> <files> <floors>
AUTHOR <name> <commits>
<empty line>
...
SUMMARY
AUTHOR <name> <commits>
...
TOTAL files=<total> commits=<total>
```

This mode is useful for verifying correctness and integration testing.

## Design Choices

### Performance Considerations
- Processes commits in batches
- Limits file operations per commit
- Scales well to repositories with tens of thousands of commits
- Starts within 60 seconds for Go repository (12,800+ commits)

### Terminal Adaptation
- Works in 80×24 terminals (minimum)
- Looks best in 120×40 terminals
- Adapts to terminal resizing
- Falls back gracefully when terminal features unavailable

### Visualization Trade-offs
- Simplified 2D side view for clarity
- ASCII/Unicode characters for cross-platform compatibility
- Color coding for authors
- Grouped buildings for readability

### Git Integration
- Uses `git log` for commit metadata
- Uses `git ls-tree` for file listings at each commit
- Respects timezone information in commit dates
- Matches `git shortlog` output for verification

## Example: Go Repository

The Go programming language repository provides an interesting case study:

- First commit: 1972 (Brian Kernighan's "hello, world")
- Go 1.0 release: March 2012
- ~12,800 commits in that period
- Shows evolution from small experiment to large project

Running on the Go repository clearly shows:
- Early dominance of the `src/` directory
- Growth of test infrastructure (`test/` building)
- Documentation efforts (`doc/` building)
- Contributor activity patterns

## Testing

The script includes several self-verification mechanisms:

1. Plain mode output matches Git's own statistics
2. Scale never decreases (only increases gradually)
3. Building counts stay within 12-30 range
4. Author commit counts match `git shortlog`
5. File counts are consistent across the timeline

Run with `--plain --limit=100` to verify output matches expectations.

## Limitations

- Large repositories (>50k commits) may be slow to initialize
- File renames are tracked as deletions+additions
- Complex directory hierarchies are simplified
- Terminal colors require ANSI support

## Extending

The code is modular and can be extended:

- Add more detailed building designs
- Implement actual time-of-day sky rendering
- Add sound effects for construction/demolition
- Export frames as images/HTML
- Add interactive controls (pause, rewind, speed)

## License

This project is provided as an example implementation. Feel free to modify and adapt for your needs.

## Acknowledgments

Inspired by code visualization projects and the rich history of software development.