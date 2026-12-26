#!/bin/bash

FN="$1"
if [ ! -f "${FN}" ]; then
	echo "No [$FN] found"
	exit 1
fi

export STRATA_API_KEY_WIN=PUBLIC
export API_KEY="${API_KEY:-sk-local-litellm}"

uv run trans_novel prepare "${FN}"
uv run trans_novel understand "${FN}"
#uv run trans_novel understand  --dialog "${FN}"
uv run trans_novel translate --no-polish --no-review --no-qa "${FN}"
