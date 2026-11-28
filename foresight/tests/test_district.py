"""District partisanship: parsing the Cook PVI tables and the seat-lean table."""

from __future__ import annotations

from foresight.analysis.build import district_effect, pvi_txt, seat_key
from foresight.collect.district import district_key, parse_pvi, pvi_value
from foresight.model.members import Member


def test_pvi_values():
    assert pvi_value("R+27") == 27 and pvi_value("D+5") == -5 and pvi_value("EVEN") == 0
    assert pvi_value("D + 5".replace(" ", " ")) == -5
    assert pvi_value("Republican") is None and pvi_value("R+") is None


def test_district_keys():
    assert district_key("Alabama 1") == "AL-01"
    assert district_key("Alabama's 1st") == "AL-01"
    assert district_key("AL-1") == "AL-01" and district_key("CA12") == "CA-12"
    assert district_key("Alaska at-large") == "AK-00"
    assert district_key("New York 14") == "NY-14"
    assert district_key("West Virginia 2") == "WV-02"          # not "Virginia 2"
    assert district_key("12", state_hint="CA") == "CA-12"
    assert district_key("Mike Rogers") is None


def test_parse_flat_table():
    html = """<table class="wikitable sortable"><tr><th>District</th><th>PVI</th><th>Party</th></tr>
    <tr><td><a href="./x">Alabama 1</a></td><td>R+27<sup>[1]</sup></td><td>Republican</td></tr>
    <tr><td>Alaska at-large</td><td>R+6</td><td>Republican</td></tr>
    <tr><td>New York 14</td><td>D+19</td><td>Democratic</td></tr>
    <tr><td>Pennsylvania 1</td><td>EVEN</td><td>Republican</td></tr></table>"""
    assert parse_pvi(html) == {"AL-01": 27, "AK-00": 6, "NY-14": -19, "PA-01": 0}


def test_parse_rowspan_state_table():
    html = """<table><tr><th>State</th><th>District</th><th>PVI</th></tr>
    <tr><td rowspan="2">California</td><td>1</td><td>R+12</td></tr>
    <tr><td>2</td><td>D+23</td></tr>
    <tr><td>Wyoming</td><td>At-large</td><td>R+23</td></tr></table>"""
    assert parse_pvi(html) == {"CA-01": 12, "CA-02": -23, "WY-00": 23}


def test_seat_key_and_text():
    assert seat_key("CA", 12) == "CA-12" and seat_key("AK", 0) == "AK-00" and seat_key("CA", None) is None
    assert pvi_txt(5) == "R+5" and pvi_txt(-12) == "D+12" and pvi_txt(0) == "EVEN" and pvi_txt(None) == ""


def test_crossover_list_carries_each_members_own_record():
    def mem(b, party, pvi, vote, lame=""):
        m = Member(bioguide=b, name=b, party=party, state="XX", district=1)
        m.pvi, m.analog, m.lame_duck = pvi, {"speed_act": vote}, lame
        return m
    ms = [mem("a", "D", 3, "Y"), mem("b", "D", 9, "N", "lost"), mem("c", "D", -20, "N"), mem("d", "R", -2, "Y"),
          mem("e", "R", 15, "Y"), mem("f", "D", None, "Y")]
    de = district_effect(ms, {"speed_act": {"title": "SPEED Act (H.R. 4776) passage, Dec 18 2025"}})
    assert de["n_with_pvi"] == 5 and de["roll_title"] == "SPEED Act"
    assert [x["bioguide"] for x in de["crossover"]] == ["b", "a", "d"]          # biggest lean first
    assert de["crossover"][0]["vote"] == "N" and de["crossover"][0]["lame_duck"] == "lost"
    assert de["crossover_seats"] == {"D_in_R_seats": 2, "R_in_D_seats": 1, "lame_ducks": 1}
