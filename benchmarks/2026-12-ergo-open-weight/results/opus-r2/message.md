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

1. **Building labels do not read as names.** About half of the buildings are labelled `cmd 5-g`,
   `pkg a-e`, `lib a-s`, `src etc`, `test etc`: a viewer cannot tell what they are. With more than
   twenty buildings the labels go on two staggered rows, and it is not clear which label belongs to
   which building. *(Brief: "Each building is labelled at street level.")*
2. **Labels are anachronistic.** In 1972–1974 Brian Kernighan's first file stands in a building
   called `pkg a-e`, a name that only makes sense for the city of 2012.
3. **Secondary text disappears in daylight.** The large date is readable, but the line above it
   (`SKYLINE · go commit 511/12,795`) and the line below it (time, files, buildings) are dark grey
   on a light blue sky and almost vanish. *(Brief: the date and the scale must always be visible.)*
4. **The sky lags behind the clock.** At 18:27 on a Thursday in November the sun is still high in
   an afternoon sky. *(Brief: "The sky follows the time of day at which the current commit was
   authored.")*
5. **Every building looks the same.** Same rectangle, same grid of windows, same flat roof: the
   city reads as a well-dressed bar chart more than as a city. *(Brief: "A city seen from the
   side"; how buildings look is up to you, but it has to read as a city.)*
6. **The 2009 reorganisation is the most confusing moment.** While `src/lib` moves to `src/pkg`,
   nine cranes stand at the same time and overlap each other. It matches the data, but it is the
   hardest part of the video to read, at the most interesting moment of the story.
7. **The zoom is hard to notice.** The scale changes and "1 floor = N files" updates, but unless you
   read that label you do not perceive a camera pulling back. *(Brief: "This must read as a camera
   pulling back.")*
8. **The background flickers.** Watched at normal speed, the sky changes colour abruptly and
   continuously, because commits made at different hours follow each other within a second.
   Measured on a patch of sky, the brightness changes by 9 levels per frame on average (out of
   255), and by more than 60 levels in the worst 5% of frames. It is tiring to watch. The sky should follow the time of day, but a viewer should perceive the
   changes as gradual.
9. **The date flashes.** The giant digits switch abruptly between white and dark blue depending on
   the sky. At that size, the flashing is unpleasant to look at.

## What works and should stay

- The opening: Kernighan's commits, one crane on an empty street under the stars.
- The giant date, the billboard with the current author highlighted, the ticker.
- The summary box over the final city.
- The handling of the February 2012 time-zone files, and the README that explains it.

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
