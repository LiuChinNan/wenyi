#!/bin/bash

FN="$1"
if [ ! -f "${FN}" ]; then
	echo "No [$FN] found"
	exit 1
fi

export API_KEY="${API_KEY:-sk-local-litellm}"

#uv run trans_novel prepare-nlp "${FN}"
#uv run trans_novel understand  --dialog "${FN}"
#uv run trans_novel translate --polish "${FN}"
#uv run trans_novel translate --polish --polish-force "${FN}"
uv run trans_novel editor-notes --clear --yes "${FN}"
uv run trans_novel review "${FN}"
