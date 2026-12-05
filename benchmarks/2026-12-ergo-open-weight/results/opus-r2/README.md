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
  Buildings are grouped by neighbourhood (`src/cmd`, `src/pkg`, `test`, ...), and each
  neighbourhood has its own facade colour. Under the street, every building has its name in one
  row, centred under it, and a bracket below the names spans each neighbourhood
  (`└──── src/pkg ────┘`).
- **Names say what is inside now.** A building that holds one directory is named after it
  (`runtime`, `crypto`, `fixedbugs`). A building that groups small sibling directories is named
  after its largest member *at that moment*, with a `+` when it has company (`os+`, `image+`). So
  in 1972 Kernighan's `hello.b` stands in a building called `debug` (it lives in
  `src/pkg/debug/macho/testdata`), and the same building is called `encoding+` by 2012.
- **Buildings differ.** Each building has its own roof (flat, antenna with a beacon on tall towers,
  stepped crown, water tank, spire, copper dome), window pattern (grid, dense office, ribbon
  windows, glass mullions), shade and width. By day the windows reflect the sky. At night some
  windows glow amber. Cars drive along the street.
- **Windows show work.** Every file has a fixed window (a hash of its path). A modified file lights
  its window in the author's colour, and the light fades over about 1.6 seconds. An added file
  flashes white, then turns into a solid block in the author's colour ("new construction"). A
  deleted file flashes a red `x`, and the window goes dark before it recovers. A street label also
  briefly takes the colour of whoever last worked in that building.
