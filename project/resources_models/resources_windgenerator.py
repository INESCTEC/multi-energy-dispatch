import sys

from pyomo.environ import ConcreteModel, NonNegativeReals, Var, Reals
from numpy import arange
import pandas as pd

from project.resources_models.resources import Resource


class WindGenerator(Resource):
    resource_count = 0
    wind_ids =[]
    reserve_var_names = ('U_WG', 'D_WG')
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
            profile: list,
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
        WindGenerator.resource_count += 1
        self.max_power = max_power
        self.type = "WindGenerator"
        self.profile = profile
        WindGenerator.wind_ids.append(resource_id_original)

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"WindGenerator"
            f"Max capacity {self.units}: {self.max_power} | Wind Power ({self.units}): {self.profile} | "
            f"Reserves participation: {[self.resource_reserves_participation]} | "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    def get_variables(self, model) -> None:
        if not hasattr(model, "P_WG"):
            self._create_variables_energy(model, WindGenerator.resource_count)
        if self._system_reserves_on() and not hasattr(model, "U_WG"):
            self._create_reserves_variables_reserve(model, WindGenerator.resource_count)

    def get_constraints(self, model) -> None:
        self._create_constraint_energy(model)
        self._create_constraint_reserves(model)

    def _create_variables_energy(self, model, resources_count) -> None:
        """Create variables for pyomo model"""
        m = model
        m.P_WG = Var(WindGenerator.wind_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_reserves_variables_reserve(self, model, resources_count) -> None:
        """Create variables for pyomo model"""
        m = model
        if self._system_reserves_on():
            m.U_WG = Var(WindGenerator.wind_ids, arange(self.hours), domain=NonNegativeReals)
            m.D_WG = Var(WindGenerator.wind_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_constraint_energy(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            setpoint = min(self.profile[t], self.max_power)
            m.c1.add(m.P_WG[self.resource_id_original, t] <= setpoint)

    def _create_constraint_reserves(self, model) -> None:
        if self._system_reserves_on() and self.resource_reserves_participation:
            m = model
            for t in range(0, self.hours):
                setpoint = min(self.profile[t], self.max_power)
                m.c1.add(m.U_WG[self.resource_id_original, t] <= setpoint - m.P_WG[self.resource_id_original, t])
                m.c1.add(m.D_WG[self.resource_id_original, t] <= m.P_WG[self.resource_id_original, t])
        elif self._system_reserves_on():
            self._fix_reserves_to_zero(model)

    def get_electricity_output(self, model, hour):
        return -model.P_WG[self.resource_id_original, hour]

    def get_reactive_output(self, model, hour):
        return 0

    def get_electricity_output_generator(self, model, hour):
        return model.P_WG[self.resource_id_original, hour]

    def get_reactive_output_generator(self, model, hour):
        return 0

    def get_electricity_output_load(self, model, hour):
        return 0

    def get_reactive_output_load(self, model, hour):
        return 0

    def get_upward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.U_WG[self.resource_id_original, hour]
        else:
            return 0

    def get_downward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.D_WG[self.resource_id_original, hour]
        else:
            return 0

    def save_results(self, model):
        m = model
        df = pd.DataFrame({
            "Resource": [self.resource_id_original] * self.hours,
            "Hour": [t + 1 for t in range(self.hours)],
            f"P_WG ({self.units})": [m.P_WG[self.resource_id_original, t].value for t in range(self.hours)],
            f"U_WG ({self.units})": [m.U_WG[self.resource_id_original, t].value if self._system_reserves_on()
                                                                     and self.resource_reserves_participation else 0 for
                          t in range(self.hours)],
            f"D_WG ({self.units})": [m.D_WG[self.resource_id_original, t].value if self._system_reserves_on()
                                                                     and self.resource_reserves_participation else 0 for
                          t in range(self.hours)],
        })

        return df
