"""SPREAD_EXIT_GRID_V1 exit mechanics (no network)."""
from tradepro_strategies import spread_exit_grid as G


def _p(steps, credit=1.0, K1=100.0, low30=95.0):
    return {"credit": credit, "w": 5.0, "K1": K1, "low30": low30, "steps": steps}


def test_take_profit_fires_first():
    p = _p([(0.4, 101, 20, False), (3.0, 90, 0, True)])
    assert abs(G.exit_pnl(p, (0.50, "none", None)) - ((1 - 0.4) / 5 - 0.05)) < 1e-9


def test_loss2x_closes_at_three_times_credit():
    p = _p([(3.1, 97, 20, False), (0.0, 105, 0, True)])
    assert abs(G.exit_pnl(p, (None, "loss2x", None)) - ((1 - 3.1) / 5 - 0.05)) < 1e-9
    assert abs(G.exit_pnl(p, (None, "none", None)) - (1 / 5 - 0.03)) < 1e-9   # held: expires worthless


def test_time_exit_and_expiry_has_no_exit_cost():
    p = _p([(0.8, 101, 10, False), (0.5, 101, 6, False), (0.0, 102, 0, True)])
    assert abs(G.exit_pnl(p, (None, "none", 7)) - ((1 - 0.5) / 5 - 0.05)) < 1e-9


def test_grid_has_sixty_combos_and_labels_are_unique():
    import itertools
    labels = {G.label(c) for c in itertools.product(G.TPS, G.LOSSES, G.TIMES)}
    assert len(labels) == 60
