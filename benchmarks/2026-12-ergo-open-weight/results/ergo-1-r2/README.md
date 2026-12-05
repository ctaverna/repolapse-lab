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
- `--duration SECONDS` — replay length, default 60. The final city is then held
  for three more seconds with a summary panel.
- `--fps N` — frame rate, default 12.
- `--plain` — print the frames as text instead of drawing them. This also
  happens automatically whenever stdout is not a terminal.

Ctrl+C exits cleanly. The display adapts to the terminal size; 120x40 and 80x24
are the primary targets.

## Main design choices

- **Stable city plan, contemporary names.** The whole history is read first. A
  tree of final directory sizes is cut at a threshold chosen to give about 18
  buildings (12–30 for unusual repositories). Large directories are split into
  subdirectories; the small top-level directories share a `suburbs` building,
  and files directly in the repository root get a `root` building. The plan is
  fixed for the whole replay, so buildings do not jump around as files come and
  go. The *label* of a building, however, is the deepest directory that
  currently contains all of its files: the 1972 hello-world file is shown in
  `testdata`, not in a `pkg` district that only fills out decades later.
- **Replay and pacing.** Commits are applied oldest first. Frames are spread
  over the requested duration with a gentle ease-in: the early, sparse years
  get more screen time, while the busy later years are compressed. All commits
  are applied exactly once, and the last commit lands on the last frame.
- **Camera.** The scale is files-per-floor. Scales are computed for the whole
  replay as non-decreasing integer quarter-file units: a backward pass starts
  the zoom early enough that the scale never has to grow by more than 25%
  between two frames. The plain-mode camera allows 28 floors, so the city uses
  most of a 40-row terminal; the renderer pulls back a little further on
  shorter terminals so every roof stays visible. Horizontally, buildings keep
  at least a one-column gap and shrink only as much as needed so that every
  standing building stays visible.
- **Windows.** Window state is kept per building. A commit lights only a
  sparse sample of windows (at most a third of a building's window cells), in
  the author's colour, and they fade over roughly a second and a half. Added
  files use a bright `✦`/`▣` "new construction" flash; deletions flash `×`
  before going dark. This keeps a busy commit from turning a whole building
  into a solid colour block.
- **Sky.** Commit hours are smoothed circularly (so 23:00 to 01:00 moves
  forward), and the sky colours and starlight approach their targets by at
  most a few levels per frame. The result follows the author's local time of
  day without flashing between night and day when consecutive commits are
  hours apart.
- **Rendering.** The terminal version uses `rich` with an alternate-screen
  `Live` display and a cell grid. The sky has a time-of-day gradient, stars,
  sun/moon, a large 3x5 date, and a builders billboard. Construction sites
  have scaffolding and a crane whose mast and arm stay over their own lot;
  roofs are lower-half blocks that sit directly on the top floor. Labels sit
  on one row, each centred on its building and clipped to the space between
  neighbouring centres; narrow terminals use a second row rather than
  shrinking names to nothing. The final summary dims the city and highlights
  the replay totals and top builders.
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