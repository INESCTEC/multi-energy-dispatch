import sys

from numpy import arange
from pyomo.environ import ConcreteModel, NonNegativeReals, Var, Binary, Reals
import pandas as pd

from project.resources_models.resources import Resource


class CHP(Resource):
    resource_count = 0
    chp_ids = []
    reserve_var_names = ('U_CHP_G', 'U_CHP_H', 'U_CHP_E', 'D_CHP_G', 'D_CHP_H', 'D_CHP_E')
    __slots__ = (
        "max_power",
        "efficiency_heat",
        "efficiency_elec",
        "type",
    )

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
        efficiency_elec: float,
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
        CHP.resource_count += 1
        self.max_power = max_power
        self.load = load
        self.efficiency_heat = efficiency_heat
        self.efficiency_elec = efficiency_elec
        self.flexibility_range = flexibility_range
        self.type = "CHP"
        CHP.chp_ids.append(resource_id_original)

    def __repr2__(self, abbreviated: int = 1) -> str:
            return repr(
                f"Max capacity  {self.units}: {self.max_power} |"
                f"Efficiency heat: {self.efficiency_heat} |"
                f"Efficiency elec: {self.efficiency_elec} |"
                f"Reserves participation: {['No', 'Yes'][self.resource_reserves_participation]} | "
                f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
                f"{sys.getsizeof(self)} bits of memory"
            )

    ##########################################################################################
    # Define PV optimization model
    ##########################################################################################

    def get_variables(self, model) -> None:
        if not hasattr(model, "P_CHP_G"):
            self._create_variables_energy(model, CHP.resource_count)
        if self._system_reserves_on() and not hasattr(model, "U_CHP_G"):
            self._create_reserves_variables_reserve(model, CHP.resource_count)

    def get_constraints(self, model) -> None:
        self._create_constraint_energy(model)
        self._create_constraint_reserves(model)

    def _create_variables_energy(self, model, resources_count) -> None:
        """Create variables for pyomo model"""
        m = model
        m.P_CHP_G = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_CHP_H = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_CHP_E = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_CHP_load = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_reserves_variables_reserve(self, model, resources_count) -> None:
        """Create variables for pyomo model"""
        m = model
        if self._system_reserves_on():
            m.U_CHP_G = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
            m.U_CHP_H = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
            m.U_CHP_E = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
            m.D_CHP_G = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
            m.D_CHP_H = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)
            m.D_CHP_E = Var(CHP.chp_ids, arange(self.hours), domain=NonNegativeReals)

    def _create_constraint_energy(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            setpoint = min(self.load[t], self.max_power)

            m.c1.add(m.P_CHP_G[self.resource_id_original, t] == setpoint)
            m.c1.add(m.P_CHP_E[self.resource_id_original, t] == self.efficiency_elec * m.P_CHP_G[self.resource_id_original, t])
            m.c1.add(m.P_CHP_H[self.resource_id_original, t] == self.efficiency_heat * m.P_CHP_G[self.resource_id_original, t])

    def _create_constraint_reserves(self, model) -> None:
        if self._system_reserves_on() and self.resource_reserves_participation:
            m = model
            for t in range(0, self.hours):
                    m.c1.add(m.P_CHP_G[self.resource_id_original, t] + m.U_CHP_G[self.resource_id_original, t] <= self.max_power)
                    m.c1.add(m.U_CHP_G[self.resource_id_original, t] <= self.flexibility_range * m.P_CHP_G[self.resource_id_original, t])
                    m.c1.add(m.D_CHP_G[self.resource_id_original, t] <= self.flexibility_range * m.P_CHP_G[self.resource_id_original, t])
                    m.c1.add(m.U_CHP_H[self.resource_id_original, t] == self.efficiency_heat * m.U_CHP_G[self.resource_id_original, t])
                    m.c1.add(m.D_CHP_H[self.resource_id_original, t] == self.efficiency_heat * m.D_CHP_G[self.resource_id_original, t])
                    m.c1.add(m.U_CHP_E[self.resource_id_original, t] == self.efficiency_elec * m.U_CHP_G[self.resource_id_original, t])
                    m.c1.add(m.D_CHP_E[self.resource_id_original, t] == self.efficiency_elec * m.D_CHP_G[self.resource_id_original, t])
        elif self._system_reserves_on():
            self._fix_reserves_to_zero(model)

    def get_electricity_output(self, model, hour):
        return -model.P_CHP_E[self.resource_id_original, hour]

    def get_electricity_output_generator(self, model, hour):
        return model.P_CHP_E[self.resource_id_original, hour]

    def get_reactive_output(self, model, hour):
        return 0

    def get_reactive_output_generator(self, model, hour):
        return 0

    def get_thermal_output(self, model, hour):
        return -model.P_CHP_H[self.resource_id_original, hour]

    def get_gas_output(self, model, hour):
        return model.P_CHP_G[self.resource_id_original, hour]

    def get_electricity_output_load(self, model, hour):
        return 0

    def get_reactive_output_load(self, model, hour):
        return 0

    def get_upward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.U_CHP_E[self.resource_id_original, hour]
        else:
            return 0

    def get_downward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.D_CHP_E[self.resource_id_original, hour]
        else:
            return 0

    def save_results(self, model):
        m = model
        df = pd.DataFrame({
                "Resource": [self.resource_id_original] * self.hours,
                "Hour": [t + 1 for t in range(self.hours)],
                f"CHP_G ({self.units})": [m.P_CHP_G[self.resource_id_original, t].value for t in range(self.hours)],
                f"CHP_E ({self.units})": [m.P_CHP_E[self.resource_id_original, t].value for t in range(self.hours)],
                f"CHP_H ({self.units})": [m.P_CHP_H[self.resource_id_original, t].value for t in range(self.hours)],
                f"U_CHP_G ({self.units})": [m.U_CHP_G[self.resource_id_original, t].value if self._system_reserves_on() and
                                             self.resource_reserves_participation else 0 for t in range(self.hours)],
                f"U_CHP_E ({self.units})": [m.U_CHP_E[self.resource_id_original, t].value if self._system_reserves_on() and
                                             self.resource_reserves_participation else 0 for t in range(self.hours)],
                f"U_CHP_H ({self.units})": [m.U_CHP_H[self.resource_id_original, t].value if self._system_reserves_on() and
                                             self.resource_reserves_participation else 0 for t in range(self.hours)],
                f"D_CHP_G ({self.units})": [m.D_CHP_G[self.resource_id_original, t].value if self._system_reserves_on() and
                                             self.resource_reserves_participation else 0 for t in range(self.hours)],
                f"D_CHP_E ({self.units})": [m.D_CHP_E[self.resource_id_original, t].value if self._system_reserves_on() and
                                             self.resource_reserves_participation else 0 for t in range(self.hours)],
                f"D_CHP_H ({self.units})": [m.D_CHP_H[self.resource_id_original, t].value if self._system_reserves_on() and
                                             self.resource_reserves_participation else 0 for t in range(self.hours)],
        })

        return df



