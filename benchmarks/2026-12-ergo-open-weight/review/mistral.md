## Automated checks

- **Failed: plain mode does not finish.** On the Go history up to 2012-03-29 (12,795 commits) it
  was still running after more than 10 minutes, without printing a single frame. *(Brief: the
  animation must start within 60 seconds.)*
- On a two-week window (`--since 2009-11-01 --until 2009-11-15`, 366 commits, `--duration 2 --fps
  2`), it does finish, and shows these problems:
  - **One frame per commit:** 367 frames instead of 4. *(Brief: "`--duration` is the length of the
    replay in seconds, regardless of how many commits there are".)*
  - **The first frame says `COMMIT 0/0`.** *(Brief: the frame line carries "the index of the last
    commit applied, from 1" and the total number of commits.)*
  - **The scale grows by +1 every frame:** 1, 2, 3, 4, … — up to ×2 between two frames, and
    unrelated to the height of the buildings. *(Brief: the scale "never grows by more than 25%
    between two consecutive frames", and changes when the tallest building would no longer fit.)*

## What we saw in the recording

The terminal stays black for the whole 70-second recording: nothing is drawn. There is no city to
review yet.

## What works and should stay

- The single-file packaging with the PEP 723 block and `rich`.
- The README's description of the intended scene.
