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
