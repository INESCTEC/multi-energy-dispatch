from pyomo.environ import ConcreteModel, NonNegativeReals, Reals, Var, Objective, minimize, value
from pyomo.core.expr.relational_expr import EqualityExpression
from pyomo.core.expr.visitor import identify_variables
from numpy import arange
from typing import Callable, Generator, Tuple

from project.config import DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM, POWERFLOW, PENALTY_VOLTAGE, CENTRALIZED_POWERFLOW, \
    INTERVAL_COMPENSATION


class Bidding:
    """
    Handles the bidding process in the optimization model.

    This class:
    - Defines bidding-related variables (electricity, gas, reserves).
    - Aggregates resource-level outputs into market bids.
    - Constructs constraints for energy and reserve participation.
    - Defines the total cost objective function.

    Args:
        prices (dict): Dictionary of market prices per time step (energy, reserves, gas).
        bidding_time (int): Number of time periods (e.g., 24 for daily).
        system_reserves_participation (int): 1 if reserves market is considered, 0 otherwise.
        resources (list): List of resource objects that implement the required output methods.
        ratio_upward_downward_reserve (float | None): U_E = ratio * D_E for the total upward and
            downward reserve; None for no relation between them (no constraint).
    """

    def __init__(self, prices: dict, bidding_time: int, system_reserves_participation: int,
                     resources: list,
                     ratio_upward_downward_reserve: float | None) -> None:
        self.prices = prices
        self.bidding_time = bidding_time
        self.system_reserves_participation = system_reserves_participation
        self.resources = resources
        self.ratio_upward_downward_reserve = ratio_upward_downward_reserve

    def create_bidding(self, model: ConcreteModel) -> None:
        """
        Main entry point to add bidding logic to the Pyomo model.

        Steps:
        - Define bidding-related variables
        - Add constraints for electricity, gas, and reserve markets
        - Define objective function
        - Aggregate all bid components into a total cost
        """
        self.create_variables_bidding(model)

        self.create_constraints_bids_electricity_energy(model)
        self.create_constraints_bids_gas(model)
        self.create_constraints_bids_biomass(model)

        if self.system_reserves_participation:
            self.create_constraints_bids_electricity_reserves(model)
            self.create_constraints_market(model)

        self.aggregate_all_bids(model)
        if CENTRALIZED_POWERFLOW:
            self.define_objective(model)

    def create_variables_bidding(self, model: ConcreteModel) -> None:
        """Define bidding-related variables."""
        model.P_bidding = Var(arange(self.bidding_time), domain=Reals)
        model.P_bidding_electricity = Var(arange(self.bidding_time), domain=Reals)
        model.P_bidding_gas = Var(arange(self.bidding_time), domain=NonNegativeReals)
        model.P_bidding_biomass = Var(arange(self.bidding_time), domain=NonNegativeReals)
        model.P_bidding_reserves = Var(arange(self.bidding_time), domain=Reals)
        model.P_E = Var(range(self.bidding_time), domain=Reals)
        model.P_G = Var(range(self.bidding_time), domain=NonNegativeReals)
        model.P_biomass = Var(range(self.bidding_time), domain=NonNegativeReals)

        if self.system_reserves_participation:
            model.U_E = Var(arange(self.bidding_time), domain=NonNegativeReals)
            model.D_E = Var(arange(self.bidding_time), domain=NonNegativeReals)

    def _aggregate_resource_output(self, model: ConcreteModel, output_getter: Callable) -> Generator[Tuple[int, float], None, None]:
        """Generic method to aggregate resource outputs"""
        for t in range(self.bidding_time):
            total_power = sum(output_getter(resource, model, t) for resource in self.resources)
            yield t, total_power

    def _create_aggregation_constraints(self, model: ConcreteModel, model_var, output_getter: Callable) -> None:
        """
        Helper method to create aggregation constraints for any resource output type.

        When no resource contributes a free variable (e.g. reserves on but no selected
        resource participates), the total is a constant: model_var[t] is fixed to it
        instead of adding an equality. Redundant equalities on such variables can leave
        more equations than variables, which ipopt refuses ("too few degrees of freedom").
        """
        for t, total_power in self._aggregate_resource_output(model, output_getter):
            if not _has_free_variables(total_power):
                constant = value(total_power)
                var = model_var[t]
                if (var.lb is None or constant >= var.lb) and (var.ub is None or constant <= var.ub):
                    var.fix(constant)
                    continue
            model.c1.add(model_var[t] == total_power)

    def create_constraints_bids_electricity_energy(self, model: ConcreteModel) -> None:
        """Aggregate electricity energy bids."""
        self._create_aggregation_constraints(model=model, model_var=model.P_E,
                                             output_getter=lambda resource, model, t: resource.get_electricity_output(
                                                 model, t))

    def create_constraints_bids_gas(self, model: ConcreteModel) -> None:
        """Aggregate gas energy bids."""
        self._create_aggregation_constraints(model=model, model_var=model.P_G,
                                             output_getter=lambda resource, model, t: resource.get_gas_output(model, t))

    def create_constraints_bids_biomass(self, model: ConcreteModel) -> None:
        """Aggregate biomass energy bids."""
        self._create_aggregation_constraints(model=model, model_var=model.P_biomass,
                                             output_getter=lambda resource, model, t: resource.get_biomass_output(model,
                                                                                                                  t))

    def create_constraints_bids_electricity_reserves(self, model: ConcreteModel) -> None:
        """Aggregate electricity reserve bids."""
        self._create_aggregation_constraints(model=model, model_var=model.U_E,
                                             output_getter=lambda resource, model,
                                                                  t: resource.get_upward_reserve_output(model, t))
        self._create_aggregation_constraints(model=model, model_var=model.D_E,
                                             output_getter=lambda resource, model,
                                                                  t: resource.get_downward_reserve_output(model, t))

    def aggregate_all_bids(self, model: ConcreteModel) -> None:
        """Aggregate all bids including reserves if applicable."""
        for t in range(self.bidding_time):
            model.c1.add(model.P_bidding_electricity[t] == self.prices["Energy"][t] * model.P_E[t] * INTERVAL_COMPENSATION)
            if self.system_reserves_participation:
                # f = -lambda_B*(U + D) + (lambda_D,E*phi_D*D - lambda_U,E*phi_U*U)*dt: band is revenue,
                # downward activation is a cost (+), upward activation is revenue (-)
                model.c1.add(model.P_bidding_reserves[t] ==
                    - (self.prices["Secondary band up"][t] * model.U_E[t]
                       + self.prices["Secondary band down"][t] * model.D_E[t])
                    + (self.prices["Downward activation"][t] * self.prices["Ratio down"][t] * model.D_E[t]
                       - self.prices["Upward activation"][t] * self.prices["Ratio up"][t] * model.U_E[t])
                    * INTERVAL_COMPENSATION)
            else:
                model.c1.add(model.P_bidding_reserves[t] == 0)

            # €/kWh x kW x h per step, the same as electricity
            model.c1.add(model.P_bidding_gas[t] == self.prices["Gas"][t] * model.P_G[t] * INTERVAL_COMPENSATION)

            model.c1.add(model.P_bidding_biomass[t] == self.prices["Biomass"][t] * model.P_biomass[t]
                         * INTERVAL_COMPENSATION)

            model.c1.add(model.P_bidding[t] == model.P_bidding_electricity[t] + model.P_bidding_reserves[t] +
                         model.P_bidding_gas[t] + model.P_bidding_biomass[t])

    def create_constraints_market(self, model: ConcreteModel) -> None:
        """
        Relate the upward and downward reserve of the optimized portfolio (reserves market):
        sum of U == ratio * sum of D over the resources that are not fixed inputs.
        Fixed inputs (EV clusters, Resource.fixed_input) are left out: their reserves are given, not
        offered under the ratio, though they still count in U_E / D_E, the bids and the cost.
        ratio None: no relation, no constraint is added.
        """
        ratio = self.ratio_upward_downward_reserve
        if ratio is None:
            return
        # resources holds loads too (Loads also defines fixed_input); getattr for any other model object
        portfolio = [r for r in self.resources if not getattr(r, "fixed_input", False)]
        for t in range(self.bidding_time):
            up = sum(r.get_upward_reserve_output(model, t) for r in portfolio)
            down = sum(r.get_downward_reserve_output(model, t) for r in portfolio)
            if not _has_free_variables(up - ratio * down) and abs(value(up - ratio * down)) < 1e-9:
                continue  # constant and already satisfied (no portfolio reserve): a redundant equation
            # An EqualityExpression, not "up == ratio * down": with plain numbers that would be a
            # Python bool, which Pyomo rejects. A constant that is not satisfied is kept, so the
            # solver reports the model as infeasible instead of the constraint being dropped.
            model.c1.add(EqualityExpression((up, ratio * down)))

    if POWERFLOW and DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
        def define_objective(self, model: ConcreteModel) -> None:
            model.value = Objective(
                expr=(
                    sum(
                        model.P_bidding[t]
                        + model.total_penalty_up_dist[t]
                        + model.total_penalty_down_dist[t]
                        for t in range(self.bidding_time)
                    )
                ), sense=minimize)

    elif POWERFLOW and TRANSMISSION_SYSTEM:
        def define_objective(self, model: ConcreteModel) -> None:
            model.value = Objective(
                expr=(
                    sum(
                        model.P_bidding[t]
                        + model.total_penalty_up[t]
                        + model.total_penalty_down[t]
                        for t in range(self.bidding_time)
                    )
                ), sense=minimize)

    else:
        def define_objective(self, model: ConcreteModel) -> None:
            """Define objective function for the model — no powerflow penalties."""
            model.value = Objective(
                expr=sum(
                    model.P_bidding[t]
                    for t in range(self.bidding_time)
                ),
                sense=minimize,
            )


def _has_free_variables(expr) -> bool:
    """True if expr contains a variable that is not fixed (plain numbers have none)."""
    if isinstance(expr, (int, float)):
        return False
    return next(identify_variables(expr, include_fixed=False), None) is not None
