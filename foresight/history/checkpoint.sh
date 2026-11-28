#!/usr/bin/env bash
# Runner checkpoint for the history pull: push candles_runner.jsonl.gz to the
# foresight-history-runner branch (one commit, force-pushed), then refresh
# skip.txt with what the cloud session has pulled since. Run from the repo root.
set -u
URL="https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
mkdir -p _push
gzip -c _out/candles_runner.jsonl > _push/candles_runner.jsonl.gz
date -u +%Y-%m-%dT%H:%M:%SZ > _push/LAST_CHECKPOINT
(
  cd _push || exit 1
  [ -d .git ] || git init -q -b foresight-history-runner
  git add -A
  git -c user.name="foresight-bot" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
      commit -q --amend -m "runner candles $(cat LAST_CHECKPOINT)" 2>/dev/null || \
  git -c user.name="foresight-bot" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
      commit -q -m "runner candles $(cat LAST_CHECKPOINT)"
  git push -q -f "$URL" HEAD:foresight-history-runner && \
    echo "checkpoint pushed: $(gunzip -c candles_runner.jsonl.gz | wc -l) markets"
)
if git -C _hist fetch -q --depth 1 origin foresight-history 2>/dev/null; then
  git -C _hist reset -q --hard FETCH_HEAD
  [ -f _hist/done_sandbox.txt.gz ] && gunzip -c _hist/done_sandbox.txt.gz > skip.txt
fi
exit 0
