import sys

from pyomo.environ import ConcreteModel, NonNegativeReals, Var
from numpy import arange
import pandas as pd

from project.resources_models.resources import Resource


class GeoExchange(Resource):
    resource_count = 0
    Geo_ids=[]
    reserve_var_names = ('U_GE', 'D_GE')
    def __init__(
        self,
        resource_id_original: str,
        resource_id_model: int,
        resource_node: str,
        resource_cel: int,
        system_reserves_participation: int,
        resource_reserves_participation: int,
        hours: int,
        max_power: float,
        efficiency_heat: float,
        load: list,
        flexibility_range: float = 0.1,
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
        GeoExchange.resource_count += 1
        self.max_power = max_power
        self.load = load
        self.type = "GeoExchange"
        self.efficiency_heat = efficiency_heat
        self.flexibility_range = flexibility_range
        GeoExchange.Geo_ids.append(resource_id_original)

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"GeoExchange"
            f"Max power {self.units}: {self.max_power} "
            f"Efficiency heat: {self.efficiency_heat} |"
            f"Reserves participation: {[self.resource_reserves_participation]} | "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    def get_variables(self, model) -> None:
        if not hasattr(model, "P_GE_E"):
            self._create_variables_energy(model, GeoExchange.resource_count)
        if self._system_reserves_on() and not hasattr(model, "U_GE"):
            self._create_reserves_variables_reserve(model, GeoExchange.resource_count)

    def get_constraints(self, model) -> None:
        self._create_constraint_energy(model)
        self._create_constraint_reserves(model)

    def _create_variables_energy(self, model, resources_count) -> None:
        """Create variables for Pyomo model"""
        m = model
        m.P_GE_E = Var(GeoExchange.Geo_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_GE_H = Var(GeoExchange.Geo_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_load_GE = Var(GeoExchange.Geo_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_reserves_variables_reserve(self, model, resources_count) -> None:
        """Create variables for Pyomo model"""
        m = model
        if self._system_reserves_on():
            m.U_GE = Var(GeoExchange.Geo_ids, arange(self.hours), domain=NonNegativeReals)
            m.D_GE = Var(GeoExchange.Geo_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_constraint_energy(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            max_heat = self.efficiency_heat * self.max_power
            setpoint = min(self.load[t], max_heat)

            m.c1.add(m.P_load_GE[self.resource_id_original, t] == setpoint)
            m.c1.add(m.P_GE_H[self.resource_id_original, t] == m.P_load_GE[self.resource_id_original, t])
            m.c1.add(m.P_GE_H[self.resource_id_original, t] == self.efficiency_heat * m.P_GE_E[self.resource_id_original, t])

    def _create_constraint_reserves(self, model) -> None:
        if self._system_reserves_on() and self.resource_reserves_participation:
            m = model
            for t in range(0, self.hours):
                m.c1.add(m.U_GE[self.resource_id_original, t] <= self.flexibility_range * m.P_GE_E[self.resource_id_original, t])
                m.c1.add(m.D_GE[self.resource_id_original, t] <= self.flexibility_range * m.P_GE_E[self.resource_id_original, t])
                m.c1.add(m.P_GE_E[self.resource_id_original, t] + m.D_GE[self.resource_id_original, t] <= self.max_power)
        elif self._system_reserves_on():
            self._fix_reserves_to_zero(model)

    def get_electricity_output(self, model, hour):
        return model.P_GE_E[self.resource_id_original, hour]

    def get_electricity_output_load(self, model, hour):
        return model.P_GE_E[self.resource_id_original, hour]

    def get_thermal_output(self, model, hour):
        return -model.P_GE_H[self.resource_id_original, hour] * self.efficiency_heat

    def get_upward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.U_GE[self.resource_id_original, hour]
        else:
            return 0

    def get_downward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.D_GE[self.resource_id_original, hour]
        else:
            return 0

        # For powerflow purposes
    def get_reactive_output_load(self, model, hour):
        return 0

    def get_electricity_output_generator(self, model, hour):
        return 0

    def get_reactive_output_generator(self, model, hour):
        return 0

    def save_results(self, model):
        m = model
        df = pd.DataFrame({
            "Resource": [self.resource_id_original] * self.hours,
            "Hour": [t + 1 for t in range(self.hours)],
            f"Electricity Input ({self.units})": [m.P_GE_E[self.resource_id_original, t]() for t in range(self.hours)],
            f"Heat Output ({self.units})": [m.P_GE_H[self.resource_id_original, t]() for t in range(self.hours)],
            f"Upward Reserve ({self.units})": [
                m.U_GE[
                    self.resource_id_original, t]() if self._system_reserves_on() and self.resource_reserves_participation else 0
                for t in range(self.hours)
            ],
            f"Downward Reserve ({self.units})": [
                m.D_GE[
                    self.resource_id_original, t]() if self._system_reserves_on() and self.resource_reserves_participation else 0
                for t in range(self.hours)
            ],
        })

        return df