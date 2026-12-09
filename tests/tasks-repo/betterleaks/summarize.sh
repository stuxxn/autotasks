#!/bin/bash
# Rebuild summary.txt from ALL reports of the task (idempotent).
# Runs once in the finalize phase: no concurrent writers, so a plain
# overwrite is race-free, and reruns regenerate instead of duplicating.
jq -r '.[] | "\(.Secret) -- \(.Attributes.path)"' "$1"/*.json | sort -u > "$2/summary.txt"
