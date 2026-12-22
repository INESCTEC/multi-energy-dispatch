"""
Reserve variables must exist whenever system reserves are on, and a resource that
does not participate must have U = D = 0 (no free, unbounded reserve).
"""
import pytest
from pyomo.environ import ConcreteModel, ConstraintList, Objective, SolverFactory, maximize, value

from project.initialize_resources import reset_resource_registries
from project.resources_models.resources_windgenerator import WindGenerator

HOURS = 24
PROFILE = [50.0] * HOURS  # kW available every hour
MAX_POWER = 100.0


def build_wind_model(participation: dict, system_reserves: int = 1):
    """One model with a WindGenerator per entry of {resource_id: reserves_participation}."""
    reset_resource_registries()
    units = [
        WindGenerator(
            resource_id_original=rid, resource_id_model=i, resource_node="2", resource_cel=3,
            system_reserves_participation=system_reserves,
            resource_reserves_participation=flag, hours=HOURS, max_power=MAX_POWER, profile=PROFILE,
        )
        for i, (rid, flag) in enumerate(participation.items())
    ]
    m = ConcreteModel()
    m.c1 = ConstraintList()
    for unit in units:
        unit.get_variables(m)
    for unit in units:
        unit.get_constraints(m)
    return m, units


def _ipopt():
    solver = SolverFactory("ipopt")
    if not solver.available(exception_flag=False):
        pytest.skip("ipopt not available")
    return solver


def test_reserve_vars_exist_when_only_second_unit_participates():
    m, _ = build_wind_model({"W1": 0, "W2": 1})
    assert hasattr(m, "U_WG") and hasattr(m, "D_WG")
    for t in range(HOURS):
        assert m.U_WG["W1", t].fixed and m.U_WG["W1", t].value == 0
        assert m.D_WG["W1", t].fixed and m.D_WG["W1", t].value == 0
        assert not m.U_WG["W2", t].fixed
        assert not m.D_WG["W2", t].fixed


def test_non_participating_unit_gets_no_reserve_when_solved():
    m, units = build_wind_model({"W1": 0, "W2": 1})
    # Reward reserve heavily: an unconstrained U_WG would be pushed to its bound.
    m.obj = Objective(
        expr=sum(m.P_WG[r, t] + 10 * m.U_WG[r, t] + 10 * m.D_WG[r, t]
                 for r in ("W1", "W2") for t in range(HOURS)),
        sense=maximize,
    )
    _ipopt().solve(m)
    for t in range(HOURS):
        assert value(m.U_WG["W1", t]) == 0
        assert value(m.D_WG["W1", t]) == 0
        # W2 participates: U + D is bounded by its available power (U <= setpoint - P, D <= P)
        assert value(m.U_WG["W2", t]) + value(m.D_WG["W2", t]) == pytest.approx(PROFILE[t], abs=1e-4)
    w1, w2 = units
    assert w1.get_upward_reserve_output(m, 0) == 0
    assert w2.get_upward_reserve_output(m, 0) is m.U_WG["W2", 0]


def test_no_reserve_vars_when_system_reserves_off():
    m, _ = build_wind_model({"W1": 1, "W2": 1}, system_reserves=0)
    assert not hasattr(m, "U_WG") and not hasattr(m, "D_WG")


def test_reserve_vars_exist_even_if_no_unit_participates():
    """Other classes (e.g. HydrogenStorage) may reference them; all must be fixed to 0."""
    m, _ = build_wind_model({"W1": 0, "W2": 0})
    assert all(v.fixed and v.value == 0 for v in m.U_WG.values())
    assert all(v.fixed and v.value == 0 for v in m.D_WG.values())
