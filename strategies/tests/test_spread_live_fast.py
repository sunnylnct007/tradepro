"""LIVE_QUOTES_FAST_READ_V1 Part B: the fast live read. No network."""
from __future__ import annotations

from datetime import timedelta

import pytest

from tradepro_strategies import spread_candidates_live as L
from tradepro_strategies import spread_check as SC
from tradepro_strategies import spread_live_fast as F

from test_spread_candidates_live import NOW, OPEN, SESSION, _bars, _scan

EXP = "2027-01-08"                                       # 32 days after the session
STRIKES = (80, 84, 86, 88, 90, 92, 94, 96, 104, 106, 108, 110, 112)


def _contracts(sym="AAA", under=11, strikes=STRIKES, rights="PC", expiry=EXP):
    return [{"expiry": expiry + "T00:00:00", "strike": float(k), "right": r, "conid": under * 100000 + (0 if r == "P" else 50000) + k,
             "underlying_conid": under, "resolved_at_utc": "2026-12-06T23:00:00Z"} for r in rights for k in strikes]


def _stored(sym="AAA", iv=0.45):
    return [{"symbol": sym, "capture_date": "2026-12-04", "expiry": EXP, "strike": float(k), "right": r, "iv": iv,
             "bid": 1.0, "ask": 1.1, "open_interest": 500} for r in "PC" for k in STRIKES]


class Api:
    """The API as the fast read sees it: stored contracts, share prices, option quotes."""

    def __init__(self, contracts, spots=None, spot_source="last", quote=None, too_many=0):
        self.contracts, self.spots, self.spot_source = contracts, spots or {}, spot_source
        self.quote = quote or (lambda conid, n: {"conId": conid, "bid": 1.50, "ask": 1.60, "delta": -0.2, "impliedVolPct": 45.0, "openInterest": 500})
        self.too_many, self.gets, self.posts, self.asked = too_many, [], [], {}

    def get(self, path, **params):
        self.gets.append(path)
        if path.startswith("/api/options/contracts/"):
            return {"contracts": self.contracts.get(path.rsplit("/", 1)[1], [])}
        if path == "/api/ibkr/request-counts":
            return {"sent": 10 * len(self.posts), "waited": 0, "tooMany": 0}
        return {}

    def post(self, path, body):
        self.posts.append(body)
        assert path == "/api/ibkr/live-quotes" and len(body["stocks"]) <= 50 and len(body["options"]) <= 50
        if self.too_many:
            self.too_many -= 1
            return {"stocks": [], "options": [], "tooManyRequests": True}
        out = []
        for c in body["options"]:
            self.asked[c] = self.asked.get(c, 0) + 1
            q = self.quote(c, self.asked[c])
            if q:
                out.append(q)
        return {"stocks": [{"conId": c, "spot": self.spots.get(c, 100.0), "spotSource": self.spot_source} for c in body["stocks"]],
                "options": out, "tooManyRequests": False}


def _fast(api, names=("AAA",), **kw):
    kw.setdefault("owner", list(names))
    kw.setdefault("nightly", {"as_of_utc": "2026-12-05T02:39:00+00:00", "candidates": []})
    kw.setdefault("stored_of", lambda s: _stored(s))
    kw.setdefault("session_of", lambda now: OPEN)
    kw.setdefault("clock", lambda: NOW)
    kw.setdefault("sleep", lambda s: None)
    kw.setdefault("first", [])
    kw.setdefault("asked", [])
    kw.setdefault("trade_list", lambda live: {"headline": "stub", "live": live})
    kw.setdefault("rule_fx", (dict(SC.RULE_DEFAULTS), 0.75))
    kw.setdefault("keep_pairs", {})
    return L.run("http://x", "", NOW, scan=_scan, bars_loader=lambda s: _bars(), **kw)


def _api(names=("AAA",), **kw):
    contracts = {"SPY": _contracts("SPY", under=1)}
    for i, n in enumerate(names):
        contracts[n] = _contracts(n, under=11 + i)
    return Api(contracts, **kw)


