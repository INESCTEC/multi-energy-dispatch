from abc import ABC, abstractmethod


class Resource(ABC):

    def __init__(self, resource_id_original: str, resource_id_model: int, resource_node: str, resource_cel:int,
                 system_reserves_participation: int,
                 resource_reserves_participation: int, hours: int, units: str) -> None:
        self.resource_id_original = resource_id_original
        self.resource_id_model = resource_id_model
        self.resource_node = resource_node
        self.resource_cel = resource_cel
        self.system_reserves_participation = system_reserves_participation
        self.resource_reserves_participation = resource_reserves_participation
        self.hours = hours
        self.units = units

    # Names of the subclass's reserve variables, all indexed [resource_id, t].
    reserve_var_names: tuple = ()

    # True for a resource whose outputs are given constants, not decision variables (EV clusters).
    # Fixed inputs count in every total, bid and cost, but not in the U = ratio·D constraint,
    # which relates only the optimized portfolio (Bidding.create_constraints_market).
    fixed_input: bool = False

    def _system_reserves_on(self) -> bool:
        """The system-level reserves market is modelled (same for every instance)."""
        return bool(self.system_reserves_participation)

    def _participates_in_reserves(self) -> bool:
        """This resource offers reserves."""
        return self._system_reserves_on() and bool(self.resource_reserves_participation)

    def _fix_reserves_to_zero(self, model) -> None:
        """
        Non-participating resource: fix all of its reserve variables to 0 (U = D = 0).

        Reserve variables are created for every resource of a class whenever system
        reserves are on, so without this a non-participating resource would get free,
        unbounded reserve variables.
        """
        for name in self.reserve_var_names:
            var = getattr(model, name, None)
            if var is None:
                continue
            for index in var:
                if index[0] == self.resource_id_original:
                    var[index].fix(0)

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
        """Every class after Resource() needs to have a create_model function"""
        pass

    @abstractmethod
    def get_constraints(self, model):
        """Every class after Resource() needs to have a create_model function"""
        pass

    @abstractmethod
    def save_results(self, model, writer):
        """Every class after Resource() needs to have a create_model function"""
        pass

    def get_electricity_output(self, model, hour: int):
        """By default, resources do not consume/produce electricity energy."""
        return 0

    def get_reactive_output(self, model, hour: int):
        """By default, resources do not consume/produce reactive energy."""
        return 0

    def get_thermal_output(self, model, hour: int):
        """By default, resources do not consume/produce thermal energy."""
        return 0

    def get_gas_output(self, model, hour: int):
        """By default, resources do not consume/produce gas energy."""
        return 0

    def get_biomass_output(self, model, hour: int):
        """By default, resources do not consume biomass energy."""
        return 0

    def get_upward_reserve_output(self, model, hour: int):
        """By default, resources do not provide reserves."""
        return 0

    def get_downward_reserve_output(self, model, hour: int):
        """By default, resources do not provide reserves."""
        return 0
