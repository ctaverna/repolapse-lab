## Automated checks

Your work was stopped when it reached the cost limit of the run, so this is a review of the files
as they were left.

- **Run time:** plain mode on the whole Go history finishes in 9 seconds, and the final numbers
  are right: author counts identical to `git shortlog`, 3,340 files, 12,795 commits.
- **Failed: the scale grows by more than 25% between two frames.** It goes from `2.75` to `3.44`
  in one step, ×1.251. *(Brief: the scale "never grows by more than 25% between two consecutive
  frames".)*
- **Failed: the replay does not last `--duration` seconds.** With the default 60 seconds at 12 fps,
  plain mode prints 13,270 frames instead of 720. *(Brief: "`--duration` is the length of the
  replay in seconds, regardless of how many commits there are".)*

## What we saw in the recording

1. **After 60 seconds the replay is at 5% of the history.** The recording ends in September 2008,
   at commit 660 of 12,795: a viewer never sees Go grow up, let alone reach Go 1.0.
2. **The buildings are grey bars.** They are drawn as grey dotted columns with a white cap, with no
   windows, no author colours, no construction sites and no demolitions. *(Brief: "Windows show
   work", "The city changes shape".)*
3. **There is no sky.** In daytime the background is the empty terminal; at night the top of the
   screen fills with rows of the same star pattern repeated edge to edge. *(Brief: "The sky tells
   the time.")*
4. **The date is small.** It appears only inside the header line, at normal text size. *(Brief:
   "The current date is always visible, large enough to read in a small GIF.")*
5. **The billboard is a line of truncated text.** Authors are listed on one or two lines with cut
   names (`Ken Thomps:`, `Robert Gri:`), and there are no colours that tie them to the city.
   *(Brief: "Up to ten authors with the most commits so far, with their counts, each in a stable
   colour".)*
6. **Labels are cut.** Many buildings are labelled `src/` or `test`, so several buildings share the
   same visible name. *(Brief: "Each building is labelled at street level.")*

## What works and should stay

- Reading the history is fast, and the numbers at the end of plain mode are right.
- The scale is always on screen, and the progress bar at the bottom.
- The ticker with hash, author and commit message.
