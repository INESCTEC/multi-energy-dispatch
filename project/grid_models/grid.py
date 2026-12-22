import math
import sys
from typing import List

from pyomo.core import RangeSet
from pyomo.environ import NonNegativeReals, Reals, Var, Param
from numpy import arange
import pandas as pd

from project.config import DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM


class Grid:
    grid_count = 0
    all_grid = []
    def __init__(
            self,
            s_base: int,
            is_transmission: bool,
            grid_type: str = "dist",
    ):

        self.s_base = s_base
        self.is_transmission = is_transmission
        self.grid_type = grid_type

        Grid.grid_count += 1
        Grid.all_grid.append(self)

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"Grid"
            f" S_base: {self.s_base} | "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    def get_variables(self, model) -> None:
        if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            if not hasattr(model, "S_base_dist"):
                self._create_parameters_grid_dso(model)
        elif TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
            if not hasattr(model, "S_base_trans"):
                self._create_parameters_grid_tso(model)
        elif DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
            if self.grid_type == "dist" and not hasattr(model, "S_base_dist"):
                self._create_parameters_grid_dso(model)
            elif self.grid_type == "trans" and not hasattr(model, "S_base_trans"):
                self._create_parameters_grid_tso(model)

    def _create_parameters_grid_dso(self, model) -> None:
        """Create variables for pyomo model"""
        m = model

        m.S_base_dist = Param(initialize=self.s_base)
        m.is_transmission_dist = Param(initialize=self.is_transmission)

    def _create_parameters_grid_tso(self, model) -> None:
        """Create variables for pyomo model"""
        m = model

        m.S_base_trans = Param(initialize=self.s_base)
        m.is_transmission_trans = Param(initialize=self.is_transmission)
