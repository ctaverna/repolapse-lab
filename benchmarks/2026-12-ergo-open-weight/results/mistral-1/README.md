# Git Skyline

A terminal program that replays the history of a Git repository as an animated city skyline.

## How to Run

```
uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD] \
    [--duration SECONDS] [--fps N] [--plain]
```

### Examples:

1. Visualize Go repository up to Go 1.0 (March 2012):
```
uv run skyline.py ./go --until 2012-03-28 --duration 60 --fps 12
```

2. Run in plain mode for testing/debugging:
```
uv run skyline.py ./go --since 2009-11-10 --until 2009-12-01 --plain
```

## Main Design Choices

1. **Buildings as Directories**: Each significant directory in the repository becomes a building. The `src/` directory is split into subdirectories like `src/cmd`, `src/pkg`, etc., while smaller directories are grouped into "suburbs".

2. **File Count = Building Height**: A building's height represents the number of files it contains, using a dynamic scale (e.g., "1 floor = 20 files").

3. **Dynamic Scale**: When buildings grow too tall, the scale automatically adjusts to keep them visible, simulating a camera zooming out.

4. **Author Colors**: Each author gets a unique color. Windows light up in the author's color when they modify files.

5. **Time of Day**: The sky changes based on when commits were made (day/night/moon/stars).

6. **Construction Sites**: New buildings start as construction sites (with cranes) before becoming proper buildings.

## Implementation Notes

- **Git Integration**: Uses `git log`, `git ls-tree`, and `git diff` to extract commit history and changes.
- **Performance Optimizations**:
  - Caches commit file changes to avoid repeated Git commands
  - Limits window updates to improve rendering speed
  - Handles terminal resizing
- **Terminal Visualization**: Uses the `rich` library for colored ASCII art.
- **Plain Mode**: Provides structured output for testing and scripting.

## Requirements

- Python 3.12+
- `uv` for dependency management
- Git repository
- Optional: `rich` for visualization (automatically installed)

## Limitations

- File counting is simplified - a production version would track file size changes too.
- Building appearance is basic due to terminal character limitations.
- Performance may degrade with very large repositories (>10,000 commits).