- **The city changes shape.** A new building goes up inside orange scaffolding. At most one tower
  crane per 40 columns is put up, and never two cranes over the same spot. Other sites get a hoist
  on the side of the scaffold. A building whose directory empties collapses into rubble and dust.
  A caption under the date says what is happening ("▲ going up: src/pkg/os, src/pkg/net +5
  ▼ coming down: src/lib"), so the June 2009 move from `src/lib` to `src/pkg` reads as one event.
- **The sky tells the time.** See "The sky" below. Night has twinkling stars and a moon, dawn and
  dusk are orange at the horizon, and the sun crosses the sky by day. Sunrise and sunset follow the
  season, so 18:27 in November is night and 18:27 in June is still day.
- **The header** (title, the date in large block digits, then weekday, local time, UTC offset,
  scale, file and building counts) sits on a dark glass panel. It is always white on dark, by day
  and by night, so it never flashes and the secondary lines stay readable.
- **The billboard** lists the top ten builders so far, each in a colour that stays theirs for the
  whole replay. The ten most prolific authors overall get the most distinct colours. The author of
  the commit on screen is highlighted. If they are not in the top ten, they appear under the board.
- **The ticker** at the bottom shows the short hash, author and subject of the commit on screen.
- **The camera.** When the tallest building would not fit, the scale (`1 floor = N files`, always
  shown) climbs to the next round number with some headroom. It climbs over several frames (5% per
  frame, up to 12% when the city badly overflows, and never the whole way in one frame). The city
  is clipped under the header like the edge of a camera frame, so a tower that outgrows the view is
  cut off until the camera catches up. While the camera pulls back, the top edge of the previous
  view is drawn as a dashed yellow frame labelled "camera pulling back". This frame sinks towards
  the street together with the buildings, so the zoom is visible without reading any numbers. The
  scale label pulses at the same time. The scale never goes back down. Horizontally, buildings get
  thinner and slide sideways as new ones arrive, so the whole city stays visible and centred. After
  a demolition they slowly widen again.

## The sky

At full speed a frame applies about 18 commits, made at all hours and in many time zones. Showing
the sky of the last one made it strobe. Easing it towards the last commit made it lag behind the
clock. Now the animated view does two things:

1. **The sky moves like a time-lapse.** Its clock moves towards the commit applied in this frame
   whose time of day is closest to it, and its colour may change by at most 10 brightness levels
   (out of 255) per frame. Deep night and full day have a constant colour, so the sky crosses them
   at once. Dawn and dusk take about a second.
2. **The frame shows the commit that matches the sky.** Of the commits the frame applied, the
   clock, ticker and highlighted author show the one whose time of day looks most like the sky
   now on screen.

So the sky shows the time of the commit on screen, or the closest the frame allows, and it never
jumps. Measured on the zenith over the whole Go replay at 120×40, brightness changes by about 3
levels per frame on average, 10 at the 95th percentile and 16 at most (before: 9 on average and
more than 60 in the worst 5% of frames). The season (sunrise and sunset times) also changes
gradually, so the jump from July 1972 to January 1974 does not flash. Plain mode is not affected:
its `COMMIT` line is always the last commit applied.

## Design choices

- **Exact numbers.** One `git log --reverse` lists the commits. One `git diff-tree --stdin` then
  diffs each commit against the *previously replayed* commit (not its parent), so the city always
  matches that commit's real tree, merges included. The repository is only read.
- **Choosing buildings.** Each directory is weighted by its peak file count over the replay. Peaks
  are sampled every ~1/400th of the history, so the 581 `lib/time/zoneinfo` files that existed for
  a single day in 2012 do not get buildings. Directories heavier than a threshold are split into
  their subdirectories plus a "files directly in here" building (`test/fixedbugs/*`). Small
  siblings are grouped into neighbourhood buildings (`src/pkg/[go..mime]` in plain mode, named live
  on screen as described above). Leftover crumbs go to a single `suburbs` building. The program
  searches for the threshold that gives about 20 buildings (18 for Go), so that each name fits
  under its building in one row at 120 columns. Every path maps to exactly one building.
- **Pacing.** Time is shared evenly between commits, except that long silences in the history
  linger a little. So 1972, 1974 and 1988 each stay readable for most of a second before 2008
  arrives.
- **Scale arithmetic.** The scale is stored in hundredths. Below 4 it moves in quarters, above 4 in
  whole numbers. That keeps `files / scale` exact even in floating point, and keeps each step
  within the 25% limit. If a spike that started a pull-back disappears before the camera finishes,
  the camera stops at the next round number instead of zooming out for nothing (the 2012 time-zone
  files take it from 20 to 25 over four frames). Plain mode uses the geometry of a 120×40
  terminal.
- **Rendering.** Each frame is drawn into a grid of cells (character, foreground, background), then
  written in one go to the alternate screen with run-length-encoded colour codes. A frame takes
  about 1.5 ms to build at 120×40, so 12 fps holds easily. Output is 24-bit colour; `rich` detects
  the terminal's colour support and converts the colours for terminals with fewer. The terminal
  size is checked every frame, so resizing just re-lays out the city. The layout shrinks the
  billboard, date font and building widths down to 80×24.

## Changes after the first review

| Review point | Change |
| --- | --- |
| Labels like `pkg a-e`, two staggered rows | One row of real directory names, one under each building, plus neighbourhood brackets. About 20 buildings instead of 26, so the names fit. |
| `pkg a-e` in 1972 | Group buildings are named after their largest member at that moment. |
| Grey text vanishing on a day sky | Header on a dark glass panel, light ink at all times. |
| Sky lagging the clock (18:27 in November, sun high) | The frame shows the commit matching the sky. Sunrise and sunset follow the season. |
| Every building looks the same | Six roof types, four window patterns, varied shades and widths, amber night windows, traffic. |
| Nine overlapping cranes in 2009 | At most one crane per 40 columns, never overlapping. Other sites get a hoist. A caption names what goes up and comes down. |
| Zoom hard to notice | The edge of the previous view sinks with the city, a "camera pulling back" label and a pulsing scale. The city is clipped at the frame edge. The pull-back is never done in one frame. |
| Flickering sky | Time-lapse sky with a colour-change limit per frame (see "The sky"). |
| Date flashing white/dark blue | Always white, on the panel. |
