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
