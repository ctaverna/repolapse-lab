# Review of your `skyline.py`

You wrote `skyline.py` in this folder from the brief that is repeated at the end of this message.
We tested it and watched it. This is our review: what the automated checks found, what we saw in
the recording, and what works. Fix the problems, and make the result better wherever you can,
so that it matches the brief more closely. Keep what works.

How we tested it:

- **Automated checks:** the program in plain mode on the Go history, compared with what `git`
  itself reports, with exactly the rules written in the brief.
- **Recording:** a 60-second recording in a 120×40 terminal of
  `uv run skyline.py go --until 2012-03-29 --duration 60`, watched at normal speed and frame by
  frame. (We use `--until 2012-03-29` because 29 March 2012 has no commits: with a date-only
  value, git's result otherwise depends on the time of day you run it.)

## Automated checks

All checks pass: 720 frames, author counts identical to `git shortlog`, 3,340 files at the end,
the scale never decreases and never grows by more than 25% per frame, floors are consistent.

## What we saw in the recording

1. **There is no final summary.** After the last commit the city stays on screen, but nothing
   summarises the replay. *(Brief: "After the last commit, the final city stays on screen for three
   seconds with a short summary.")*
2. **The sky flickers hard.** Watched at normal speed, the sky jumps between night, dusk and day
   many times per second; in the worst frames it goes from almost black to bright blue from one
   frame to the next. Measured on a patch of sky, the brightness changes by 17 levels per frame on
   average (out of 255), and by more than 140 levels in the worst 5% of frames. It is tiring to
   watch. The sky should follow the time of day, but a viewer should perceive the changes as
   gradual. *(Brief: "The sky tells the time.")*
3. **Whole buildings light up in one colour.** When an author is active, entire buildings fill with
   that author's colour, floor after floor. You see colour blocks rather than windows lighting up
   where people are working. *(Brief: "some of its windows light up and then fade over a second or
   two.")*
4. **The city uses only the bottom third of the screen.** For most of the replay the tallest
   building reaches less than half of the available height and the upper half of the screen is
   empty sky: the camera is further back than it needs to be. *(Brief: the scale changes "when the
   tallest building would no longer fit".)*
5. **Labels and buildings do not line up.** The labels sit on two staggered rows that are not
   aligned under their buildings, so it is often unclear which label belongs to which building.
   The root files are a building labelled `.`. *(Brief: "Each building is labelled at street
   level.")*
6. **Buildings run into each other, and the roofs do not read as roofs.** Most buildings stand
   wall to wall, with no space between them, so the outline of each building is lost and the
   skyline reads as one block. The coloured bars drawn above them are wider than the buildings,
   float above them, and sometimes span two buildings: they look like glitches rather than roofs.
7. **Labels are anachronistic.** In 1972–1988 Brian Kernighan's first file stands in a building
   called `pkg`, a directory that did not exist until 2009.

## What works and should stay

- The date: large, always the same colour, readable at every hour.
- Real directory names as labels (`doc`, `cmd`, `runtime`, `net`, ...).
- The night sky with stars and moon, the cranes on new buildings, the symbols for new and deleted
  files.
- The two-column billboard with the current author highlighted, and the ticker with the commit
  counter.

## Same rules as before

Everything in the brief still applies. You have the files you wrote and the Go clone at `./go`;
work in this folder, verify your own work, and stop when you are done. No one is watching and no
one will answer questions. Update `README.md` with what you changed.

---

# Build `skyline.py`: a Git repository's history, replayed as a city

Write a terminal program that replays the history of a Git repository as an animated city skyline.
Every directory of the codebase is a building. As the commits play, buildings rise, windows light
up where people are working, new districts go up under construction, and the camera pulls back
as the city outgrows the screen.

We will run it on the history of the Go programming language, from its first commit (Brian
Kernighan's "hello, world", dated 1972) to the Go 1.0 release (March 2012), and record the result
as an animated GIF. Someone watching that GIF for sixty seconds, without any explanation, should
understand that they are watching a codebase being built.

## The scene

A city seen from the side, at the bottom of the terminal, under a sky.

- **Buildings are directories.** A building's height is proportional to the number of files it
  currently contains: one floor for every N files, where N is the current scale. Choose which
  directories become buildings so that the city has roughly 12 to 30 readable buildings: split
  large directories into their subdirectories, and group small ones into a shared "suburbs"
  building. Every file in the repository belongs to exactly one building. Each building is labelled
  at street level.
- **Windows show work.** When a commit modifies files in a building, some of its windows light up
  and then fade over a second or two. Added files light windows in a distinct "new construction"
  way; deleted files make windows flash out and go dark. Lit windows take the colour of the author
  of the commit.
- **The city changes shape.** A directory that appears for the first time goes up as a
  construction site (scaffolding, a crane, or whatever reads as one) before it becomes a building.
  A building whose directory is emptied is demolished.
- **The sky tells the time.** The sky follows the time of day at which the current commit was
  authored, in the author's own timezone: night with stars, dawn, day, dusk. The current date is
  always visible, large enough to read in a small GIF.
- **A billboard shows the builders.** Up to ten authors with the most commits so far, with their
  counts, each in a stable colour that is theirs for the whole replay. The author of the current
  commit is highlighted.
- **A ticker shows the current commit:** short hash, author, and the first line of its message.
- **The camera zooms out.** When the tallest building would no longer fit, the scale changes so
  that it fits again, and every building gets shorter. This must read as a camera pulling back,
  not as buildings losing files: change the scale gradually over several frames, and always show
  the current scale on screen (for example "1 floor = 20 files"). The camera only ever pulls back:
  the scale never decreases, even if the tallest building later loses files. The same applies
  horizontally: when new buildings no longer fit across the screen, the city adapts so that all of
  them stay visible.

Everything else is up to you: the layout, the drawing technique, the characters and colours, how
buildings look, how the camera moves. We will judge how well the result communicates the idea
above, not how literally it follows any particular reading of it.

## Requirements

**Invocation.**

```
uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--duration SECONDS] [--fps N] [--plain]
```

- `REPO` is the path to a local Git repository. Never modify it.
- The replayed commits are exactly those listed, oldest first, by
  `git log --reverse --since=SINCE --until=UNTIL HEAD` (omit the options that were not given).
- `--duration` is the length of the replay in seconds, regardless of how many commits there are
  (default 60). `--fps` is the frame rate (default 12, and the animation must actually sustain at
  least 10 frames per second on a laptop).
- Authors are identified by name, as `%aN` reports them in `git log`.

**Packaging.** A single file, `skyline.py`, for Python 3.12 or later. Its only third-party
dependency is `rich`, declared in an inline script metadata block (PEP 723) so that the command
above works with nothing installed beforehand. Reading the history with the `git` command line is
fine.

**Terminal behaviour.** It must look right in a 120×40 terminal and still work in 80×24. It adapts
when the terminal is resized. Ctrl+C exits cleanly and leaves the terminal usable. After the last
commit, the final city stays on screen for three seconds with a short summary.

**Performance.** On the Go history described above (about 12,800 commits, up to `--until
2012-03-28`), the animation must start within 60 seconds on a laptop. Reading the whole history
before the replay starts is fine.

**Plain mode.** With `--plain`, or whenever standard output is not a terminal, the program prints
no colours or escape sequences and does not sleep. Instead it prints every frame it would have
drawn, in this exact format, and nothing else on standard output:

```
FRAME <frame number, from 1> COMMIT <index of the last commit applied, from 1>/<total commits> <author date of that commit, YYYY-MM-DD> <short hash, as %h>
SCALE <files per floor>
BUILDING <name>\t<files>\t<floors>
...                          (one line per building currently standing)
AUTHOR <name>\t<commits>
...                          (the authors on the billboard, most commits first)
<empty line>
```

After the last frame it prints:

```
SUMMARY
AUTHOR <name>\t<commits>
...                          (every author in the replay, most commits first, then by name)
TOTAL files=<files in the repository after the last commit> commits=<total commits>
```

In plain mode, `floors` is `ceil(files / scale)`, the scale never decreases from one frame to the
next and never grows by more than 25% between two consecutive frames, the last frame is the one in
which the last commit has been applied, and the commit counts must match
`git shortlog -sn --since=SINCE --until=UNTIL HEAD` exactly.

## How you work

You have a terminal with `git`, `python3` and `uv`, and a clone of the Go repository at `./go`.
Work in the current directory. No one is watching your terminal and no one will answer questions:
make reasonable decisions, verify your own work (plain mode exists so that you can), and stop when
you are done.

Deliver `skyline.py` and a short `README.md` with how to run it and the main design choices you
made. Your program will be judged on whether it runs, on whether its numbers are right, and on how
well it turns the history of Go into a city that someone would want to watch.