# ── pure pieces ───────────────────────────────────────────────────────────


def test_the_estimate_prices_a_put_below_and_a_call_above_and_is_worth_more_with_more_volatility():
    assert F.bs_price(100, 90, 0.1, 0.4, "P") > F.bs_price(100, 90, 0.1, 0.2, "P") > 0
    assert F.bs_price(100, 110, 0.1, 0.4, "C") > 0
    assert abs((F.bs_price(100, 95, 0.2, 0.3, "C") - F.bs_price(100, 95, 0.2, 0.3, "P")) - 5) < 1e-6    # put-call parity, no rate
    assert F.bs_price(100, 90, 0, 0.4, "P") == 0 and F.bs_price(100, 110, 0, 0.4, "P") == 10


def test_expiries_are_the_stored_ones_nearest_35_and_21_days_inside_the_band():
    cs = [c for e in ("2026-12-11", "2026-12-24", "2027-01-08", "2027-03-19") for c in _contracts(expiry=e, rights="P")]
    assert F.pick_expiries(cs, SESSION, "P", 14, 60) == ["2027-01-08", "2026-12-24"]     # 4 and 102 days out are outside
    assert F.pick_expiries(cs, SESSION, "C", 14, 60) == []


def test_the_estimate_uses_last_nights_volatility_and_only_strikes_in_the_capture_window():
    stored = _stored() + [{**r, "capture_date": "2026-12-01", "iv": 9.0} for r in _stored()[:3]]   # an older capture is ignored
    chains = F.estimated_chains(_contracts(strikes=(60, 80, 90, 100, 104, 110)), stored, 100.0, SESSION, "P", [EXP])
    assert sorted(chains[EXP]) == [80.0, 90.0, 100.0, 104.0]                  # 60 is over 27% below; 110 is over 5% above
    assert chains[EXP][90.0]["bid"] == chains[EXP][90.0]["ask"] == round(F.bs_price(100, 90, 32 / 365, 0.45, "P"), 4)
    assert F.estimated_chains(_contracts(), [], 100.0, SESSION, "P", [EXP]) == {}        # no stored volatility: nothing to choose with


def test_at_most_two_pairs_a_side_are_chosen_and_the_trade_lists_pair_is_kept():
    kw = dict(contracts=_contracts(), stored=_stored(), bars=L.with_live_bar(_bars(), 100.0, SESSION), spot=100.0,
              session=SESSION, rule=dict(SC.RULE_DEFAULTS), fx=0.75)
    pairs, why = F.choose_pairs("AAA", "P", **kw)
    assert why is None and 1 <= len(pairs) <= F.PAIRS_PER_SIDE and all(e == EXP and ks > kl for e, ks, kl in pairs)
    kept, _ = F.choose_pairs("AAA", "P", keep=(EXP, 84.0, 80.0), **kw)
    assert (EXP, 84.0, 80.0) in kept and len(kept) <= F.PAIRS_PER_SIDE + 1
    not_stored, _ = F.choose_pairs("AAA", "P", keep=(EXP, 85.0, 80.0), **kw)          # 85 has no stored ID: never asked for
    assert (EXP, 85.0, 80.0) not in not_stored
    assert len(F.legs_of(kept, _contracts(), "P")) == len({k for _, a, b in kept for k in (a, b)})


def test_a_side_with_no_stored_id_says_contract_id_missing():
    pairs, why = F.choose_pairs("AAA", "C", contracts=_contracts(rights="P"), stored=_stored(), bars=_bars(), spot=100.0,
                                session=SESSION, rule=dict(SC.RULE_DEFAULTS), fx=0.75)
    assert pairs == [] and why == F.ID_MISSING


