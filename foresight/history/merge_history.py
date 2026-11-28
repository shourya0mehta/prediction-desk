"""Merge the two halves of the history pull and rebuild the lab summary.

Usage: python merge_history.py <kh dir> <merged dir> <repo dir>
Fetches candles_runner.jsonl.gz from branch foresight-history-runner, writes
<merged>/candles.jsonl = sandbox candles + runner candles (later lines win in
the loader, so duplicates are harmless), links events and markets, then runs
the history lab into <repo>/foresight/history/summary.json."""
import gzip
import os
import subprocess
import sys
import urllib.request

KH, M, REPO = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(M, exist_ok=True)
tmp = os.path.join(M, "_runner")
if os.path.isdir(os.path.join(tmp, ".git")):
    subprocess.run(["git", "-C", tmp, "fetch", "-q", "--depth", "1", "origin", "foresight-history-runner"], check=False)
    subprocess.run(["git", "-C", tmp, "reset", "-q", "--hard", "FETCH_HEAD"], check=False)
else:
    subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", "foresight-history-runner",
                    "https://github.com/shourya0mehta/prediction-desk.git", tmp], check=False)
runner = os.path.join(tmp, "candles_runner.jsonl.gz")
n_run = 0
with open(os.path.join(M, "candles.jsonl"), "w") as out:
    with open(os.path.join(KH, "candles.jsonl")) as fh:
        for line in fh:
            if line.strip():
                out.write(line if line.endswith("\n") else line + "\n")
    if os.path.exists(runner):
        with gzip.open(runner, "rt") as fh:
            for line in fh:
                if line.strip():
                    out.write(line if line.endswith("\n") else line + "\n")
                    n_run += 1
for f in ("events.jsonl", "hist_markets.jsonl"):
    dst = os.path.join(M, f)
    if not os.path.exists(dst):
        os.symlink(os.path.join(KH, f), dst)
print("runner lines", n_run)
r = subprocess.run([sys.executable, "-m", "foresight.analysis.history", M,
                    os.path.join(REPO, "foresight/history/summary.json")], cwd=REPO, capture_output=True, text=True)
print(r.stdout[-800:], r.stderr[-800:])
