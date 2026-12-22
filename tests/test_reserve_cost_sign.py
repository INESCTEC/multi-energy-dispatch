"""
Sign of each reserve term in the cost, for one step, with hand-computed numbers. Original formulation:

    f = λE·E·Δt − λB·(U + D) + (λD,E·φD·D − λU,E·φU·U)·Δt

band (up and down) is revenue (−), downward activation is a cost (+), upward activation is
revenue (−). Checked in the model (Bidding.aggregate_all_bids) and in the reported costs
(save_results._step_costs), which must agree.
"""
import pytest
from pyomo.core.expr.visitor import identify_variables
from pyomo.environ import ConcreteModel, ConstraintList, value

import project.optimization.bidding as bidding
import project.save_results as save_results
from project.optimization.bidding import Bidding

DT = 0.25          # INTERVAL_COMPENSATION: 15-minute steps
U, D = 10.0, 4.0   # upward / downward reserve offered in the step (kW)

PRICES = {"Secondary band up": 0.03, "Secondary band down": 0.01,
          "Upward activation": 0.20, "Downward activation": 0.05,
          "Ratio up": 0.3, "Ratio down": 0.4}

# Each case keeps only the prices of one term (the others are 0) and gives its expected value
CASES = {
    "band up":         ({"Secondary band up": 0.03}, -0.03 * U),                                  # -0.30
    "band down":       ({"Secondary band down": 0.01}, -0.01 * D),                                # -0.04
    "activation down": ({"Downward activation": 0.05, "Ratio down": 0.4}, +0.05 * 0.4 * D * DT),  # +0.02
    "activation up":   ({"Upward activation": 0.20, "Ratio up": 0.3}, -0.20 * 0.3 * U * DT),      # -0.15
    "all four":        (PRICES, -0.30 - 0.04 + 0.02 - 0.15),                                      # -0.47
}


@pytest.fixture(autouse=True)
def quarter_hour_steps(monkeypatch):
    monkeypatch.setattr(bidding, "INTERVAL_COMPENSATION", DT)
    monkeypatch.setattr(save_results, "INTERVAL_COMPENSATION", DT)


def _prices(reserve_prices: dict) -> dict:
    """One step of prices: energy, gas and biomass 0, reserve prices 0 unless given."""
    names = ["Energy", "Gas", "Biomass", *PRICES]
    return {name: [reserve_prices.get(name, 0.0)] for name in names}


def _reserve_constraint(model):
    """The constraint that defines P_bidding_reserves[0]."""
    for constraint in model.c1.values():
        names = {v.name for v in identify_variables(constraint.body)}
        if "P_bidding_reserves[0]" in names and "P_bidding[0]" not in names:
            return constraint
    raise AssertionError("no P_bidding_reserves constraint")


@pytest.mark.parametrize("case", CASES)
def test_reserve_term_sign_in_the_model(case):
    reserve_prices, expected = CASES[case]
    model = ConcreteModel()
    model.c1 = ConstraintList()
    bids = Bidding(prices=_prices(reserve_prices), bidding_time=1, system_reserves_participation=1,
                   resources=[], ratio_upward_downward_reserve=None)
    bids.create_variables_bidding(model)
    bids.aggregate_all_bids(model)
    model.U_E[0].fix(U)
    model.D_E[0].fix(D)

    # The equality holds exactly at the hand-computed value of P_bidding_reserves, and not at its opposite
    constraint = _reserve_constraint(model)
    model.P_bidding_reserves[0].value = expected
    assert value(constraint.body) == pytest.approx(value(constraint.upper), abs=1e-12)
    model.P_bidding_reserves[0].value = -expected
    assert value(constraint.body) != pytest.approx(value(constraint.upper), abs=1e-12)


@pytest.mark.parametrize("case", CASES)
def test_reserve_term_sign_in_the_reported_costs(case):
    reserve_prices, expected = CASES[case]
    _, _, _, p_bid_res = save_results._step_costs(_prices(reserve_prices), 0, 0.0, 0.0, 0.0, U, D,
                                                   system_reserves=1)
    assert p_bid_res == pytest.approx(expected, abs=1e-12)


def test_no_reserve_cost_without_the_reserves_market():
    _, _, _, p_bid_res = save_results._step_costs(_prices(PRICES), 0, 0.0, 0.0, 0.0, U, D,
                                                   system_reserves=0)
    assert p_bid_res == 0
