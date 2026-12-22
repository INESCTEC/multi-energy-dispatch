"""
HydrogenStorage state of charge: SOC is energy (kWh) and the charge / discharge flows are power
(kW), so each step adds (P_ch x eff_ch - P_dis / eff_dis) x Δt, with Δt = INTERVAL_COMPENSATION
(hours per step), as for the Battery. No solver.
"""
import pytest
from pyomo.environ import ConcreteModel, ConstraintList, NonNegativeReals, Var
from pyomo.repn import generate_standard_repn

import project.resources_models.resources_hydrogenstorage as h2_module
from project.resources_models.resources_electrolyzer import Electrolyzer
from project.resources_models.resources_fuelcell import FuelCell
from project.resources_models.resources_hydrogenstorage import HydrogenStorage

STEPS = 2
EFF_CH, EFF_DIS = 0.9, 0.8


@pytest.fixture
def soc_constraint(monkeypatch):
    """Builds the tank's constraints with Δt = dt; returns {variable name: coefficient} of SOC[t=1]."""
    monkeypatch.setattr(HydrogenStorage, "hydrogen_ids", [])
    monkeypatch.setattr(HydrogenStorage, "resource_count", 0)
    monkeypatch.setattr(Electrolyzer, "Electrolyzer_by_node", {"2": "EL1"})
    monkeypatch.setattr(FuelCell, "FuelCell_by_node", {"2": "FC1"})
    monkeypatch.setattr(FuelCell, "fuel_cel_ids", ["FC1"])

    def build(dt):
        monkeypatch.setattr(h2_module, "INTERVAL_COMPENSATION", dt)
        tank = HydrogenStorage("H1", 0, "2", "3", 0, 0, STEPS, max_capacity=100.0, min_capacity=0.0,
                               initial_SOC=50.0, max_power=10.0, efficiency_ch=EFF_CH,
                               efficiency_dis=EFF_DIS)
        m = ConcreteModel()
        m.c1 = ConstraintList()
        m.P_EL_sto_H2 = Var(["EL1"], range(STEPS), domain=NonNegativeReals)
        tank.get_variables(m)
        tank.get_constraints(m)
        soc_next = m.SOC_sto_H2["H1", 1]
        for constraint in m.c1.values():
            repn = generate_standard_repn(constraint.body)
            names = [v.name for v in repn.linear_vars]
            if soc_next.name in names and m.SOC_sto_H2["H1", 0].name in names:
                return dict(zip(names, repn.linear_coefs))
        raise AssertionError("no SOC update constraint for t = 0")

    return build


@pytest.mark.parametrize("dt", [0.25, 1.0])
def test_soc_flows_are_multiplied_by_the_step_length(soc_constraint, dt):
    coefs = soc_constraint(dt)
    # SOC[1] - SOC[0] - (P_ch * eff_ch - P_dis / eff_dis) * dt == 0  (up to the overall sign)
    sign = coefs["SOC_sto_H2[H1,1]"]
    assert coefs["SOC_sto_H2[H1,0]"] == pytest.approx(-sign)
    assert coefs["P_sto_H2_ch[H1,0]"] == pytest.approx(-sign * EFF_CH * dt)
    assert coefs["P_sto_H2_dis[H1,0]"] == pytest.approx(sign * dt / EFF_DIS)


def test_one_day_at_15_minutes_stores_the_same_energy_as_at_one_hour(soc_constraint):
    """10 kW for 4 quarter-hours (Δt = 0.25) stores what 10 kW for 1 hour stores (Δt = 1)."""
    quarter = soc_constraint(0.25)["P_sto_H2_ch[H1,0]"]
    hour = soc_constraint(1.0)["P_sto_H2_ch[H1,0]"]
    assert 4 * quarter == pytest.approx(hour)
