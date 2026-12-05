# skyline.py

Replay a Git repository's history as an animated city skyline in the terminal.
Every building is a directory (or a group of small directories); windows light up
in the author's colour as commits land, new directories rise as construction
sites, emptied ones are demolished, and the sky follows the author's local time
of day.

## Run

```sh
uv run skyline.py /path/to/repo --since 1972-01-01 --until 2012-03-28
```

Options:

- `--since YYYY-MM-DD`, `--until YYYY-MM-DD` — passed to `git log` (the commit
  list is exactly `git log --reverse --since=... --until=... HEAD`).
- `--duration SECONDS` — replay length, default 60 (the final city is then held
  for three more seconds with a summary).
- `--fps N` — frame rate, default 12.
- `--plain` — print the frames as text instead of drawing them. This also
  happens automatically whenever stdout is not a terminal.

Ctrl+C exits cleanly. The display adapts to the terminal size; 120x40 and 80x24
are the primary targets.

## Main design choices

- **Stable city plan.** The whole history is read first. A tree of directory
  sizes is cut at a threshold chosen to give about 20 buildings (12–30 for
  unusual repositories). Large directories are split into subdirectories; the
  small top-level directories share a `suburbs` building, and files directly in
  the repository root get a `.` building. Every file belongs to exactly one
  building. The plan is fixed for the whole replay, so buildings do not jump
  around as files come and go.
- **Replay and pacing.** Commits are applied oldest first. Frames are spread
  over the requested duration with a gentle ease-in: the early, sparse years
  get more screen time, while the busy later years are compressed. All commits
  are applied exactly once, and the last commit lands on the last frame.
- **Camera.** The scale is files-per-floor. Scales are computed for the whole
  replay as non-decreasing integer quarter-file units: a backward pass starts the
  zoom early enough that the scale never has to grow by more than 25% between
  two frames. Buildings therefore shrink smoothly and the camera never zooms
  back in. Horizontally, building widths shrink (and labels use two staggered
  rows) so that every standing building stays visible.
- **Rendering.** The terminal version uses `rich` with an alternate-screen
  `Live` display and a cell grid. The sky is a time-of-day gradient with stars,
  sun/moon, a large 3x5 date, and a builders billboard. Window state is kept
  per building: modified files light the author's colour and fade, added files
  use a bright `▣`/`✦` "new construction" flash, and deletions flash `×` before
  going dark. Construction sites have scaffolding and an animated crane;
  demolished buildings collapse into dust.
- **Numbers.** Per-frame building counts, billboard counts, and the final
  summary come from the same replay. `SUMMARY` lists every author by `%aN`,
  sorted by commit count then name, matching `git shortlog -sn` for the same
  range.

## Plain mode format

Each frame is printed as:

```
FRAME <n> COMMIT <i>/<total> <YYYY-MM-DD> <short-hash>
SCALE <files-per-floor>
BUILDING <name>\t<files>\t<floors>
...
AUTHOR <name>\t<commits>
...

```

followed by `SUMMARY`, all authors, and `TOTAL files=... commits=...`.
