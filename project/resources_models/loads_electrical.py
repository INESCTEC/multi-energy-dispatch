import sys

from pyomo.environ import ConcreteModel, NonNegativeReals, Var, Binary, Reals
from numpy import arange
import pandas as pd

from project.resources_models.loads import Loads


class ElectricalLoad(Loads):
    resource_count = 0
    load_ids = []
    def __init__(
            self,
            resource_id_original: str,
            resource_id_model: int,
            resource_node: str,
            resource_cel: int,
            electrical_load_profile: list,
            electrical_load_profile_q: list,
            hours: int,
            units: str = "kW",
    ):
        super().__init__(
            resource_id_original,
            resource_id_model,
            resource_node,
            resource_cel,

            hours,
            units,
        )
        ElectricalLoad.resource_count += 1
        self.electrical_load_profile = electrical_load_profile
        self.electrical_load_profile_q = electrical_load_profile_q
        self.hours = hours
        self.units = units
        self.type = "ElectricalLoad"
        ElectricalLoad.load_ids.append(resource_id_original)

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"Type: {self.type} |"
            f"Load profile {self.units}: {self.electrical_load_profile} |"
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    ##########################################################################################
    # Define electrical load optimization model
    ##########################################################################################

    def get_variables(self, model) -> None:
        if getattr(model, "P_load_electrical", False):
            return
        self._create_variables_energy(model, ElectricalLoad.resource_count)

    def get_constraints(self, model) -> None:
        self._create_constraint_energy(model)

    def _create_variables_energy(self, model, resources_count) -> None:
        """Create variables for pyomo model"""
        m = model
        m.P_load_electrical = Var(ElectricalLoad.load_ids, arange(self.hours), domain=Reals)
        m.Q_load_electrical = Var(ElectricalLoad.load_ids, arange(self.hours), domain=Reals)

    def _create_constraint_energy(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            m.c1.add(m.P_load_electrical[self.resource_id_original, t] == self.electrical_load_profile[t])
            m.c1.add(m.Q_load_electrical[self.resource_id_original, t] == self.electrical_load_profile_q[t])

    def get_electricity_output(self, model, hour):
        return model.P_load_electrical[self.resource_id_original, hour]

    def get_reactive_output(self, model, hour):
        return model.Q_load_electrical[self.resource_id_original, hour]

    def get_electricity_output_load(self, model, hour):
        return model.P_load_electrical[self.resource_id_original, hour]

    def get_reactive_output_load(self, model, hour):
        return model.Q_load_electrical[self.resource_id_original, hour]

    def get_electricity_output_generator(self, model, hour):
        return 0

    def get_reactive_output_generator(self, model, hour):
        return 0

    def save_results(self, model):
        m = model
        df = pd.DataFrame({
            "Resource": [self.resource_id_original] * self.hours,
            #"ResourceCel": [self.resource_cel] * self.hours,

            "Hour": [t + 1 for t in range(self.hours)],
            f"Electrical Load ({self.units})": [m.P_load_electrical[self.resource_id_original, t].value for t in range(self.hours)],
            f"Reactive Load ({self.reactive_units})": [m.Q_load_electrical[self.resource_id_original, t].value for t in range(self.hours)],
        })

        return df