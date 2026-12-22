import sys

from pyomo.environ import ConcreteModel, NonNegativeReals, Var
from numpy import arange
import pandas as pd

from project.resources_models.resources import Resource


class Boiler(Resource):
    resource_count = 0
    boiler_ids = []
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
        Boiler.resource_count += 1
        self.max_power = max_power
        self.load = load
        self.type = "Boiler"
        self.efficiency_heat = efficiency_heat
        self.flexibility_range = flexibility_range
        Boiler.boiler_ids.append(resource_id_original)

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"Boiler"
            f"Max power {self.units}: {self.max_power} "
            f"Efficiency heat: {self.efficiency_heat} |"
            f"Reserves participation: {[self.resource_reserves_participation]} | "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    def get_variables(self, model) -> None:
        if getattr(model, "P_boiler_B", False):
            return
        self._create_variables_energy(model, Boiler.resource_count)

    def get_constraints(self, model) -> None:
        self._create_constraint_energy(model)

    def _create_variables_energy(self, model, resources_count)-> None:
        """Create variables for Pyomo model"""
        m = model
        m.P_boiler_B = Var(Boiler.boiler_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_boiler_H = Var(Boiler.boiler_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_constraint_energy(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            setpoint = min(self.load[t], self.max_power)
            m.c1.add(m.P_boiler_B[self.resource_id_original, t] == setpoint)
            m.c1.add(m.P_boiler_H[self.resource_id_original, t] == self.efficiency_heat * m.P_boiler_B[self.resource_id_original, t])

    def get_biomass_output(self, model, hour):
        return model.P_boiler_B[self.resource_id_original, hour]

    def get_thermal_output(self, model, hour):
        return -model.P_boiler_H[self.resource_id_original, hour]

    # For powerflow purposes
    def get_electricity_output_load(self, model, hour):
        return 0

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
            f"Boiler_B ({self.units})": [m.P_boiler_B[self.resource_id_original, t].value for t in range(self.hours)],
            f"Boiler_H ({self.units})": [m.P_boiler_H[self.resource_id_original, t].value for t in range(self.hours)],
        })

        return df