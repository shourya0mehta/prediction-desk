"""The app page and the brain map must at least parse: a stray parenthesis
blanks the whole page. Needs Node; skipped where it is missing."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("page", ["site/index.html", "brain/site/index.html"])
def test_page_scripts_parse(page, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    html = (ROOT / page).read_text()
    scripts = [s for s in re.findall(r"<script(?:\s[^>]*)?>([\s\S]*?)</script>", html) if s.strip()]
    assert scripts, "no inline script found"
    for i, code in enumerate(scripts):
        f = tmp_path / f"s{i}.js"
        f.write_text(code)
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-800:]
