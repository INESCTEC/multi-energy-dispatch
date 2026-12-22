import sys
import traceback
import math
from typing import List

from pyomo.core import RangeSet
from pyomo.environ import NonNegativeReals, Reals, Var, Param, Set, Binary, sqrt, NonNegativeIntegers
from numpy import arange
import pandas as pd
from collections import defaultdict

from project.config import DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM, EQUALITY_TOLERANCE, \
    SLACKS_GRID_OPERATION_BRANCH_FLOW, SIJ_VIOLATION_ALLOWED, TRANSF_REG

class Line:
    line_count: int = 0
    line_ids = []
    all_lines: list = []
    line_ids_dist = []
    line_ids_trans = []
    def __init__(
            self,
            lines_nodes: list,
            line_id: str,
            fbus: str,
            tbus: str,
            hours: int,
            R: float,
            X: float,
            B: float,
            s_max: float,
            status: int,
            transformer: int,
            ratio: int,
            r_min: float,
            r_max: float,
            n_tap_pos: int,
            vmag_reg: bool,
            grid_type: str = "dist",
    ):

        self.lines_nodes = lines_nodes
        self.line_id = line_id
        self.fbus = fbus
        self.tbus = tbus
        self.status = status
        self.R = R
        self.X = X
        self.B = B
        self.type = "Node"
        self.r_max = r_max
        self.r_min = r_min
        self.s_max = s_max
        self.transformer = transformer
        self.ratio = ratio
        self.n_tap_pos = n_tap_pos
        self.vmag_reg = vmag_reg
        self.grid_type = grid_type
        self.hours = hours
        Line.line_count += 1
        Line.line_ids.append(line_id)
        Line.all_lines.append(self)
        if grid_type == "dist":
            Line.line_ids_dist.append(line_id)
        elif grid_type == "trans":
            Line.line_ids_trans.append(line_id)

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"Node"
            f"Resistance : {self.R} | Reactance: {self.X} | "
            f"Max Apparent Power: {[self.s_max]} "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    @classmethod
    def reset(cls):
        cls.line_count = 0
        cls.line_ids = []
        cls.all_lines = []

    @classmethod
    def get_lines_nodes(cls):
        """Return list of (i,j) tuples for all lines."""
        return [line.lines_nodes for line in cls.all_lines]

    @classmethod
    def branch_exists(cls, fnode_id, tnode_id):
        for line in cls.all_lines:
            if (line.fbus == fnode_id and line.tbus == tnode_id) or (line.fbus == tnode_id and line.tbus == fnode_id):
                return True
        return False

    def get_variables(self, model) -> None:
        if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            if not getattr(model, "flow_ij_sqr_dist", False):
                self._create_dso_variables(model)
        elif TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
            if not getattr(model, "flow_ij_sqr", False):
                self._create_tso_variables(model)
        elif DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
            if self.grid_type == "dist" and not hasattr(model, "flow_ij_sqr_dist"):
                self._create_dso_variables(model)
            elif self.grid_type == "trans" and not hasattr(model, "flow_ij_sqr"):
                self._create_tso_variables(model)

    def _create_dso_variables(self, model) -> None:
        m = model

        line_by_idx_dist = {line.line_id: line for line in Line.all_lines if line.grid_type == "dist"}

        m.R_pu_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].R)
        m.X_pu_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].X)

        def g_rule_dist(m, l):
            return m.R_pu_dist[l] / (m.R_pu_dist[l] ** 2 + m.X_pu_dist[l] ** 2)

        def b_rule_dist(m, l):
            return -m.X_pu_dist[l] / (m.R_pu_dist[l] ** 2 + m.X_pu_dist[l] ** 2)

        m.g_dist = Param(Line.line_ids_dist, initialize=g_rule_dist)
        m.b_dist = Param(Line.line_ids_dist, initialize=b_rule_dist)
        m.b_sh_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].B)
        m.is_transformer_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].transformer)
        m.ratio_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].ratio)
        m.r_min_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].r_min)
        m.r_max_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].r_max)
        m.n_tap_pos_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].n_tap_pos)
        m.rate_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].s_max)
        m.vmag_reg_dist = Param(Line.line_ids_dist, initialize=lambda m, l: line_by_idx_dist[l].vmag_reg)

        m.flow_ij_sqr_dist = Var(Line.line_ids_dist, arange(self.hours))
        m.flow_ij_sqr_down_dist = Var(Line.line_ids_dist, arange(self.hours))

        def transformer_ratio_initialize_dist(model, l, t):
            if m.is_transformer_dist[l] == 1:
                return 1.00 if (TRANSF_REG and m.vmag_reg_dist[l]) else m.ratio_dist[l]
            return 1.00

        def transformer_ratio_bounds_dist(model, l, t):
            if m.is_transformer_dist[l] == 1:
                if TRANSF_REG and m.vmag_reg_dist[l]:
                    return m.r_min_dist[l], m.r_max_dist[l]
                return m.ratio_dist[l] - EQUALITY_TOLERANCE, m.ratio_dist[l] + EQUALITY_TOLERANCE
            return 1.00 - EQUALITY_TOLERANCE, 1.00 + EQUALITY_TOLERANCE

        m.r_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeReals,
                       initialize=transformer_ratio_initialize_dist,
                       bounds=transformer_ratio_bounds_dist)
        m.r_sqr_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeReals)

        m.r_down_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeReals,
                            initialize=transformer_ratio_initialize_dist,
                            bounds=transformer_ratio_bounds_dist)
        m.r_sqr_down_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeReals)

        def transformer_tap_initialize_dist(model, l, t):
            if m.is_transformer_dist[l] == 1:
                incr_per_tap = (m.r_max_dist[l] - m.r_min_dist[l]) / m.n_tap_pos_dist[l]
                return round((m.ratio_dist[l] - m.r_min_dist[l]) / incr_per_tap)
            return 0

        def transformer_tap_bounds_dist(model, l, t):
            if m.is_transformer_dist[l] == 1:
                if TRANSF_REG and m.vmag_reg_dist[l]:
                    return 0, m.n_tap_pos_dist[l]
                incr_per_tap = (m.r_max_dist[l] - m.r_min_dist[l]) / m.n_tap_pos_dist[l]
                current_tap = round((m.ratio_dist[l] - m.r_min_dist[l]) / incr_per_tap)
                return current_tap, current_tap
            return 0, 0

        m.transf_tap_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeIntegers,
                                initialize=transformer_tap_initialize_dist,
                                bounds=transformer_tap_bounds_dist)
        m.transf_tap_down_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeIntegers,
                                     initialize=transformer_tap_initialize_dist,
                                     bounds=transformer_tap_bounds_dist)

        m.pij_dist = Var(Line.line_ids_dist, arange(self.hours), initialize=0.00)
        m.qij_dist = Var(Line.line_ids_dist, arange(self.hours), initialize=0.00)
        m.pij_down_dist = Var(Line.line_ids_dist, arange(self.hours), initialize=0.00)
        m.qij_down_dist = Var(Line.line_ids_dist, arange(self.hours), initialize=0.00)

        if SLACKS_GRID_OPERATION_BRANCH_FLOW:
            def slack_flow_bounds_dist(model, l, t):
                rating = m.rate_dist[l] / m.S_base_dist
                return 0, (SIJ_VIOLATION_ALLOWED * rating) ** 2 + EQUALITY_TOLERANCE

            m.slack_flow_ij_sqr_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                           initialize=0.0, bounds=slack_flow_bounds_dist)
            m.slack_flow_ij_sqr_down_dist = Var(Line.line_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                                initialize=0.0, bounds=slack_flow_bounds_dist)

    def _create_tso_variables(self, model) -> None:
        m = model

        line_by_idx_trans = {line.line_id: line for line in Line.all_lines if line.grid_type == "trans"}

        m.R_pu = Param(Line.line_ids_trans,
                       initialize=lambda m, l: line_by_idx_trans[l].R)
        m.X_pu = Param(Line.line_ids_trans,
                       initialize=lambda m, l: line_by_idx_trans[l].X)

        def g_rule(m, l):
            return m.R_pu[l] / (m.R_pu[l] ** 2 + m.X_pu[l] ** 2)

        def b_rule(m, l):
            return -m.X_pu[l] / (m.R_pu[l] ** 2 + m.X_pu[l] ** 2)

        m.g = Param(Line.line_ids_trans, initialize=g_rule)
        m.b = Param(Line.line_ids_trans, initialize=b_rule)
        m.b_sh = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].B)
        m.is_transformer = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].transformer)
        m.ratio = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].ratio)
        m.r_min = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].r_min)
        m.r_max = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].r_max)
        m.n_tap_pos = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].n_tap_pos)
        m.rate = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].s_max)
        m.vmag_reg = Param(Line.line_ids_trans, initialize=lambda m, l: line_by_idx_trans[l].vmag_reg)

        m.flow_ij_sqr = Var(Line.line_ids_trans, arange(self.hours))
        m.flow_ij_sqr_down = Var(Line.line_ids_trans, arange(self.hours))

        def transformer_ratio_initialize(model, l, t):
            if m.is_transformer[l] == 1:
                if TRANSF_REG and m.vmag_reg[l]:
                    return 1.00
                else:
                    return m.ratio[l]
            else:
                return 1.00

        def transformer_ratio_bounds(model, l, t):
            if m.is_transformer[l] == 1:
                if TRANSF_REG and m.vmag_reg[l]:
                    return m.r_min[l], m.r_max[l]
                else:
                    return m.ratio[l] - EQUALITY_TOLERANCE, m.ratio[l] + EQUALITY_TOLERANCE
            else:
                return 1.00 - EQUALITY_TOLERANCE, 1.00 + EQUALITY_TOLERANCE

        m.r = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeReals, initialize=transformer_ratio_initialize, bounds=transformer_ratio_bounds)
        m.r_sqr = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeReals)

        m.r_down = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeReals, initialize=transformer_ratio_initialize, bounds=transformer_ratio_bounds)
        m.r_sqr_down = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeReals)

        def transformer_tap_initialize(model, l, t):
            if m.is_transformer[l] == 1:
                incr_per_tap = (m.r_max[l] - m.r_min[l]) / m.n_tap_pos[l]
                current_tap = (m.ratio[l] - m.r_min[l]) / incr_per_tap
                return round(current_tap)
            else:
                return 0

        def transformer_tap_bounds(model, l, t):
            if m.is_transformer[l] == 1:
                if TRANSF_REG and m.vmag_reg[l]:
                    return 0, m.n_tap_pos[l]
                else:
                    incr_per_tap = (m.r_max[l] - m.r_min[l]) / m.n_tap_pos[l]
                    current_tap = round((m.ratio[l] - m.r_min[l]) / incr_per_tap)
                    return current_tap, current_tap
            else:
                return 0, 0

        m.transf_tap = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeIntegers, initialize=transformer_tap_initialize, bounds=transformer_tap_bounds)
        m.transf_tap_down = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeIntegers, initialize=transformer_tap_initialize, bounds=transformer_tap_bounds)

        m.pij = Var(Line.line_ids_trans, arange(self.hours), initialize=0.00)
        m.qij = Var(Line.line_ids_trans, arange(self.hours), initialize=0.00)

        m.pij_down = Var(Line.line_ids_trans, arange(self.hours), initialize=0.00)
        m.qij_down = Var(Line.line_ids_trans, arange(self.hours), initialize=0.00)

        if SLACKS_GRID_OPERATION_BRANCH_FLOW:
            def slack_flow_bounds(model, l, t):
                rating = (m.rate[l]/m.S_base_trans)
                return 0, (SIJ_VIOLATION_ALLOWED * rating) ** 2 + EQUALITY_TOLERANCE
            m.slack_flow_ij_sqr = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeReals, initialize=0.0,
                                      bounds=slack_flow_bounds)
            m.slack_flow_ij_sqr_down = Var(Line.line_ids_trans, arange(self.hours), domain=NonNegativeReals, initialize=0.0,
                                           bounds=slack_flow_bounds)

