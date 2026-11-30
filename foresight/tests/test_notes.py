from __future__ import annotations

import datetime as dt

from foresight.analysis.build import notes_for_bundle


def test_newest_first_file_keeps_newest_twenty_oldest_first():
    notes = [{"when": f"2026-11-30T{h:02d}:00:00Z", "title": str(h)} for h in range(23, -1, -1)]
    out = notes_for_bundle(notes)
    assert len(out) == 20
    assert out[0]["title"] == "4" and out[-1]["title"] == "23"
    assert [n["when"] for n in out] == sorted(n["when"] for n in out)


def test_yaml_datetimes_sort_with_strings():
    late = {"when": dt.datetime(2026, 11, 30, 23, 10, tzinfo=dt.timezone.utc), "title": "late"}
    early = {"when": "2026-11-30T23:00:00Z", "title": "early"}
    assert [n["title"] for n in notes_for_bundle([late, early])] == ["early", "late"]


def test_empty_and_junk_entries():
    assert notes_for_bundle(None) == []
    assert notes_for_bundle(["stray", {"when": "2026-11-29T01:00:00Z"}]) == [{"when": "2026-11-29T01:00:00Z"}]
