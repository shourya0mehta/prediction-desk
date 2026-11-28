"""Cross-venue matching, headline tags and the track record."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from foresight.analysis import consensus as C
from foresight.analysis import tags as T
from foresight.analysis.build import track_record


def kal(ticker, title, sub="", mid=0.5, close="2027-01-01T00:00:00Z"):
    return {"ticker": ticker, "event_title": title, "title": title, "subtitle": sub, "status": "active",
            "bid": mid - 0.01, "ask": mid + 0.01, "mid": mid, "volume": 50000, "volume_24h": 500,
            "expected_expiration": close, "url": "https://kalshi.com/markets/x", "category": "Politics"}


def pi_market(mid, name, contracts):
    return {"id": mid, "name": name, "url": "https://www.predictit.org/markets/detail/1",
            "contracts": [{"id": i, "name": n, "status": "Open", "bestBuyYesCost": p + 0.01,
                           "bestSellYesCost": p - 0.01, "dateEnd": "NA"} for i, n, p in contracts]}


def test_multi_outcome_matches_binary_question_with_same_person():
    board = [kal("K-HEG", "Who will leave their role in the Trump administration in 2026?", "Pete Hegseth", 0.09)]
    pi = [pi_market(1, "Will Pete Hegseth leave office in 2026?", [(11, "Will Pete Hegseth leave office in 2026?", 0.10)])]
    out = C.build(board, [], pi)
    assert out["n_rows"] == 1 and out["rows"][0]["predictit"]["key"] == "11"


def test_same_person_in_a_different_question_is_not_a_twin():
    board = [kal("K-PARDON", "Who will Trump pardon?", "Donald Trump", 0.6)]
    pi = [pi_market(2, "Who will win the 2028 US presidential election?", [(21, "Donald Trump", 0.03), (22, "JD Vance", 0.3)])]
    assert C.build(board, [], pi)["n_rows"] == 0


def test_different_person_same_question_is_not_a_twin():
    board = [kal("K-PS", "Who will be Trump's next Press Secretary?", "Anna Kelly", 0.2)]
    pi = [pi_market(3, "Who will be the next White House press secretary?", [(31, "Scott Jennings", 0.06)])]
    assert C.build(board, [], pi)["n_rows"] == 0


def test_years_and_numbers_must_agree():
    a = {"toks": C.tokens("Fed cuts rates by 25 bps in December"), "years": set(), "text": "x"}
    b = {"toks": C.tokens("Fed cuts rates by 50 bps in December"), "years": set(), "text": "x"}
    assert C.compatible(a, b)[0] is False
    a = {"toks": C.tokens("Pete Hegseth impeached"), "years": C.years("before Jan 1, 2027"), "text": "x"}
    b = {"toks": C.tokens("Pete Hegseth impeached"), "years": C.years("in 2027"), "text": "x"}
    assert C.years("before Jan 1, 2027") == {2026}
    assert C.compatible(a, b)[0] is False


def test_stage_words_must_agree():
    a = {"toks": C.tokens("Will the bill become law"), "years": set(), "text": "x"}
    b = {"toks": C.tokens("Will the bill pass the House"), "years": set(), "text": "x"}
    assert C.compatible(a, b)[0] is False


def test_consensus_weights_tighter_and_deeper_venue_more():
    board = [kal("K-GS", "Government shutdown on Dec 12, 2026?", "", 0.26, "2026-12-13T00:00:00Z")]
    poly = [{"condition_id": "0xabc", "question": "Government shutdown by December 12?", "event_title": "Government shutdown by...?",
             "best_bid": 0.265, "best_ask": 0.275, "yes_price": 0.27, "volume": 130000, "end_date": "2026-12-13T04:59:00Z",
             "closed": False, "url": "https://polymarket.com/event/x"}]
    r = C.build(board, poly, [])["rows"][0]
    assert r["polymarket"]["key"] == "0xabc"
    assert 0.26 <= r["consensus"] <= 0.27 and abs(r["gap"] - 0.01) < 1e-9


def test_headline_tags_and_member_names():
    members = [{"bioguide": "J000299", "name": "Mike Johnson"}, {"bioguide": "J000301", "name": "Dusty Johnson"},
               {"bioguide": "H001068", "name": "Jared Huffman"}, {"bioguide": "W000187", "name": "Maxine Waters"}]
    pats = T.member_patterns(members)
    r = T.tag("Johnson short of votes as holdouts dig in, sources say", pats)
    assert {"whip", "leak"} <= set(r["tags"]) and r["members"] == ["J000299"]
    assert T.tag("Dusty Johnson backs the bill", pats)["members"] == ["J000301"]
    assert T.tag("Statement on Rep. Huffman's fixes", pats)["members"] == ["H001068"]
    assert T.tag("Permitting bill puts Boundary Waters at risk", pats)["members"] == []
    assert "schedule" in T.tag("House to vote next week after Rules Committee meets")["tags"]


def test_track_record_snapshots_once_a_day_and_scores_settled(tmp_path: Path):
    site = tmp_path / "site" / "cases"
    site.mkdir(parents=True)
    case = {"markets": [{"ticker": "A", "mid": 0.7, "result": "", "close_time": "2026-12-05"},
                        {"ticker": "B", "mid": 0.2, "result": "no", "close_time": "2026-11-20"}],
            "fair": [{"ticker": "A", "fair": 0.6, "model": 0.5, "grade": "B"}]}
    (site / "x.json").write_text(json.dumps(case))
    # B settled NO; give it a history of earlier snapshots
    (tmp_path / "ledger").mkdir()
    (tmp_path / "ledger" / "calls.jsonl").write_text(
        json.dumps({"date": "2026-11-10", "ticker": "B", "market": 0.3, "fair": 0.2, "model": 0.1}) + "\n")
    cli = SimpleNamespace(DATA=tmp_path, read_json=lambda rel, d=None: json.loads((tmp_path / rel).read_text())
                          if (tmp_path / rel).exists() else d)
    t1 = track_record(cli, [{"id": "x"}])
    t2 = track_record(cli, [{"id": "x"}])
    assert t1["n_snapshots"] == 2 and t2["n_snapshots"] == 2          # A added once, not twice
    sc = {x["ticker"]: x for x in t2["resolved"]}
    assert sc["B"]["market_brier"] == 0.09 and sc["B"]["fair_brier"] == 0.04 and sc["B"]["model_brier"] == 0.01


def test_race_is_not_a_deadline():
    board = [kal("K-RFK", "Who will leave their role in the Trump administration in 2026?", "Robert F. Kennedy Jr.", 0.05)]
    pi = [pi_market(4, "Who will be the next Cabinet member to leave office?", [(41, "Robert F. Kennedy Jr.", 0.08), (42, "Pete Hegseth", 0.17)])]
    assert C.build(board, [], pi)["n_rows"] == 0
