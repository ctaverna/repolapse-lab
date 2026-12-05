# Git Skyline

A terminal program that replays the history of a Git repository as an animated city skyline.

Every directory of the codebase is a building. As commits play, buildings rise, windows light up where people are working, new districts go up under construction, and the camera pulls back as the city outgrows the screen.

## Requirements

- Python 3.12+
- Git
- `uv` (for running)
- A terminal with ANSI color support (for rich visualization)

## Installation

1. Install `uv` if you don't have it:
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Clone this repository:
   ```bash
   git clone <repository-url>
   cd <repository-directory>
   ```

## Usage

```bash
uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--duration SECONDS] [--fps N] [--plain]
```

- `REPO`: Path to a local Git repository
- `--since`: Start date (YYYY-MM-DD)
- `--until`: End date (YYYY-MM-DD)
- `--duration`: Duration of the animation in seconds (default: 60)
- `--fps`: Frames per second (default: 12)
- `--plain`: Plain text output mode (for testing/debugging)

## Example

```bash
uv run skyline.py ./go --since 2009-11-10 --until 2012-03-28 --duration 60 --fps 12
```

## Plain Mode

Plain mode outputs text-based frames that can be used for testing and verification:

```bash
uv run skyline.py ./go --since 2009-11-10 --until 2009-11-11 --plain
```

## Changes Made Based on Review

1. **Performance Improvements**:
   - Switched from `git show` to `git diff-tree` for faster change detection
   - Pre-process commit changes for efficiency in both plain and rich modes
   - Optimized the data structures to track file counts instead of file lists

2. **Animation Fixes**:
   - Implemented proper time-based animation instead of one frame per commit
   - Added interpolation between commits for smooth animation
   - Fixed frame counting to properly represent animation progress

3. **Scale Fixes**:
   - Implemented dynamic scale adjustment with maximum 25% growth per frame
   - Scale now targets approximately 30 floors maximum height
   - Fixed scale initialization to work properly from the start

4. **Drawing Fixes**:
   - Improved building drawing to actually show content
   - Added better building sorting and visualization
   - Different building characters for different heights
   - Fixed layout calculations to better fit terminal width

5. **State Management**:
   - Fixed "COMMIT 0/0" issue by properly tracking commit index
   - Improved initial state loading from first commit
   - Better handling of commit advancement timing

6. **Error Handling**:
   - Improved robustness of Git command execution
   - Better handling of initial commits without parents

## Plain Mode

Plain mode now correctly implements:
- Time-based animation with proper frame count
- Accurate scale adjustment with max 25% growth per frame
- Proper commit indexing (shows the correct commit number)
- Efficient processing of large repositories

## Design Choices

1. **Building Representation**: Each top-level directory and subdirectory under `src/pkg` is represented as a building. This balances detail with readability.

2. **Visual Elements**:
   - Buildings grow based on file count (1 floor = current scale files)
   - Scale auto-adjusts when buildings grow too tall (max 25% growth per frame)
   - The sky reflects the time of day based on commit timestamp
   - Buildings show different characters based on height (█ for tall, ▓ for medium, ▒ for short)
   - A ticker shows commit hash, author, and message
   - A billboard shows top authors with commit counts

3. **Animation**:
   - Time-based animation spreads commits evenly across duration
   - Smooth transitions between commits
   - Camera automatically zooms out as city grows

3. **Color Scheme**:
   - Sky colors change based on time of day (light blue for morning, navy for night)
   - Buildings are shown with simple ASCII art
   - Authors have consistent colors throughout the animation

4. **Performance**: The implementation uses efficient Git commands and avoids loading unnecessary data.

5. **Plain Mode**: Provides a way to verify calculations without graphical output, following the exact format specified in requirements.

## Testing

The plain mode output allows verification of:
- Correct building file counts
- Proper scale adjustment
- Accurate author commit counts
- Frame-by-frame commit progression

## Limitations

- Currently only shows file additions, not deletions (though deletions are tracked)
- Window activity decay is simple
- Building representation is basic ASCII art

## License

MIT