def test_a_request_never_carries_more_than_fifty_contracts_and_a_names_legs_stay_together():
    legs = {f"N{i}": [{"conid": i * 100 + k} for k in range(12)] for i in range(9)}
    groups = F.batches(list(legs), legs)
    assert [len(g) for g in groups] == [4, 4, 1] and all(sum(len(legs[s]) for s in g) <= 50 for g in groups)
    assert F.batches(["A", "B"], {"A": []}) == []


# ── the run ───────────────────────────────────────────────────────────────


def test_the_fast_run_prices_by_stored_id_and_never_reads_a_chain():
    api = _api()
    art = _run_fast(api)
    assert art["status"] == "live" and not any("/api/ibkr/chain" in p for p in api.gets)
    assert art["read"]["contract_lookups"] == 0 and art["read"]["names_priced"] == 1
    stocks = [c for b in api.posts for c in b["stocks"]]
    options = [c for b in api.posts for c in b["options"]]
    assert set(stocks) == {1, 11} and options and set(options) <= {c["conid"] for c in api.contracts["AAA"]}
    assert len(set(options)) <= 2 * (F.PAIRS_PER_SIDE + 1) * 2             # a handful of legs, not a chain
    live = art["trade_list"]["live"]
    assert set(live["rows"]) == {"AAA"} and live["spots"]["AAA"] == 100.0
    assert all(r["source"] == "g3_live" and r["capture_date"] == SESSION for r in live["rows"]["AAA"])


def _run_fast(api, names=("AAA",), **kw):
    import requests

    class _Resp:
        def __init__(self, j):
            self.status_code, self._j = 200, j

        def json(self):
            return self._j

    def fake_get(url, headers=None, params=None, timeout=None):
        return _Resp(api.get(url.replace("http://x", ""), **(params or {})))

    mp = pytest.MonkeyPatch()
    mp.setattr(requests, "get", fake_get)
    try:
        return _fast(api, names, post=api.post, **kw)
    finally:
        mp.undo()


def test_a_prior_close_is_not_a_live_price_and_the_run_says_no_live_prices():
    naps = []
    art = _run_fast(_api(spot_source="prior_close"), sleep=naps.append, reset_session=lambda: "done")
    assert art["status"] == "no live prices" and naps == [L.DARK_WAIT_S] * (L.DARK_TRIES - 1)


def test_a_name_with_no_stored_contract_is_contract_id_missing_and_goes_on_tonights_list():
    api = _api(names=("AAA",))
    art = _run_fast(api, names=("AAA", "NOID"))
    assert art["contract_ids_to_resolve"] == ["NOID"]
    row = next(r for r in art["not_shown"] if r["symbol"] == "NOID")
    assert row["kind"] == "contract_id_missing" and "contract ID missing" in row["not_shown"]
    assert set(art["trade_list"]["live"]["rows"]) == {"AAA"}


def test_a_cold_first_answer_is_asked_for_once_more():
    cold = lambda conid, n: ({"conId": conid, "bid": None, "ask": None} if n == 1 else
                             {"conId": conid, "bid": 1.5, "ask": 1.6, "delta": -0.2, "impliedVolPct": 45.0, "openInterest": 500})
    api = _api(quote=cold)
    art = _run_fast(api)
    assert art["read"]["cold_repeats"] == 1 and max(api.asked.values()) == 2
    assert all(r["bid"] == 1.5 for r in art["trade_list"]["live"]["rows"]["AAA"])


def test_after_too_many_requests_the_run_waits_once_and_carries_on_without_starting_again():
    naps = []
    api = _api(names=("AAA", "BBB"), too_many=0)
    real_post, state = api.post, {"n": 0}

    def post(path, body):
        state["n"] += 1
        if state["n"] == 3:                                # the first option request is refused once
            api.posts.append(body)
            return {"tooManyRequests": True}
        return real_post(path, body)

    art = _fast_with(api, post, ("AAA", "BBB"), naps)
    assert naps.count(L.RATE_WAIT_S) == 1 and art["read"]["too_many_requests"] == 1
    assert set(art["trade_list"]["live"]["rows"]) == {"AAA", "BBB"}
    assert sum(1 for b in api.posts if b["stocks"]) == 2    # the share prices were not read again


