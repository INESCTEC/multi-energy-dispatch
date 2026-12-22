import sys

import pandas as pd

from project.resources_models.resources import Resource


class ElectricVehicle(Resource):
    """
    An EV cluster from datafev (a request with "ev"): a FIXED INPUT, not
    optimized. Power, upward and downward reserve are constants equal to the forecast
    (cluster_power_kW, upward_capability_kW, downward_capability_kW). Positive power = charging =
    consumption, like a load. They count in the totals (P_E, U_E, D_E), the bids, CEL_Breakdown and
    the cost, but not in the U = ratio·D constraint, which only relates the optimized portfolio
    (Bidding.create_constraints_market). No decision variables and no constraints.
    """
    resource_count = 0
    ev_ids = []
    fixed_input = True

    def __init__(
            self,
            resource_id_original: str,
            resource_id_model: int,
            resource_node: str,
            resource_cel: int,
            system_reserves_participation: int,
            resource_reserves_participation: int,
            hours: int,
            profile_cluster_power: list,
            profile_upward: list,
            profile_downward: list,

            units: str = "kW",
    ):
        super().__init__(
            resource_id_original,
            resource_id_model,
            resource_node,
            resource_cel,
            system_reserves_participation,
            resource_reserves_participation,
            hours,
            units,
        )
        ElectricVehicle.resource_count += 1

        self.type = "ElectricVehicle"
        self.profile_cluster_power = profile_cluster_power
        self.profile_upward = profile_upward
        self.profile_downward = profile_downward

        ElectricVehicle.ev_ids.append(resource_id_original)

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"EV"
            f"Reserves participation: {[self.resource_reserves_participation]} | "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    def get_variables(self, model) -> None:
        """A fixed input: no decision variables."""

    def get_constraints(self, model) -> None:
        """A fixed input: no constraints."""

    def get_electricity_output(self, model, hour):
        return float(self.profile_cluster_power[hour])

    def get_reactive_output(self, model, hour):
        return 0

    def get_electricity_output_generator(self, model, hour):
        return 0

    def get_reactive_output_generator(self, model, hour):
        return 0

    def get_electricity_output_load(self, model, hour):
        return 0

    def get_reactive_output_load(self, model, hour):
        return 0

    def get_upward_reserve_output(self, model, hour):
        # Mode "none", or this row's own "Reserves participation" = 0: no reserves
        return float(self.profile_upward[hour]) if self._participates_in_reserves() else 0.0

    def get_downward_reserve_output(self, model, hour):
        return float(self.profile_downward[hour]) if self._participates_in_reserves() else 0.0

    def save_results(self, model):
        return pd.DataFrame({
            "Resource": [self.resource_id_original] * self.hours,
            "ResourceCel": [self.resource_cel] * self.hours,
            "Hour": [t + 1 for t in range(self.hours)],
            f"Electricity Output ({self.units})": [self.get_electricity_output(model, t) for t in range(self.hours)],
            f"Upward Reserve ({self.units})": [self.get_upward_reserve_output(model, t) for t in range(self.hours)],
            f"Downward Reserve ({self.units})": [self.get_downward_reserve_output(model, t) for t in range(self.hours)],
        })
