#!/bin/bash

FN="$1"
if [ ! -f "${FN}" ]; then
	echo "No [$FN] fount"
	exit 1
fi

export API_KEY=xxx

uv run trans_novel prepare "${FN}"
#uv run trans_novel prepare-nlp "${FN}"
#uv run trans_novel translate --polish "${FN}"
#uv run trans_novel review "${FN}"