def _fast_with(api, post, names, naps):
    import requests

    class _Resp:
        def __init__(self, j):
            self.status_code, self._j = 200, j

        def json(self):
            return self._j

    mp = pytest.MonkeyPatch()
    mp.setattr(requests, "get", lambda url, headers=None, params=None, timeout=None: _Resp(api.get(url.replace("http://x", ""), **(params or {}))))
    try:
        return _fast(api, names, post=post, sleep=naps.append)
    finally:
        mp.undo()


def test_a_second_too_many_requests_stops_the_reading_and_the_names_left_say_why():
    api = _api(names=("AAA", "BBB"))
    real_post, state = api.post, {"n": 0}

    def post(path, body):
        state["n"] += 1
        if state["n"] >= 3:
            return {"tooManyRequests": True}
        return real_post(path, body)

    art = _fast_with(api, post, ("AAA", "BBB"), [])
    assert art["status"] == "live" and art["candidates"] == []
    assert {r["kind"] for r in art["not_shown"]} == {"rate_limited"} and art["read"]["too_many_requests"] == 2


def test_each_group_but_the_last_is_published_as_it_finishes(monkeypatch):
    monkeypatch.setattr(L, "GROUP_NAMES", 1)
    api = _api(names=("AAA", "BBB", "CCC"))
    early = []
    art = _run_fast(api, names=("AAA", "BBB", "CCC"), on_group=lambda a: early.append((a["headline"], sorted(a["trade_list"]["live"]["rows"]))))
    assert [rows for _, rows in early] == [["AAA"], ["AAA", "BBB"]]
    assert "group 1 of 3" in early[0][0] and "group" not in art["headline"]
    assert sorted(art["trade_list"]["live"]["rows"]) == ["AAA", "BBB", "CCC"]
    assert sum(1 for b in api.posts if b["options"]) == 3            # nothing already read is read again


def test_a_name_past_the_time_limit_is_not_read_and_what_was_read_is_kept(monkeypatch):
    monkeypatch.setattr(L, "GROUP_NAMES", 1)
    monkeypatch.setattr(F, "BATCH", 6)
    api = _api(names=("AAA", "BBB"))
    t = {"now": NOW}
    real_post = api.post

    def post(path, body):
        out = real_post(path, body)
        if body["options"]:
            t["now"] = NOW + timedelta(seconds=L.BUDGET_S + 1)       # the first option read takes too long
        return out

    import requests

    class _Resp:
        def __init__(self, j):
            self.status_code, self._j = 200, j

        def json(self):
            return self._j

    monkeypatch.setattr(requests, "get", lambda url, headers=None, params=None, timeout=None: _Resp(api.get(url.replace("http://x", ""), **(params or {}))))
    art = _fast(api, ("AAA", "BBB"), post=post, clock=lambda: t["now"])
    assert set(art["trade_list"]["live"]["rows"]) == {"AAA"}
    assert next(r for r in art["not_shown"] if r["symbol"] == "BBB")["kind"] == "not_read"


def test_a_setting_switches_the_fast_read_off_without_a_deploy(monkeypatch):
    from tradepro_strategies import income_spreads as I
    from tradepro_strategies.cli import spread_candidates_live as CLI
    for value, want in (("true", True), ({"value": "on"}, True), (None, False), ("false", False)):
        monkeypatch.setattr(I, "_kv_get", lambda b, t, k, v=value: v)
        assert CLI.full_chains_setting("http://x", "") is want

    def down(b, t, k):
        raise RuntimeError("settings unreadable")
    monkeypatch.setattr(I, "_kv_get", down)
    assert CLI.full_chains_setting("http://x", "") is False


