# skyline.py

Replay a Git repository as an animated terminal city.

```sh
uv run skyline.py ./go --until 2012-03-28
```

The default replay is 60 seconds at 12 fps. Other options:

```sh
uv run skyline.py REPO [--since YYYY-MM-DD] [--until YYYY-MM-DD] \
  [--duration SECONDS] [--fps N] [--plain]
```

Use an 80×24 or larger terminal; 120×40 gives buildings two rows per floor and a
ten-author billboard. Resize is handled between frames, and Ctrl+C restores the
cursor. The completed city and a short summary remain for three seconds.

`--plain` (also selected automatically when stdout is redirected) emits the
specified text frames immediately, without colours, escapes, or delays. For
example:

```sh
uv run skyline.py ./go --until 2012-03-28 --plain > replay.txt
```

## Design

- **Accurate history:** one tree-only `git log` reads the exact selected commits,
  author names/dates, subjects, and first-parent diffs. Rename detection is off,
  both for speed and to show moves as demolition plus construction. A replay
  starting with `--since` first loads the parent snapshot. The final replayed
  file set is checked against `git ls-tree`; Git is never used to write to the
  repository.
- **Districts:** historically busy and surviving directory subtrees are split
  into at most 24 fixed, non-overlapping districts. Root files and smaller
  directories share `suburbs`. Counts change as paths are added and deleted, and
  emptied districts leave a short demolition ghost in the animated view.
- **Pacing:** long histories ease into the commit stream so Go's isolated
  1972–1988 commits are visible before the busy years. Short histories use an
  even schedule. Multiple commits in one frame contribute independent author
  activity pulses.
- **Camera:** every frame's file counts are known before playback. A backwards
  pass plans a scale that keeps the tallest district within ten logical floors,
  never decreases, and never rises more than 25% between frames. Anticipating
  large imports avoids sudden one-frame zooms. Building widths and gaps adapt
  horizontally on every frame.
- **Scene:** windows use stable author colours (`◆` additions, `■` edits, `×`
  deletions) and fade over 1.8 seconds. New districts rise behind scaffolding;
  the sky, stars, sun/moon, and clock follow the author's local timestamp.
  Block digits keep the date readable, while a billboard, ticker, progress bar,
  and persistent scale explain the replay.

The only third-party dependency is `rich`, declared in the PEP 723 metadata in
`skyline.py`.
