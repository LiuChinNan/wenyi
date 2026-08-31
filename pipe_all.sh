#!/bin/bash

FN="$1"
if [ ! -f "${FN}" ]; then
	echo "No [$FN] found"
	exit 1
fi

export API_KEY="${API_KEY:-sk-local-litellm}"

uv run trans_novel prepare "${FN}"
uv run trans_novel translate --no-polish --no-review --no-qa "${FN}"

uv run trans_novel prepare-nlp "${FN}"
uv run trans_novel translate --polish "${FN}"
uv run trans_novel review --qa "${FN}"
