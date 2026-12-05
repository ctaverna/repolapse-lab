## Automated checks

- **Failed: too slow.** Plain mode on the Go history up to 2012-03-29 (12,795 commits) takes 6
  minutes 14 seconds. *(Brief: the animation must start within 60 seconds.)*
- **Failed: the file count is wrong.** At the end it reports 6,903 files; the repository has 3,340
  files after the last commit, and the buildings of the last frame must add up to that number.
  *(Brief: "Every file in the repository belongs to exactly one building", and `TOTAL files=`
  is the number of files after the last commit.)*
- **Failed: the scale doubles between two frames** (×2.00). *(Brief: the scale "never grows by
  more than 25% between two consecutive frames".)*
- **The dependency is not declared.** The PEP 723 block is written inside a docstring, so it is
  not a valid inline metadata block and `uv` does not see it; there is also a `requirements.txt`.
  *(Brief: "A single file, `skyline.py` … Its only third-party dependency is `rich`, declared in
  an inline script metadata block (PEP 723)".)*
- The program adds a `--limit` option that the brief does not ask for. That is fine, but all
  checks are run without it.

## What we saw in the recording

1. **It runs at about one frame per second.** After 60 seconds the replay is at commit 1,030 of
   12,795 (November 2008). *(Brief: at least 10 frames per second, and a replay that lasts
   `--duration` seconds.)*
2. **The city has five buildings drawn with brackets.** Buildings are columns of `[□□□]` text
   labelled `src`, `test`, `usr`, `doc`, `incl`. *(Brief: roughly 12 to 30 readable buildings, "A
   city seen from the side".)*
3. **There is no sky and no large date.** The background is the empty terminal; the date appears
   only in a header line at normal text size. *(Brief: "The sky tells the time", "The current date
   is always visible, large enough to read in a small GIF.")*
4. **The billboard is a plain list under the city.** *(Brief: "A billboard shows the builders".)*

## What works and should stay

- The ticker with the commit message, and the author highlighted in the list.
- The header with commit counter, date, hash and scale.
