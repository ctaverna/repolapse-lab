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

## Design Choices

1. **Building Representation**: Each top-level directory and subdirectory under `src/pkg` is represented as a building. This balances detail with readability.

2. **Visual Elements**:
   - Buildings grow vertically based on file count
   - The sky reflects the time of day of each commit
   - Windows light up to show recent activity by authors
   - The scale automatically adjusts to keep the tallest building visible
   - A billboard shows top authors and highlights the current commit's author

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