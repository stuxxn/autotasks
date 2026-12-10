#!/bin/bash
# Rebuild summary.txt from ALL reports of the task (idempotent).
# Runs once in the finalize phase: no concurrent writers, so a plain
# overwrite is race-free, and reruns regenerate instead of duplicating.
#
# TSV columns: Secret, Attributes.path, Attributes."git.date"; one row per
# distinct Secret — its newest occurrence — ordered latest-first. -s slurps
# every report into one stream and flatten merges the per-file arrays.
# group_by(.Secret) collects each secret's occurrences (ISO 8601 UTC strings
# compare chronologically, so max_by picks the newest without date parsing),
# and the final sort_by/reverse orders the kept rows newest-first.
jq -sr '
  flatten
  | group_by(.Secret)
  | map(max_by(.Attributes."git.date"))
  | sort_by(.Attributes."git.date")
  | reverse
  | .[]
  | "\(.Secret)   |   \(.Attributes.path)   |   \(.Attributes."git.date")"
' "$1"/*.json > "$2/summary.txt"
