#!/usr/bin/env bash
# Runs the skill fresh on one example, in a clean folder that holds only the skill and that example's input.
# The hidden answers in tests/*/truth.md are never copied there.
# Usage: tests/run-case.sh <example-name> [run-label]
set -euo pipefail
name="$1"; label="${2:-run}"
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
mkdir -p "$work/.claude/skills/incident-rca" "$work/output"
cp "$repo/SKILL.md" "$work/.claude/skills/incident-rca/"
cp -r "$repo/templates" "$work/.claude/skills/incident-rca/"
cp -r "$repo/examples/$name/input" "$work/input"
cd "$work"
claude -p "/incident-rca Write the RCA for the incident whose material is in ./input/. Save the report as ./output/RCA.md." \
  --allowedTools "Read" "Write" "Glob" "Grep" "Skill" \
  --output-format text > "$work/output/run.log" 2>&1 || true
mkdir -p "$repo/examples/$name/output"
cp "$work/output/RCA.md" "$repo/examples/$name/output/RCA.md"
mkdir -p "$repo/tests/$name/runs"
cp "$work/output/RCA.md" "$repo/tests/$name/runs/$label-RCA.md"
echo "saved examples/$name/output/RCA.md ($label)"
