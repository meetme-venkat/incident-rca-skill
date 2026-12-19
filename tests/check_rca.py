"""Mechanical checks on an RCA written by the skill (the judgement checks are in each case's truth.md).

1. Every evidence id cited in the body exists in the appendix, with a real source (not "reserved" or "not used").
2. Every appendix id is cited at least once in the body.
3. The summary is at most 5 lines, as SKILL.md asks.
4. Every section of templates/rca-report.md is present.
Usage: python tests/check_rca.py path/to/RCA.md
"""
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8")
body, _, appendix = text.partition("## Appendix: evidence")
problems = []

cited = set(re.findall(r"\[E(\d+)", body))
defined = {}
for m in re.finditer(r"^\s*-\s*\**\[E(\d+)\]\**\s*(.*)$", appendix, re.M):
    defined[m.group(1)] = m.group(2)
for e in sorted(cited - set(defined), key=int):
    problems.append(f"[E{e}] is cited but not in the appendix")
for e, src in sorted(defined.items(), key=lambda kv: int(kv[0])):
    if not src.strip() or re.match(r"\W*\(?\s*(reserved|not used|unused|n/a|tbd)\b", src, re.I):
        problems.append(f"[E{e}] is a placeholder in the appendix: {src.strip()[:60]}")
    if e not in cited:
        problems.append(f"[E{e}] is in the appendix but never cited")

summary = re.search(r"## Summary\s*\n(.*?)\n## ", text, re.S)
lines = [l for l in (summary.group(1).strip().splitlines() if summary else []) if l.strip()]
if not summary:
    problems.append("no Summary section")
elif len(lines) > 5:
    problems.append(f"summary has {len(lines)} lines (max 5)")

template = (Path(__file__).resolve().parent.parent / "templates" / "rca-report.md").read_text(encoding="utf-8")
for heading in re.findall(r"^## (.+)$", template, re.M):
    if not re.search(r"^## " + re.escape(heading), text, re.M):
        problems.append(f"missing section: {heading}")

print(f"{sys.argv[1]}: {'PASS' if not problems else 'FAIL'}")
for p in problems:
    print("  -", p)
sys.exit(1 if problems else 0)
