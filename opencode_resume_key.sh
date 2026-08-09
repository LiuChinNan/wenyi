#!/bin/bash
brew update
brew upgrade opencode
AUTH_TYPE=key
cp ~/.local/share/opencode/auth.google.${AUTH_TYPE}.json ~/.local/share/opencode/auth.json

export HEADROOM_CODE_AWARE_ENABLED=1
export ANTHROPIC_API_KEY="sk-yN7nADDWUIChOeWU1Fi1YJmkKLcqZULp9F9DpUf8Frmwh4pncDwltG9llDbsrOif"
export OPENAI_API_KEY="sk-yN7nADDWUIChOeWU1Fi1YJmkKLcqZULp9F9DpUf8Frmwh4pncDwltG9llDbsrOif"
export HEADROOM_MODEL_LIMITS="$HOME/.headroom/config/models.json" 
export HEADROOM_EMBEDDER_RUNTIME=pytorch_mps
#export HEADROOM_EMBEDDING_SERVER=true
#export HEADROOM_EMBEDDING_SERVER_SOCKET=/tmp/headroom-embed-8784.sock

ps -efww | grep headroom | awk '{ print $2};'  | xargs kill -15

export OPENAI_TARGET_API_URL=https://opencode.ai/zen/v1
export ANTHROPIC_TARGET_API_URL=https://opencode.ai/zen/v1
headroom proxy --port 8784 --memory --learn --code-graph  > /tmp/headroom-debug-zen-free.log 2>&1 & 

export OPENAI_TARGET_API_URL=https://opencode.ai/zen/go/v1
export ANTHROPIC_TARGET_API_URL=https://opencode.ai/zen/go/v1
headroom proxy --port 8785 --memory --learn --code-graph > /tmp/headroom-debug-zen-go.log 2>&1 &
#/Users/cnliu/.opencode/bin/opencode -s ses_260a48f4effeJXasjkA6VIDqYx
/Users/cnliu/.opencode/bin/opencode --auto

DATEFMT=`date +"%Y%m%d_%H%M"`
JSON_BAK=~/.local/share/opencode/auth.google.${AUTH_TYPE}.${DATEFMT}.json
if [ ! -f "${JSON_BAK}" ]; then
	mv ~/.local/share/opencode/auth.google.${AUTH_TYPE}.json "${JSON_BAK}"
fi
cp -f ~/.local/share/opencode/auth.json ~/.local/share/opencode/auth.google.${AUTH_TYPE}.json
