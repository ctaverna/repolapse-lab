"""Print the review message for one model: review/TEMPLATE.md + review/<name>.md + the prompt.

    python3 compose_review.py ../review/opus.md > message.md

run_one.py composes the same message inline for the pi runs; this is for the Opus pilot, which
runs in Claude Code.
"""

import sys
from pathlib import Path

here = Path(__file__).resolve().parent
template = (here.parent / "review" / "TEMPLATE.md").read_text()
prompt = (here.parent / "prompt.md").read_text().strip()
findings = Path(sys.argv[1]).read_text().strip()
print(template.replace("{{FINDINGS}}", findings).replace("{{PROMPT}}", prompt), end="")
