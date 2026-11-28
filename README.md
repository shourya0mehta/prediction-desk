# foresight-history

Checkpoint of the history lab's Kalshi pull (one force-pushed commit).

- events.jsonl.gz, hist_markets.jsonl.gz: every settled market in the pull (series, events, results).
- candles_sandbox.jsonl.gz: daily candles pulled by the cloud session, most-traded first.
- done_sandbox.txt.gz: tickers the cloud session has finished (the runner skips these).
- todo.jsonl.gz: markets that still needed candles when the split began.

The runner's share is on branch foresight-history-runner (candles_runner.jsonl.gz).
Rebuild the lab: unzip into one folder, concatenate both candle files into candles.jsonl,
then python -m foresight.analysis.history <folder> foresight/history/summary.json
