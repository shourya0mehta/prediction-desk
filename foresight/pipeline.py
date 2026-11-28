"""Build step: analysis + models + the site bundle. Filled in as modules land."""

from __future__ import annotations


def build_all(args) -> int:
    from . import cli
    steps = []
    try:
        from .analysis import build as abuild
        steps = abuild.run(cli)
    except ImportError as e:  # modules not written yet
        steps = [f"analysis skipped: {e}"]
    cli.write_json("build.json", {"as_of": cli.stamp(), "steps": steps})
    print("build:", steps)
    return 0
