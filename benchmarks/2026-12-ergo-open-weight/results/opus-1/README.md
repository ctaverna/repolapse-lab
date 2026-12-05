# skyline.py

Replays the history of a Git repository as a city seen from the side. Directories are buildings,
commits light their windows, new districts go up under cranes, and the camera pulls back as the
city grows.

## Running it

```
uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--duration SECONDS] [--fps N] [--plain]
```

For example, the history of Go from "hello, world" (1972) to Go 1.0:

```
uv run skyline.py ./go --until 2012-03-28
```

`rich` is the only dependency. It is declared inline (PEP 723), so `uv run` installs it. Reading the
12,795 commits takes about a second. The replay lasts `--duration` seconds (default 60) at `--fps`
frames per second (default 12). The final city then stays on screen for three seconds with a
summary. Ctrl+C restores the terminal and exits.

With `--plain`, or when standard output is not a terminal, the program prints the frames as text
in the format from the brief and does not sleep.

## What you see

- **Buildings are directories.** Height is `ceil(files / scale)` floors, one terminal row per floor.
  Buildings are ordered by path, so `cmd`, `pkg`, `test` and `doc` stand together as districts, and
  each district has its own facade colour. Labels are on the street, in two staggered rows.
- **Windows show work.** Every file has a fixed window (a hash of its path). A modified file lights
  its window in the author's colour, and the light fades over about 1.6 seconds. An added file
  flashes white, then turns into a solid block in the author's colour ("new construction"). A
  deleted file shows a red `x` that fades to a dark dot. A street label also briefly takes the
  colour of whoever last worked in that building.
- **The city changes shape.** A building whose directory appears goes up as an orange scaffold,
  with a tower crane whose hook moves, before it becomes a normal building. A building whose
  directory empties collapses into rubble and dust, then leaves the skyline. In Go you can watch
  `src/lib` come down while the `src/pkg` buildings go up in June 2009, and `gofix` become `fix`.
- **The sky tells the time.** The clock follows the author's local time (`%aI`): night with
  twinkling stars and a moon, then dawn, day with a sun moving across the sky, and dusk. The sky is
  eased over a few frames so it does not strobe when consecutive commits come from different time
  zones. The date is drawn in large block digits, with the weekday, local time and UTC offset below.
- **The billboard** lists the top ten builders so far, each in a colour that stays theirs for the
  whole replay. The ten most prolific authors overall get the most distinct colours. The author of
  the current commit is highlighted. If they are not in the top ten, they appear under the board.
- **The ticker** at the bottom shows the short hash, author and subject of the current commit.
- **The camera.** When the tallest building would not fit, the scale (`1 floor = N files`, always
  shown) climbs to the next round number with some headroom. It climbs over several frames (7 to
  25% per frame), so every building shrinks together. The label turns yellow and reads "camera
  pulling back" while this happens. The scale never goes back down. Horizontally, the space for each
  building only ever narrows: buildings get thinner and slide sideways as new ones arrive, and the
  whole city stays centred. Early on, Kernighan's single building stands alone in the middle of the
  street.

## Design choices

- **Exact numbers.** One `git log --reverse` lists the commits. One `git diff-tree --stdin` then
  diffs each commit against the *previously replayed* commit (not its parent), so the city always
  matches that commit's real tree, merges included. The repository is only read.
- **Choosing buildings.** Each directory is weighted by its peak file count over the replay. Peaks
  are sampled every ~1/400th of the history, so the 581 `lib/time/zoneinfo` files that existed for
  a single day in 2012 do not get buildings. Directories heavier than a threshold are split into
  their subdirectories plus a "files directly in here" building (`test/fixedbugs/*`). Small
  siblings are grouped alphabetically into neighbourhood buildings (`src/pkg/[mime..tabwriter]`,
  labelled `pkg m-t`), and leftover crumbs go to a single `suburbs` building. The program searches
  for the threshold that gives about 26 buildings, between 12 and 30. Every path maps to exactly
  one building.
- **Pacing.** Time is shared evenly between commits, except that long silences in the history
  linger a little. So 1972, 1974 and 1988 each stay readable for most of a second before 2008
  arrives.
- **Scale arithmetic.** The scale is stored in hundredths. Below 4 it moves in quarters, above 4 in
  whole numbers. That keeps `files / scale` exact even in floating point, and keeps each step
  within the 25% limit. If a spike that started a pull-back disappears before the camera finishes,
  the camera stops at the next round number instead of zooming out for nothing. Plain mode uses
  the geometry of a 120×40 terminal.
- **Rendering.** Each frame is drawn into a grid of cells (character, foreground, background), then
  written in one go to the alternate screen with run-length-encoded colour codes. A frame takes
  about 1 ms to build at 120×40, so 12 fps holds easily. Output is 24-bit colour; `rich` detects the
  terminal's colour support and converts the colours for terminals with fewer. The terminal size is
  checked every frame, so resizing just re-lays out the city. Labels never collide, and the layout
  shrinks the billboard, date font and building widths down to 80×24.