def test_the_name_limit_never_cuts_an_owner_name(monkeypatch):
    monkeypatch.setattr(L, "FAST_MAX_NAMES", 1)
    api = _api(names=("AAA", "BBB", "CCC"))
    art = _run_fast(api, names=("AAA", "BBB", "CCC"))
    assert sorted(art["trade_list"]["live"]["rows"]) == ["AAA", "BBB", "CCC"]
    assert "left out" not in art["headline"]


# ── the feed goes dark during the run (28 Dec 2026) ───────────────────────
#
# Four minutes into the 13:00 New York run IBKR stopped serving prices. Every option came back
# with no bid, ask or last; the run counted 80 names as priced, published a live list of 80
# "no put quoted on both sides" rows and logged itself ok.


class DarkApi(Api):
    """Prices until `dark_from` requests have been made, none until `back_at` (None = never)."""

    def __init__(self, contracts, dark_from, back_at=None):
        super().__init__(contracts)
        self.dark_from, self.back_at, self.n = dark_from, back_at, 0

    def post(self, path, body):
        self.n += 1
        if self.n > self.dark_from and (self.back_at is None or self.n < self.back_at):
            self.posts.append(body)
            return {"stocks": [{"conId": c, "spot": None, "spotSource": None} for c in body["stocks"]],
                    "options": [{"conId": c, "bid": None, "ask": None, "last": None} for c in body["options"]],
                    "tooManyRequests": False}
        return super().post(path, body)


def _dark_api(names, dark_from, back_at=None):
    contracts = {"SPY": _contracts("SPY", under=1)}
    for i, n in enumerate(names):
        contracts[n] = _contracts(n, under=11 + i)
    return DarkApi(contracts, dark_from, back_at)


def test_a_feed_dark_before_any_option_is_priced_is_no_live_prices_not_a_list_of_unquoted_names():
    naps, resets, early = [], [], []
    api = _dark_api(("AAA", "BBB"), dark_from=2)             # the probe and the share prices are served, nothing after
    art = _run_fast(api, names=("AAA", "BBB"), sleep=naps.append, reset_session=lambda: resets.append(1) or "done",
                    on_group=early.append)
    assert art["status"] == "no live prices" and "stopped serving prices during the run" in art["headline"]
    assert art["candidates"] == [] and "trade_list" not in art and early == []
    assert art["read"]["names_priced"] == 0 and art["read"]["dark_waits"] == 3
    assert naps.count(L.DARK_WAIT_S) == 3 and resets == [1] and art["session_reset"] == "done"


def test_prices_that_come_back_within_the_wait_are_read_and_the_run_is_an_ordinary_live_list():
    naps = []
    # requests: 1 probe, 2 share prices, 3 options (dark), 4 cold repeat (dark), 5 share probe (dark),
    # 6 share probe after the wait (back), 7 options again.
    api = _dark_api(("AAA",), dark_from=2, back_at=6)
    art = _run_fast(api, sleep=naps.append, reset_session=lambda: "done")
    assert art["status"] == "live" and "feed_went_dark" not in art
    assert art["read"]["names_priced"] == 1 and art["read"]["dark_waits"] == 1 and naps.count(L.DARK_WAIT_S) == 1
    assert all(r["bid"] == 1.5 for r in art["trade_list"]["live"]["rows"]["AAA"])


def test_names_priced_before_the_feed_went_dark_are_kept_and_the_rest_say_why(monkeypatch):
    monkeypatch.setattr(L, "GROUP_NAMES", 1)
    monkeypatch.setattr(F, "BATCH", 12)                      # one name's legs a request
    api = _dark_api(("AAA", "BBB", "CCC"), dark_from=3)      # AAA's options are served, then nothing
    art = _run_fast(api, names=("AAA", "BBB", "CCC"), sleep=lambda s: None, reset_session=lambda: "done")
    assert art["status"] == "live" and sorted(art["trade_list"]["live"]["rows"]) == ["AAA"]
    assert art["feed_went_dark"]["names_not_read"] == ["BBB", "CCC"]
    assert "2 names not read: IBKR stopped serving prices during the run" in art["headline"]
    kinds = {r["symbol"]: r["kind"] for r in art["not_shown"]}
    assert kinds["BBB"] == kinds["CCC"] == "no_live_prices" and art["read"]["names_priced"] == 1
    ccc = {c["conid"] for c in api.contracts["CCC"]}
    assert not any(ccc & set(b["options"]) for b in api.posts)   # once dark, the names left are not asked for


