import sys

from pyomo.environ import ConcreteModel, NonNegativeReals, Var, Reals, sqrt
from numpy import arange
import pandas as pd

from project.resources_models.resources import Resource


class ConvLoad(Resource):
    resource_count = 0
    ConvLoad_ids =[]
    reserve_var_names = ('U_ConvLoad', 'D_ConvLoad')
    def __init__(
            self,
            resource_id_original: str,
            resource_id_model: int,
            resource_node: str,
            resource_cel: int,
            system_reserves_participation: int,
            resource_reserves_participation: int,
            hours: int,
            pmax: int,
            pmin: int,
            qmin: int,
            qmax: int,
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
        ConvLoad.resource_count += 1
        self.pmax = pmax
        self.qmax = qmax
        self.pmin = pmin
        self.qmin = qmin
        self.type = "ConvLoad"
        ConvLoad.ConvLoad_ids.append(resource_id_original)
    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"ConvLoad"
            f"Reserves participation: {[self.resource_reserves_participation]} | "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    def get_variables(self, model) -> None:
        if not hasattr(model, "P_ConvLoad"):
            self._create_variables_energy(model, ConvLoad.resource_count)
        if self._system_reserves_on() and not hasattr(model, "U_ConvLoad"):
            self._create_reserves_variables_reserve(model, ConvLoad.resource_count)

    def get_constraints(self, model) -> None:
        self._create_constraint_energy(model)
        self._create_constraint_reactive_energy(model)
        if self._system_reserves_on() and not self._participates_in_reserves():
            self._fix_reserves_to_zero(model)

    def _create_variables_energy(self, model, resources_count) -> None:
        """Create variables for pyomo model"""
        m = model
        m.P_ConvLoad = Var(ConvLoad.ConvLoad_ids, arange(self.hours), domain=Reals)
        # Set it to reals because PV can consume reactive. In this case should be negative in the profile
        m.Q_ConvLoad = Var(ConvLoad.ConvLoad_ids, arange(self.hours), domain=Reals)
        model.Q_abs_load = Var(ConvLoad.ConvLoad_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_reserves_variables_reserve(self, model, resources_count) -> None:
        """Create variables for pyomo model"""
        m = model
        if self._system_reserves_on():
            m.U_ConvLoad = Var(ConvLoad.ConvLoad_ids, arange(self.hours), domain=NonNegativeReals)
            m.D_ConvLoad = Var(ConvLoad.ConvLoad_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_constraint_reactive_energy(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            m.c1.add(m.Q_ConvLoad[self.resource_id_original, t] <= self.qmax)
            m.c1.add(m.Q_ConvLoad[self.resource_id_original, t] >= self.qmin)
            model.c1.add(model.Q_abs_load[self.resource_id_original, t] >= model.Q_ConvLoad[self.resource_id_original, t])
            model.c1.add(model.Q_abs_load[self.resource_id_original, t] >= -model.Q_ConvLoad[self.resource_id_original, t])

    def _create_constraint_energy(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            m.c1.add(m.P_ConvLoad[self.resource_id_original, t] <= self.pmax)
            m.c1.add(m.P_ConvLoad[self.resource_id_original, t] >= self.pmin)

    def get_electricity_output(self, model, hour):
        return 0
        #return model.P_ConvLoad[self.resource_id_original, hour] + model.Q_abs_load[self.resource_id_original, hour]

    def get_reactive_output(self, model, hour):
        return -model.Q_ConvLoad[self.resource_id_original, hour]

    def get_electricity_output_generator(self, model, hour):
        return model.P_ConvLoad[self.resource_id_original, hour]

    def get_reactive_output_generator(self, model, hour):
        return model.Q_ConvLoad[self.resource_id_original, hour]

    def get_electricity_output_load(self, model, hour):
        return 0

    def get_reactive_output_load(self, model, hour):
        return 0

    def get_upward_reserve_output(self, model, hour):
            return 0

    def get_downward_reserve_output(self, model, hour):
            return 0

    def save_results(self, model):
        m = model
        df = pd.DataFrame({
            "Resource": [self.resource_id_original] * self.hours,
            "Hour": [t + 1 for t in range(self.hours)],
            f"Electricity Output ({self.units})": [m.P_ConvLoad[self.resource_id_original, t]() for t in range(self.hours)],
            f"Reactive Output ({self.reactive_units})": [m.Q_ConvLoad[self.resource_id_original, t]() for t in range(self.hours)],
        })

        return df
