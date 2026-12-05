## Automated checks

All checks pass: 720 frames, author counts identical to `git shortlog`, 3,340 files at the end,
the scale never decreases and never grows by more than 25% per frame, floors are consistent.

## What we saw in the recording

1. **The date cannot be read.** The large block digits are drawn with the wrong shapes: 2008 reads
   as `1008`, 2012 as `10(1`, and several month and day digits look like brackets. In the GIF a
   viewer cannot tell which year they are watching. *(Brief: "The current date is always visible,
   large enough to read in a small GIF.")*
2. **The city is lopsided.** By the end, two buildings (`suburbs` with 788 files, `test` with 805)
   tower over nineteen buildings of one or two floors. `suburbs`, which should collect the small
   directories, is the largest building in the city. *(Brief: "split large directories into their
   subdirectories, and group small ones into a shared 'suburbs' building".)*
3. **Whole buildings light up in one colour.** When an author is active, entire buildings fill with
   that author's colour, floor after floor. You see colour blocks rather than windows lighting up
   where people are working. *(Brief: "some of its windows light up and then fade over a second or
   two.")*
4. **The sky is made of flat stripes, and stars are dark boxes.** The sky is a stack of horizontal
   bands of solid colour rather than a sky. Stars, sun and moon are drawn on small dark squares
   that stand out against the dusk and day colours.
5. **The sky flickers.** Watched at normal speed, the sky jumps between bands of colour as commits
   from different hours follow each other. Measured on a patch of sky, the brightness changes by 7
   levels per frame on average (out of 255), and by more than 59 levels in the worst 5% of frames.
   The sky should follow the time of day, but a viewer should perceive the changes as gradual.
6. **The billboard covers the city.** The tallest buildings rise behind the billboard, which hides
   their tops.
7. **Labels are cryptic and cut.** Under each name there is a pair like `112/2` or `208…` that is
   never explained, and several names are truncated (`cryp…`, `subu…`). *(Brief: "Each building is
   labelled at street level.")*
8. **The final city goes dark and hollow.** In the final seconds the buildings are empty outlines
   with no windows, so the city you end on is the least lively image of the replay.

## What works and should stay

- The progress bar, the legend (new / work / gone) and the scale line at the bottom.
- The time of day spelled out next to the time (DAWN, DAY, DUSK, NIGHT).
- The billboard with the current author highlighted, and the ticker with the full commit message.
- The closing line with commits, files and authors.
