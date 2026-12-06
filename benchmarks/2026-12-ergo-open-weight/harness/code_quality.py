# /// script
# requires-python = ">=3.12"
# dependencies = ["radon==6.0.1"]
# ///
"""Static code-quality measures of the programs every run left behind. No program is executed.

    uv run code_quality.py [RESULTS_DIR] [OUT.json]

RESULTS_DIR defaults to ../results next to this file. For every results/<run>/*.py:

- ruff (run through uvx at a fixed version, with the fixed rule set below), findings split into
  cosmetic (whitespace, old typing syntax, taste), likely defects (pyflakes, bugbear, pylint
  warnings, blind or bare excepts: undefined names, unused imports and variables, loop variables
  never used...) and the rest (complexity, simplifications);
- radon: source lines, cyclomatic complexity per function, maintainability index;
- a structural read with ast: functions, classes, function length, type hints, docstrings,
  except clauses, test functions.

Prints Markdown tables; with OUT.json also writes every number and every likely defect.
"""

import ast
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from radon.complexity import cc_rank, cc_visit
from radon.metrics import mi_visit
from radon.raw import analyze

RUFF = "ruff@0.17.6"
# pyflakes and pycodestyle, plus the families that flag real problems or needless complexity.
# Left out on purpose: docstrings (D), annotations (ANN), print (T20), quotes and commas (Q, COM),
# naming (N), magic numbers (PLR2004), security (S: every call to git would be flagged).
RULES = "F,E,W,B,BLE,SIM,C4,PL,UP,RUF,PERF,ARG,RET,TRY"
IGNORE = "PLR2004,TRY003"
COSMETIC = ("W", "E501", "UP", "RUF001", "RUF007", "RUF023", "RUF046")
DEFECT = ("F", "B", "BLE", "PLE", "PLW", "TRY", "E722")
NOT_DEFECT = ("B905",)  # zip() without strict=: a nicety, not a defect

# mistral-1 is left out: a failure caused by the harness (see the README)
RUNS = ["ergo-1", "ergo-1-r2", "kimi-1", "kimi-1-r2", "glm5-1", "glm5-1-r2", "mistral-2", "mistral-2-r2",
        "deepseek-1", "deepseek-1-r2", "opus-1", "opus-r2"]


def ruff(path):
    cmd = ["uvx", "-q", RUFF, "check", "--no-cache", "--isolated", "--output-format", "json",
           "--line-length", "120", "--target-version", "py312", "--select", RULES, "--ignore", IGNORE, str(path)]
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=False).stdout or "[]")


def is_defect(code):
    return code.startswith(DEFECT) and not code.startswith(NOT_DEFECT)


def structure(tree):
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    lengths = [f.end_lineno - f.lineno + 1 for f in funcs]

    def typed(f):
        args = [a for a in f.args.args + f.args.kwonlyargs if a.arg not in ("self", "cls")]
        return f.returns is not None or any(a.annotation for a in args)

    def pct(n):
        return round(100 * n / len(funcs)) if funcs else 0

    excepts = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)]
    broad = [e for e in excepts if e.type is None
             or (isinstance(e.type, ast.Name) and e.type.id in ("Exception", "BaseException"))]
    return {
        "functions": len(funcs),
        "classes": sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree)),
        "function_lines_mean": round(sum(lengths) / len(lengths), 1) if lengths else 0,
        "function_lines_max": max(lengths, default=0),
        "typed_pct": pct(sum(map(typed, funcs))),
        "docstring_pct": pct(sum(ast.get_docstring(f) is not None for f in funcs)),
        "excepts": len(excepts),
        "excepts_broad": len(broad),
        "test_functions": sum(f.name.startswith("test") for f in funcs),
    }


def measure(path):
    src = path.read_text()
    sloc = analyze(src).sloc
    ccs = sorted(((b.complexity, b.name) for b in cc_visit(src) if not hasattr(b, "methods")), reverse=True)
    items = ruff(path)
    codes = Counter(i["code"] for i in items)
    cosmetic = sum(n for c, n in codes.items() if c.startswith(COSMETIC))
    defects = [f"{i['code']} line {i['location']['row']}: {i['message']}" for i in items if is_defect(i["code"])]
    return {
        "sloc": sloc,
        "maintainability_index": round(mi_visit(src, multi=True), 1),
        "complexity_mean": round(sum(c for c, _ in ccs) / len(ccs), 1) if ccs else 0,
        "complexity_max": {"function": ccs[0][1], "value": ccs[0][0]} if ccs else None,
        "functions_rank_d_or_worse": sum(cc_rank(c) in "DEF" for c, _ in ccs),
        "ruff_findings": len(items),
        "ruff_cosmetic": cosmetic,
        "ruff_substantive_per_100_lines": round(100 * (len(items) - cosmetic) / sloc, 1),
        "likely_defects": len(defects),
        "likely_defects_per_100_lines": round(100 * len(defects) / sloc, 1),
        "ruff_codes": dict(codes.most_common()),
        "likely_defect_list": defects,
        **structure(ast.parse(src)),
    }


def main():
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "results"
    data = {f"{run}/{py.name}": measure(py) for run in RUNS for py in sorted((results / run).glob("*.py"))}

    print(f"{RUFF}, rules {RULES}, ignored {IGNORE}, line length 120\n")
    print("| program | lines | ruff | cosmetic | substantive /100 | likely defects | /100 "
          "| maint. index | worst function (complexity) | typed % | docstrings % | tests |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|")
    for name, d in data.items():
        worst = d["complexity_max"] or {"function": "-", "value": 0}
        print(f"| {name} | {d['sloc']} | {d['ruff_findings']} | {d['ruff_cosmetic']} | "
              f"{d['ruff_substantive_per_100_lines']} | {d['likely_defects']} | {d['likely_defects_per_100_lines']} | "
              f"{d['maintainability_index']} | {worst['function']} ({worst['value']}) | {d['typed_pct']} | "
              f"{d['docstring_pct']} | {d['test_functions']} |")
    print("\nLikely defects:")
    for name, d in data.items():
        print(f"\n{name}")
        for line in d["likely_defect_list"]:
            print(f"    {line}")
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
