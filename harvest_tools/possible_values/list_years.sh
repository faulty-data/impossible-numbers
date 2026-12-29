#!/bin/bash
# list_years.sh NAME FILTER [PAGES] [FIRST_YEAR] [LAST_YEAR]
# For each year, newest first, list the most-cited CC papers with a PMC copy that match an OpenAlex filter
# (200 papers a page). The list is written to $WORK/lists/NAME.jsonl.
# Example: list_years.sh mine "primary_topic.field.id:NN" 5 2015 2025
HERE="$(cd "$(dirname "$0")" && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/lists" "$WORK/out"
name="$1"; filter="$2"; pages="${3:-5}"; first="${4:-2005}"; last="${5:-$(date +%Y)}"
[ -z "$name" ] || [ -z "$filter" ] && { echo "usage: list_years.sh NAME FILTER [PAGES] [FIRST_YEAR] [LAST_YEAR]"; exit 2; }
cd "$WORK"
for y in $(seq "$last" -1 "$first"); do
  python3 "$HERE/list.py" "lists/$name.jsonl" "$filter,publication_year:$y" "$pages" >> out/list_years.log 2>&1
done
echo done > out/list_years.done
