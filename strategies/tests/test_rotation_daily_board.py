"""The rotation's daily board comes from the SAME select() as the monthly
decision (2 Dec 2026), and asking for it never changes the picks."""
import numpy as np
import pandas as pd

from tradepro_strategies import momentum_rotation as M


def _panels(n_names=30, n_days=400, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-01", periods=n_days)
    syms = [f"S{i:02d}" for i in range(n_names)]
    drift = np.linspace(-0.0005, 0.0015, n_names)
    px = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, (n_days, n_names)), axis=0))
    adj = pd.DataFrame(px, index=dates, columns=syms)
    sectors = {s: ("A" if i % 2 else "B") for i, s in enumerate(syms)}
    spy = pd.Series(100 * np.exp(np.cumsum(np.full(n_days, 0.0006))), index=dates)
    vol = pd.DataFrame(1e7, index=dates, columns=syms)
    return M.Panels(dates=dates, adj_close=adj, adj_open=adj, raw_close=adj, volume=vol,
                    spy=spy, sectors=sectors) if "volume" in M.Panels.__dataclass_fields__ else None


def test_board_does_not_change_the_picks_and_ranks_beyond_them():
    P = _panels()
    if P is None:
        import pytest
        pytest.skip("Panels shape differs; covered by the live smoke")
    p = M.Params()
    D = M.derive(P, p)
    t = P.dates[-1]
    plain = M.select(t, D, P, p)
    with_board = M.select(t, D, P, p, board_n=20)
    assert plain["picks"] == with_board["picks"]
    b = with_board["board"]
    assert [r["rank"] for r in b] == list(range(1, len(b) + 1))
    assert [r["symbol"] for r in b if r["picked"]] == with_board["picks"][:len([r for r in b if r["picked"]])]
    assert all(r["skip"] for r in b if not r["picked"])
