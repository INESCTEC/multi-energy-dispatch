from abc import ABC, abstractmethod


class Loads(ABC):
    # Loads are part of the optimized portfolio for the U = ratio·D constraint and the cost split,
    # like any Resource (see Resource.fixed_input); they offer no reserves.
    fixed_input: bool = False

    def __init__(self, resource_id_original: str, resource_id_model: int, resource_node: str,
                 resource_cel: int,
                 hours: int, units: str) -> None:
        self.resource_id_original = resource_id_original
        self.resource_id_model = resource_id_model
        self.resource_node = resource_node
        self.resource_cel = resource_cel
        self.hours = hours
        self.units = units

    @property
    def energy_units(self) -> str:
        """Energy unit matching self.units (kW -> kWh, MW -> MWh)."""
        return f"{self.units}h"

    @property
    def reactive_units(self) -> str:
        """Reactive power unit matching self.units (kW -> kvar, MW -> Mvar)."""
        return f"{self.units[:-1]}var"


    @abstractmethod
    def get_variables(self, model):
        """Every class after Load() needs to have a create_model function"""
        pass

    @abstractmethod
    def get_constraints(self, model):
        """Every class after Load() needs to have a create_model function"""
        pass

    @abstractmethod
    def save_results(self, model, writer):
        """Every class after Load() needs to have a create_model function"""
        pass

    def get_electricity_output(self, model, hour):
        """By default, resources do not consume/produce electricity energy."""
        return 0

    def get_reactive_output(self, model, hour: int):
        """By default, resources do not consume/produce reactive energy."""
        return 0

    def get_thermal_output(self, model, hour):
        """By default, resources do not consume/produce thermal energy."""
        return 0

    def get_gas_output(self, model, hour):
        """By default, resources do not consume/produce gas energy."""
        return 0

    def get_biomass_output(self, model, hour):
        """By default, resources do not consume biomass energy."""
        return 0

    def get_upward_reserve_output(self, model, hour):
        """By default, resources do not provide reserves."""
        return 0

    def get_downward_reserve_output(self, model, hour):
        """By default, resources do not provide reserves."""
        return 0