def test_legs_with_no_price_while_the_share_price_is_served_are_one_names_gap_not_a_dark_feed():
    naps = []
    api = _api(quote=lambda conid, n: {"conId": conid, "bid": None, "ask": None, "last": None})
    art = _run_fast(api, sleep=naps.append, reset_session=lambda: "done")
    assert L.DARK_WAIT_S not in naps and art["read"]["dark_waits"] == 0 and art["read"]["names_priced"] == 0
    row = next(r for r in art["not_shown"] if r["symbol"] == "AAA")
    assert row["kind"] == "no_live_chain" and "no bid, ask or last" in row["not_shown"]
    assert "AAA" not in art["trade_list"]["live"]["rows"]     # empty quotes are not a live read


def test_a_one_sided_quote_is_still_a_read():
    api = _api(quote=lambda conid, n: {"conId": conid, "bid": None, "ask": 0.05, "last": None})
    art = _run_fast(api, sleep=lambda s: None)
    assert art["read"]["names_priced"] == 1 and "AAA" in art["trade_list"]["live"]["rows"]


# ── a share price that comes back empty is asked for again (29 Dec 2026) ──


def _reader(post, repeats=3):
    sleeps = []
    r = F.Reader(lambda path, **kw: {}, post, OPEN, sleep=sleeps.append, clock=lambda: NOW,
                 rate_wait_s=600, cold_retry_s=3, budget_s=1500, spot_repeats=repeats)
    r.contracts = {"AAA": [{"underlying_conid": 1}], "BBB": [{"underlying_conid": 2}], "CCC": [{"underlying_conid": 3}]}
    return r, sleeps


def test_a_share_with_no_price_on_the_first_answer_is_asked_again_alone():
    asked = []

    def post(path, body):
        asked.append(list(body["stocks"]))
        late = len(asked) == 1                         # the first answer carries a price for AAA only
        return {"stocks": [{"conId": c, "spot": None if late and c != 1 else 100.0 + c,
                            "spotSource": None if late and c != 1 else "last"} for c in body["stocks"]]}

    r, sleeps = _reader(post)
    r.read_spots(["AAA", "BBB", "CCC"])
    assert asked == [[1, 2, 3], [2, 3]]                # the repeat names only what was missing
    assert r.spots == {"AAA": 101.0, "BBB": 102.0, "CCC": 103.0} and not r.fail
    assert r.stats["share_price_repeats"] == 1 and sleeps == [3]


def test_repeats_stop_when_one_brings_nothing_new_and_the_name_says_why():
    asked = []

    def post(path, body):
        asked.append(list(body["stocks"]))
        return {"stocks": [{"conId": c, "spot": 101.0 if c == 1 else None, "spotSource": "last" if c == 1 else None}
                           for c in body["stocks"]]}

    r, _ = _reader(post)
    r.read_spots(["AAA", "BBB"])
    assert asked == [[1, 2], [2]]                      # one repeat brought nothing: no third request
    assert r.fail["BBB"] == ("no_live_price", "IBKR served no in-session price for the share")


def test_a_prior_close_is_still_not_a_live_price_after_the_repeats():
    r, _ = _reader(lambda path, body: {"stocks": [{"conId": c, "spot": 99.0, "spotSource": "prior_close"} for c in body["stocks"]]})
    r.read_spots(["AAA"])
    assert not r.spots and "prior close" in r.fail["AAA"][1]
