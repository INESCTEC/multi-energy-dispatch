import sys

from pyomo.environ import ConcreteModel, NonNegativeReals, Var, Binary
from numpy import arange
import pandas as pd

from project.config import INTERVAL_COMPENSATION
from project.resources_models.resources import Resource


class Battery(Resource):
    resource_count = 0
    battery_ids = []
    reserve_var_names = ('U_sto_E_ch', 'U_sto_E_dis', 'D_sto_E_ch', 'D_sto_E_dis')

    def __init__(
        self,
        resource_id_original: str,
        resource_id_model: int,
        resource_node: str,
        resource_cel: int,
        system_reserves_participation: int,
        resource_reserves_participation: int,
        hours: int,
        max_capacity: float,
        min_capacity: float,
        initial_SOC: float,
        max_power_charging: float,
        max_power_discharging: float,
        efficiency_ch: float,
        efficiency_dis: float,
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
        Battery.resource_count += 1
        self.max_capacity = max_capacity
        self.min_capacity = min_capacity
        self.initial_SOC = initial_SOC
        self.max_power_charging = max_power_charging
        self.max_power_discharging = max_power_discharging
        self.efficiency_ch = efficiency_ch
        self.efficiency_dis = efficiency_dis
        self.type = "Battery"
        Battery.battery_ids.append(resource_id_original)

    def __repr2__(self, abbreviated: int = 1) -> str:
            return repr(
                f"Max capacity {self.units}: {self.max_capacity} |"
                f"Min capacity {self.units}: {self.min_capacity} |"
                f"Initial SOC {self.units}: {self.initial_SOC} |"
                f"Max power charging {self.units}: {self.max_power_charging} |"
                f"Max power discharging {self.units}: {self.max_power_discharging} |"
                f"Efficiency charging: {self.efficiency_ch} |"
                f"Efficiency discharging: {self.efficiency_dis} |"
                f"Reserves participation: {['No', 'Yes'][self.resource_reserves_participation]} | "
                f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
                f"{sys.getsizeof(self)} bits of memory"
            )

    ##########################################################################################
    # Define Battery optimization model
    ##########################################################################################
    def get_variables(self, model) -> None:
        if not hasattr(model, "SOC_sto_E"):
            self._create_variables_energy(model)
        if self._system_reserves_on() and not hasattr(model, "U_sto_E_ch"):
            self._create_reserves_variables_reserve(model)

    def get_constraints(self, model) -> None:
        self._create_constraint_profile(model)
        self._create_constraint_reserves(model)

    def _create_variables_energy(self, model) -> None:
        """Create variables for pyomo model"""
        m = model
        m.SOC_sto_E = Var(Battery.battery_ids, arange(self.hours + 1), domain=NonNegativeReals)
        m.P_sto_E_ch = Var(Battery.battery_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_sto_E_dis = Var(Battery.battery_ids, arange(self.hours), domain=NonNegativeReals)
        m.P_sto_E_ch_space = Var(Battery.battery_ids, arange(self.hours + 1), domain=NonNegativeReals)
        m.P_sto_E_dis_space = Var(Battery.battery_ids, arange(self.hours + 1), domain=NonNegativeReals)
        m.b_sto_E_ch = Var(Battery.battery_ids, arange(self.hours), domain=Binary)
        m.b_sto_E_space = Var(Battery.battery_ids, arange(self.hours), domain=Binary)

    def _create_reserves_variables_reserve(self, model) -> None:
        """Create variables for pyomo model"""
        m = model
        if self._system_reserves_on():
            m.U_sto_E_ch = Var(Battery.battery_ids, arange(self.hours + 1), domain=NonNegativeReals)
            m.U_sto_E_dis = Var(Battery.battery_ids, arange(self.hours + 1), domain=NonNegativeReals)
            m.D_sto_E_ch = Var(Battery.battery_ids, arange(self.hours + 1), domain=NonNegativeReals)
            m.D_sto_E_dis = Var(Battery.battery_ids, arange(self.hours + 1), domain=NonNegativeReals)

    def _create_constraint_profile(self, model) -> None:
        m = model
        for t in range(0, self.hours):
            m.c1.add(m.SOC_sto_E[self.resource_id_original, t + 1] == m.SOC_sto_E[self.resource_id_original, t] +
                     (m.P_sto_E_ch[self.resource_id_original, t] * self.efficiency_ch -
                      m.P_sto_E_dis[self.resource_id_original, t] / self.efficiency_dis) * INTERVAL_COMPENSATION)
            m.c1.add(m.SOC_sto_E[self.resource_id_original, t + 1] <= self.max_capacity)
            m.c1.add(m.SOC_sto_E[self.resource_id_original, t + 1] >= self.min_capacity)

            m.c1.add(m.P_sto_E_ch[self.resource_id_original, t] + m.P_sto_E_ch_space[self.resource_id_original, t] <=
                     m.b_sto_E_ch[self.resource_id_original, t] * self.max_power_charging)
            m.c1.add(m.P_sto_E_dis[self.resource_id_original, t] + m.P_sto_E_dis_space[self.resource_id_original, t] <=
                     (1 - m.b_sto_E_ch[self.resource_id_original, t]) * self.max_power_discharging)

        m.c1.add(m.SOC_sto_E[self.resource_id_original, 0] == self.initial_SOC)
        m.c1.add(m.SOC_sto_E[self.resource_id_original, self.hours] == self.initial_SOC)

    def _create_constraint_reserves(self, model) -> None:
        if self._system_reserves_on() and self.resource_reserves_participation:
            m = model
            for t in range(0, self.hours):
                m.c1.add(m.U_sto_E_dis[self.resource_id_original, t] <= self.max_power_discharging -
                         m.P_sto_E_dis[self.resource_id_original, t])
                m.c1.add(m.D_sto_E_dis[self.resource_id_original, t] <= m.P_sto_E_dis[self.resource_id_original, t])
                m.c1.add(m.U_sto_E_ch[self.resource_id_original, t] <= m.P_sto_E_ch[self.resource_id_original, t])
                m.c1.add(m.D_sto_E_ch[self.resource_id_original, t] <= self.max_power_charging - m.P_sto_E_ch[self.resource_id_original, t])

                m.c1.add((m.U_sto_E_dis[self.resource_id_original, t] / self.efficiency_dis + m.U_sto_E_ch[self.resource_id_original, t] * self.efficiency_ch) * INTERVAL_COMPENSATION <=
                         m.SOC_sto_E[self.resource_id_original, t] - self.min_capacity)
                m.c1.add((m.D_sto_E_dis[self.resource_id_original, t] / self.efficiency_dis + m.D_sto_E_ch[self.resource_id_original, t] * self.efficiency_ch) * INTERVAL_COMPENSATION <=
                         self.max_capacity - m.SOC_sto_E[self.resource_id_original, t])

                m.c1.add(m.U_sto_E_ch[self.resource_id_original, t] + m.D_sto_E_dis[self.resource_id_original, t] +
                         m.U_sto_E_dis[self.resource_id_original, t] + m.D_sto_E_ch[self.resource_id_original, t] <=
                         m.P_sto_E_ch_space[self.resource_id_original, t + 1] + m.P_sto_E_dis_space[self.resource_id_original, t + 1])
                m.c1.add(m.U_sto_E_ch[self.resource_id_original, t] + m.D_sto_E_dis[self.resource_id_original, t] +
                         m.U_sto_E_dis[self.resource_id_original, t] + m.D_sto_E_ch[self.resource_id_original, t] <=
                         1000000000 * m.b_sto_E_space[self.resource_id_original, t])
                m.c1.add(m.P_sto_E_ch_space[self.resource_id_original, t] + m.P_sto_E_dis_space[self.resource_id_original, t] <=
                         1000000000 * (1 - m.b_sto_E_space[self.resource_id_original, t]))

            m.c1.add(m.U_sto_E_ch[self.resource_id_original, self.hours] == 0)
            m.c1.add(m.D_sto_E_ch[self.resource_id_original, self.hours] == 0)
            m.c1.add(m.U_sto_E_dis[self.resource_id_original, self.hours] == 0)
            m.c1.add(m.D_sto_E_dis[self.resource_id_original, self.hours] == 0)
        elif self._system_reserves_on():
            self._fix_reserves_to_zero(model)

    def get_electricity_output(self, model, hour):
        return -model.P_sto_E_dis[self.resource_id_original, hour] + model.P_sto_E_ch[self.resource_id_original, hour]

    def get_electricity_output_load(self, model, hour):
        return model.P_sto_E_dis[self.resource_id_original, hour]

    def get_reactive_output_load(self, model, hour):
        return 0

    def get_electricity_output_generator(self, model, hour):
        return model.P_sto_E_ch[self.resource_id_original, hour]

    def get_reactive_output_generator(self, model, hour):
        return 0

    def get_upward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.U_sto_E_dis[self.resource_id_original, hour] + model.U_sto_E_ch[self.resource_id_original, hour]
        else:
            return 0

    def get_downward_reserve_output(self, model, hour):
        if self._system_reserves_on() and self.resource_reserves_participation:
            return model.D_sto_E_dis[self.resource_id_original, hour] + model.D_sto_E_ch[self.resource_id_original, hour]
        else:
            return 0

    def save_results(self, model):
        m = model
        df = pd.DataFrame({
            "Resource": [self.resource_id_original] * self.hours,
            "Hour": [t + 1 for t in range(self.hours)],
            f"SOC_sto_E ({self.energy_units})": [m.SOC_sto_E[self.resource_id_original, t].value for t in range(1, self.hours + 1)],
            f"P_sto_E_ch ({self.energy_units})": [m.P_sto_E_ch[self.resource_id_original, t].value for t in range(self.hours)],
            f"P_sto_E_dis ({self.energy_units})": [m.P_sto_E_dis[self.resource_id_original, t].value for t in range(self.hours)],
            f"P_sto_E_ch_space ({self.energy_units})": [m.P_sto_E_ch_space[self.resource_id_original, t].value for t in range(self.hours)],
            f"P_sto_E_dis_space ({self.energy_units})": [m.P_sto_E_dis_space[self.resource_id_original, t].value for t in range(self.hours)],
            "b_sto_E_ch": [m.b_sto_E_ch[self.resource_id_original, t].value for t in range(self.hours)],
            "b_sto_E_space": [m.b_sto_E_space[self.resource_id_original, t].value for t in range(self.hours)],
            f"U_sto_E_ch ({self.energy_units})": [m.U_sto_E_ch[self.resource_id_original, t].value if self._system_reserves_on() and
                                  self.resource_reserves_participation else 0 for t in range(self.hours)],
            f"U_sto_E_dis ({self.energy_units})": [m.U_sto_E_dis[self.resource_id_original, t].value if self._system_reserves_on() and
                                   self.resource_reserves_participation else 0 for t in range(self.hours)],
            f"D_sto_E_ch ({self.energy_units})": [m.D_sto_E_ch[self.resource_id_original, t].value if self._system_reserves_on() and
                                  self.resource_reserves_participation else 0 for t in range(self.hours)],
            f"D_sto_E_dis ({self.energy_units})": [m.D_sto_E_dis[self.resource_id_original, t].value if self._system_reserves_on() and
                                   self.resource_reserves_participation else 0 for t in range(self.hours)],
        })

        return df