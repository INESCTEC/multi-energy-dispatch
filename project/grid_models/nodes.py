import sys
import math
from typing import List
from pyomo.environ import NonNegativeReals, Reals, Var, Param, Set, Binary, sqrt, Expression, Any, value
from numpy import arange
import pandas as pd

from project.config import DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM, EQUALITY_TOLERANCE, \
    SMALL_TOLERANCE, BUS_REF, SLACKS_GRID_OPERATION_VOLTAGE, VMAG_VIOLATION_ALLOWED, SLACKS_NODE_BALANCE_ACTIVE_POWER, \
    SLACKS_NODE_BALANCE_REACTIVE_POWER, \
    NODE_BALANCE_SLACK_LIMIT


class Node:
    node_count = 0
    node_ids = []
    all_nodes = []
    node_ids_dist = []
    node_ids_trans = []

    def __init__(
            self,
            node_id: str,
            type: int,
            v_base: float,
            v_setpoint: float,
            hours: int,
            gs: float,
            bs: float,
            v_min: float,
            v_max: float,
            p_gen: list,
            q_gen: list,
            p_load: list,
            q_load: list,
            is_slack: bool = False,
            grid_type: str = "dist",
    ):
        self.node_id = node_id
        self.type = type
        self.v_base = v_base
        self.v_setpoint = v_setpoint
        self.gs = gs
        self.bs = bs
        self.v_min = v_min
        self.v_max = v_max
        self.is_slack = is_slack
        self.hours = hours
        self.p_gen = p_gen
        self.q_gen = q_gen
        self.p_load = p_load
        self.q_load = q_load
        self.grid_type = grid_type

        Node.node_count += 1
        Node.node_ids.append(node_id)
        Node.all_nodes.append(self)
        if grid_type == "dist":
            Node.node_ids_dist.append(node_id)
        elif grid_type == "trans":
            Node.node_ids_trans.append(node_id)

    @classmethod
    def reset(cls):
        cls.node_count = 0
        cls.node_ids = []
        cls.all_nodes = []

    def __repr2__(self, abbreviated: int = 1) -> str:
        return repr(
            f"Node"
            f" Slack node: {self.is_slack} | "
            f"{self.__class__.__module__}.{self.__class__.__name__} object at {hex(id(self))} with "
            f"{sys.getsizeof(self)} bits of memory"
        )

    def get_variables(self, model) -> None:
        if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            if not getattr(model, "e_e_dist", False):
                self.create_dso_variables(model)
        elif TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
            if not getattr(model, "e_e", False):
                self.create_tso_variables(model)
        elif DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
            if self.grid_type == "dist" and not hasattr(model, "e_e_dist"):
                self.create_dso_variables(model)
            elif self.grid_type == "trans" and not hasattr(model, "e_e"):
                self.create_tso_variables(model)

    def create_dso_variables(self, model) -> None:
        m = model

        # Build lookup dict: {node_id: node} from all nodes
        # Pass nodes_list in, or use a class-level registry
        nodes_lookup_dist = {n.node_id: n for n in Node.all_nodes if n.grid_type == "dist"}

        m.p_gen_dist = Param(Node.node_ids_dist, arange(self.hours),
                             initialize={(n, t): (nodes_lookup_dist[n].p_gen[t]
                                                  if nodes_lookup_dist[n].p_gen and t < len(nodes_lookup_dist[n].p_gen)
                                                  else 0)
                                         for n in Node.node_ids_dist
                                         for t in range(self.hours)})

        m.q_gen_dist = Param(Node.node_ids_dist, arange(self.hours),
                             initialize={(n, t): (nodes_lookup_dist[n].q_gen[t]
                                                  if nodes_lookup_dist[n].q_gen and t < len(nodes_lookup_dist[n].q_gen)
                                                  else 0)
                                         for n in Node.node_ids_dist
                                         for t in range(self.hours)})

        m.p_load_dist = Param(Node.node_ids_dist, arange(self.hours),
                              initialize={(n, t): (nodes_lookup_dist[n].p_load[t]
                                                   if nodes_lookup_dist[n].p_load and t < len(
                                  nodes_lookup_dist[n].p_load)
                                                   else 0)
                                          for n in Node.node_ids_dist
                                          for t in range(self.hours)})

        m.q_load_dist = Param(Node.node_ids_dist, arange(self.hours),
                              initialize={(n, t): (nodes_lookup_dist[n].q_load[t]
                                                   if nodes_lookup_dist[n].q_load and t < len(
                                  nodes_lookup_dist[n].q_load)
                                                   else 0)
                                          for n in Node.node_ids_dist
                                          for t in range(self.hours)})

        # Node parameters same for upward and downward simulations
        m.vg_dist = Param(Node.node_ids_dist,
                          initialize={n.node_id: n.v_setpoint for n in Node.all_nodes if n.grid_type == "dist"})
        m.node_type_dist = Param(Node.node_ids_dist, within=Any,
                                 initialize={n.node_id: n.type for n in Node.all_nodes if n.grid_type == "dist"})
        m.v_min_dist = Param(Node.node_ids_dist,
                             initialize={n.node_id: n.v_min for n in Node.all_nodes if n.grid_type == "dist"})
        m.v_max_dist = Param(Node.node_ids_dist,
                             initialize={n.node_id: n.v_max for n in Node.all_nodes if n.grid_type == "dist"})
        m.g_node_dist = Param(Node.node_ids_dist,
                              initialize={n.node_id: n.gs for n in Node.all_nodes if n.grid_type == "dist"})
        m.b_node_dist = Param(Node.node_ids_dist,
                              initialize={n.node_id: n.bs for n in Node.all_nodes if n.grid_type == "dist"})

        def e_initialize_dist(m, i, t):
            if m.node_type_dist[i] == BUS_REF and not m.is_transmission_dist:
                vg = m.vg_dist[i]
                return vg
            return 1

        def e_bounds_dist(m, i, t):
            if m.node_type_dist[i] == BUS_REF and not m.is_transmission_dist:
                vg = m.vg_dist[i]
                return vg - SMALL_TOLERANCE, vg + SMALL_TOLERANCE
            return -m.v_max_dist[i] - EQUALITY_TOLERANCE, m.v_max_dist[i] + EQUALITY_TOLERANCE

        m.e_dist = Var(Node.node_ids_dist, arange(self.hours), domain=Reals, initialize=e_initialize_dist,
                  bounds=e_bounds_dist)
        m.e_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=Reals, initialize=e_initialize_dist,
                       bounds=e_bounds_dist)

        def f_initialize_dist(m, i, t):
            return 0.0

        def f_bounds_dist(m, i, t):
            if m.node_type_dist[i] == BUS_REF:
                return -EQUALITY_TOLERANCE, EQUALITY_TOLERANCE
            return -m.v_max_dist[i] - EQUALITY_TOLERANCE, m.v_max_dist[i] + EQUALITY_TOLERANCE

        m.f_dist = Var(Node.node_ids_dist, arange(self.hours), domain=Reals, initialize=f_initialize_dist,
                       bounds=f_bounds_dist)
        m.f_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=Reals, initialize=f_initialize_dist,
                       bounds=f_bounds_dist)

        def voltage_slack_bounds_dist(m, i, t):
            if m.node_type_dist[i] == BUS_REF:
                return 0.00, EQUALITY_TOLERANCE
            return 0.00, VMAG_VIOLATION_ALLOWED

        if SLACKS_GRID_OPERATION_VOLTAGE:
            m.slack_e_up_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                               initialize=0.0, bounds=voltage_slack_bounds_dist)
            m.slack_e_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                 initialize=0.0, bounds=voltage_slack_bounds_dist)
            m.slack_f_up_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                               initialize=0.0, bounds=voltage_slack_bounds_dist)
            m.slack_f_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                 initialize=0.0,bounds=voltage_slack_bounds_dist)

            m.slack_e_up_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                    initialize=0.0, bounds=voltage_slack_bounds_dist)
            m.slack_e_down_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                      initialize=0.0, bounds=voltage_slack_bounds_dist)
            m.slack_f_up_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                    initialize=0.0, bounds=voltage_slack_bounds_dist)
            m.slack_f_down_down_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                      initialize=0.0, bounds=voltage_slack_bounds_dist)

        m.e_actual_dist = Var(Node.node_ids_dist, arange(self.hours), initialize=1.00)
        m.f_actual_dist = Var(Node.node_ids_dist, arange(self.hours), initialize=0.00)
        m.vmag_sqr_dist = Var(Node.node_ids_dist, arange(self.hours), initialize=1.00)

        m.e_actual_down_dist = Var(Node.node_ids_dist, arange(self.hours), initialize=1.00)
        m.f_actual_down_dist = Var(Node.node_ids_dist, arange(self.hours), initialize=0.00)
        m.vmag_sqr_down_dist = Var(Node.node_ids_dist, arange(self.hours), initialize=1.00)

        m.e_e_dist = Var(Node.node_ids_dist, Node.node_ids_dist, arange(self.hours), initialize=1.00)
        m.e_f_dist = Var(Node.node_ids_dist, Node.node_ids_dist, arange(self.hours), initialize=0.00)
        m.f_f_dist = Var(Node.node_ids_dist, Node.node_ids_dist, arange(self.hours), initialize=0.00)

        m.e_e_down_dist = Var(Node.node_ids_dist, Node.node_ids_dist, arange(self.hours), initialize=1.00)
        m.e_f_down_dist = Var(Node.node_ids_dist, Node.node_ids_dist, arange(self.hours), initialize=0.00)
        m.f_f_down_dist = Var(Node.node_ids_dist, Node.node_ids_dist, arange(self.hours), initialize=0.00)

        def node_balance_slack_bounds_dist(m, i, t):
            return 0.00, NODE_BALANCE_SLACK_LIMIT / m.S_base_dist

        if SLACKS_NODE_BALANCE_ACTIVE_POWER:
            m.slack_node_balance_p_up_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                            initialize=0.00, bounds=node_balance_slack_bounds_dist)
            m.slack_node_balance_p_down_dist = Var(Node.node_ids_dist, arange(self.hours),
                                              domain=NonNegativeReals, initialize=0.00,
                                              bounds=node_balance_slack_bounds_dist)

            m.slack_node_balance_p_up_down_dist = Var(Node.node_ids_dist, arange(self.hours),
                                                 domain=NonNegativeReals, initialize=0.00,
                                                 bounds=node_balance_slack_bounds_dist)
            m.slack_node_balance_p_down_down_dist = Var(Node.node_ids_dist, arange(self.hours),
                                                   domain=NonNegativeReals, initialize=0.00,
                                                   bounds=node_balance_slack_bounds_dist)

        if SLACKS_NODE_BALANCE_REACTIVE_POWER:
            m.slack_node_balance_q_up_dist = Var(Node.node_ids_dist, arange(self.hours), domain=NonNegativeReals,
                                            initialize=0.00, bounds=node_balance_slack_bounds_dist)
            m.slack_node_balance_q_down_dist = Var(Node.node_ids_dist, arange(self.hours),
                                              domain=NonNegativeReals, initialize=0.00,
                                              bounds=node_balance_slack_bounds_dist)

            m.slack_node_balance_q_up_down_dist = Var(Node.node_ids_dist, arange(self.hours),
                                                 domain=NonNegativeReals, initialize=0.00,
                                                 bounds=node_balance_slack_bounds_dist)
            m.slack_node_balance_q_down_down_dist = Var(Node.node_ids_dist, arange(self.hours),
                                                   domain=NonNegativeReals, initialize=0.00,
                                                   bounds=node_balance_slack_bounds_dist)

        m.pinj_node_up_dist = Var(Node.node_ids_dist, arange(self.hours))
        m.qinj_node_up_dist = Var(Node.node_ids_dist, arange(self.hours))

        m.pinj_node_down_dist = Var(Node.node_ids_dist, arange(self.hours))
        m.qinj_node_down_dist = Var(Node.node_ids_dist, arange(self.hours))

        m.pg_node_up_dist = Var(Node.node_ids_dist, arange(self.hours))
        m.qg_node_up_dist = Var(Node.node_ids_dist, arange(self.hours))

        m.pg_node_down_dist = Var(Node.node_ids_dist, arange(self.hours))
        m.qg_node_down_dist = Var(Node.node_ids_dist, arange(self.hours))

        m.pc_node_up_dist = Var(Node.node_ids_dist, arange(self.hours))
        m.qc_node_up_dist = Var(Node.node_ids_dist, arange(self.hours))

        m.pc_node_down_dist = Var(Node.node_ids_dist, arange(self.hours))
        m.qc_node_down_dist = Var(Node.node_ids_dist, arange(self.hours))

        m.total_penalty_up_dist = Var(arange(self.hours), initialize=0)
        m.total_penalty_down_dist = Var(arange(self.hours), initialize=0)

    def create_tso_variables(self, model) -> None:
        m = model
        nodes_lookup_trans = {n.node_id: n for n in Node.all_nodes if n.grid_type == "trans"}
        m.p_gen_trans = Param(Node.node_ids_trans, arange(self.hours),
                        initialize={(n, t): (nodes_lookup_trans[n].p_gen[t]
                                             if nodes_lookup_trans[n].p_gen and t < len(nodes_lookup_trans[n].p_gen)
                                             else 0)
                                    for n in Node.node_ids_trans
                                    for t in range(self.hours)})

        m.q_gen_trans = Param(Node.node_ids_trans, arange(self.hours),
                        initialize={(n, t): (nodes_lookup_trans[n].q_gen[t]
                                             if nodes_lookup_trans[n].q_gen and t < len(nodes_lookup_trans[n].q_gen)
                                             else 0)
                                    for n in Node.node_ids_trans
                                    for t in range(self.hours)})

        m.p_load_trans = Param(Node.node_ids_trans, arange(self.hours),
                         initialize={(n, t): (nodes_lookup_trans[n].p_load[t]
                                              if nodes_lookup_trans[n].p_load and t < len(nodes_lookup_trans[n].p_load)
                                              else 0)
                                     for n in Node.node_ids_trans
                                     for t in range(self.hours)})

        m.q_load_trans = Param(Node.node_ids_trans, arange(self.hours),
                         initialize={(n, t): (nodes_lookup_trans[n].q_load[t]
                                              if nodes_lookup_trans[n].q_load and t < len(nodes_lookup_trans[n].q_load)
                                              else 0)
                                     for n in Node.node_ids_trans
                                     for t in range(self.hours)})

        # Node parameters same for upward and downward simulations
        m.vg = Param(Node.node_ids_trans,
                     initialize={n.node_id: n.v_setpoint for n in Node.all_nodes if n.grid_type == "trans"})
        m.node_type = Param(Node.node_ids_trans,
                            initialize={n.node_id: n.type for n in Node.all_nodes if n.grid_type == "trans"})
        m.v_min = Param(Node.node_ids_trans,
                        initialize={n.node_id: n.v_min for n in Node.all_nodes if n.grid_type == "trans"})
        m.v_max = Param(Node.node_ids_trans,
                        initialize={n.node_id: n.v_max for n in Node.all_nodes if n.grid_type == "trans"})
        m.g_node = Param(Node.node_ids_trans,
                         initialize={n.node_id: n.gs for n in Node.all_nodes if n.grid_type == "trans"})
        m.b_node = Param(Node.node_ids_trans,
                         initialize={n.node_id: n.bs for n in Node.all_nodes if n.grid_type == "trans"})

        def e_initialize(m, i, t):
            if m.node_type[i] == BUS_REF and not m.is_transmission_trans:
                vg = m.vg[i]
                return vg
            return 1

        def e_bounds(m, i, t):
            if m.node_type[i] == BUS_REF and not m.is_transmission_trans:
                vg = m.vg[i]
                return vg - SMALL_TOLERANCE, vg + SMALL_TOLERANCE
            return -m.v_max[i] - EQUALITY_TOLERANCE, m.v_max[i] + EQUALITY_TOLERANCE

        m.e = Var(Node.node_ids_trans, arange(self.hours), domain=Reals, initialize=e_initialize,
                  bounds=e_bounds)
        m.e_down = Var(Node.node_ids_trans, arange(self.hours), domain=Reals, initialize=e_initialize,
                       bounds=e_bounds)

        def f_initialize(m, i, t):
            return 0.0

        def f_bounds(m, i, t):
            if m.node_type[i] == BUS_REF:
                return -EQUALITY_TOLERANCE, EQUALITY_TOLERANCE
            return -m.v_max[i] - EQUALITY_TOLERANCE, m.v_max[i] + EQUALITY_TOLERANCE

        m.f = Var(Node.node_ids_trans, arange(self.hours), domain=Reals, initialize=f_initialize,
                  bounds=f_bounds)
        m.f_down = Var(Node.node_ids_trans, arange(self.hours), domain=Reals, initialize=f_initialize,
                       bounds=f_bounds)

        def voltage_slack_bounds(m, i, t):
            if m.node_type[i] == BUS_REF:
                return 0.00, EQUALITY_TOLERANCE
            return 0.00, VMAG_VIOLATION_ALLOWED

        if SLACKS_GRID_OPERATION_VOLTAGE:
            m.slack_e_up = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                               initialize=0.0, bounds=voltage_slack_bounds)
            m.slack_e_down = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                 initialize=0.0, bounds=voltage_slack_bounds)
            m.slack_f_up = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                               initialize=0.0, bounds=voltage_slack_bounds)
            m.slack_f_down = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                 initialize=0.0, bounds=voltage_slack_bounds)

            m.slack_e_up_down = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                    initialize=0.0, bounds=voltage_slack_bounds)
            m.slack_e_down_down = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                      initialize=0.0, bounds=voltage_slack_bounds)
            m.slack_f_up_down = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                    initialize=0.0, bounds=voltage_slack_bounds)
            m.slack_f_down_down = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                      initialize=0.0, bounds=voltage_slack_bounds)

        m.e_actual = Var(Node.node_ids_trans, arange(self.hours), initialize=1.00)
        m.f_actual = Var(Node.node_ids_trans, arange(self.hours), initialize=0.00)
        m.vmag_sqr = Var(Node.node_ids_trans, arange(self.hours), initialize=1.00)

        m.e_actual_down = Var(Node.node_ids_trans, arange(self.hours), initialize=1.00)
        m.f_actual_down = Var(Node.node_ids_trans, arange(self.hours), initialize=0.00)
        m.vmag_sqr_down = Var(Node.node_ids_trans, arange(self.hours), initialize=1.00)

        m.e_e = Var(Node.node_ids_trans, Node.node_ids_trans, arange(self.hours), initialize=1.00)
        m.e_f = Var(Node.node_ids_trans, Node.node_ids_trans, arange(self.hours), initialize=0.00)
        m.f_f = Var(Node.node_ids_trans, Node.node_ids_trans, arange(self.hours), initialize=0.00)

        m.e_e_down = Var(Node.node_ids_trans, Node.node_ids_trans, arange(self.hours), initialize=1.00)
        m.e_f_down = Var(Node.node_ids_trans, Node.node_ids_trans, arange(self.hours), initialize=0.00)
        m.f_f_down = Var(Node.node_ids_trans, Node.node_ids_trans, arange(self.hours), initialize=0.00)

        def node_balance_slack_bounds(m, i, t):
            return 0.00, NODE_BALANCE_SLACK_LIMIT / m.S_base_trans

        if SLACKS_NODE_BALANCE_ACTIVE_POWER:
            m.slack_node_balance_p_up = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                            initialize=0.00, bounds=node_balance_slack_bounds)
            m.slack_node_balance_p_down = Var(Node.node_ids_trans, arange(self.hours),
                                              domain=NonNegativeReals, initialize=0.00,
                                              bounds=node_balance_slack_bounds)

            m.slack_node_balance_p_up_down = Var(Node.node_ids_trans, arange(self.hours),
                                                 domain=NonNegativeReals, initialize=0.00,
                                                 bounds=node_balance_slack_bounds)
            m.slack_node_balance_p_down_down = Var(Node.node_ids_trans, arange(self.hours),
                                                   domain=NonNegativeReals, initialize=0.00,
                                                   bounds=node_balance_slack_bounds)

        if SLACKS_NODE_BALANCE_REACTIVE_POWER:
            m.slack_node_balance_q_up = Var(Node.node_ids_trans, arange(self.hours), domain=NonNegativeReals,
                                            initialize=0.00,bounds=node_balance_slack_bounds)
            m.slack_node_balance_q_down = Var(Node.node_ids_trans, arange(self.hours),
                                              domain=NonNegativeReals, initialize=0.00,
                                              bounds=node_balance_slack_bounds)

            m.slack_node_balance_q_up_down = Var(Node.node_ids_trans, arange(self.hours),
                                                 domain=NonNegativeReals, initialize=0.00,
                                                 bounds=node_balance_slack_bounds)
            m.slack_node_balance_q_down_down = Var(Node.node_ids_trans, arange(self.hours),
                                                   domain=NonNegativeReals, initialize=0.00,
                                                   bounds=node_balance_slack_bounds)

        m.pinj_node_up = Var(Node.node_ids_trans, arange(self.hours))
        m.qinj_node_up = Var(Node.node_ids_trans, arange(self.hours))

        m.pinj_node_down = Var(Node.node_ids_trans, arange(self.hours))
        m.qinj_node_down = Var(Node.node_ids_trans, arange(self.hours))

        m.pg_node_up = Var(Node.node_ids_trans, arange(self.hours))
        m.qg_node_up = Var(Node.node_ids_trans, arange(self.hours))
        m.pg_node_down = Var(Node.node_ids_trans, arange(self.hours))
        m.qg_node_down = Var(Node.node_ids_trans, arange(self.hours))
        m.pc_node_up = Var(Node.node_ids_trans, arange(self.hours))
        m.qc_node_up = Var(Node.node_ids_trans, arange(self.hours))
        m.pc_node_down = Var(Node.node_ids_trans, arange(self.hours))
        m.qc_node_down = Var(Node.node_ids_trans, arange(self.hours))
        m.total_penalty_up = Var(arange(self.hours), initialize=0)
        m.total_penalty_down = Var(arange(self.hours), initialize=0)
