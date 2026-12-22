import pandas as pd

from typing import Optional

from pyomo.environ import ConcreteModel, NonNegativeReals, Reals,  Binary, value, inequality
from project.grid_models.nodes import Node
from project.grid_models.lines import Line

from project.config import SLACKS_GRID_OPERATION_VOLTAGE, BUS_PV, ENFORCE_VG, SMALL_TOLERANCE, \
    TRANSF_REG, BRANCH_LIMIT_MIXED, BRANCH_LIMIT_APPARENT_POWER, BRANCH_LIMIT_CURRENT_LONGITUDINAL, \
    BRANCH_LIMIT_CURRENT, \
    SLACKS_NODE_BALANCE_ACTIVE_POWER, BRANCH_LIMIT_TYPE, SLACKS_NODE_BALANCE_REACTIVE_POWER, BRANCH_UNKNOWN_RATING, \
    SLACKS_GRID_OPERATION_BRANCH_FLOW, EQUALITY_TOLERANCE, PENALTY_VOLTAGE, PENALTY_NODE_BALANCE, \
    PENALTY_BRANCH_POWER_FLOW, CENTRALIZED_POWERFLOW


class DownPowerflowTransmission:
    """
            Adds powerflow constraints for downward reserve activation

            This class is responsible for:
            - Ensuring grid constraints are respected in each time segment

            Args:
                bidding_time (int): Time horizon length (e.g., 24 for daily).
                resources (list): List of all model resource objects.
                nodes (list): List of all model nodes objects.
                lines (list): List of all model lines objects.
                grid (list): List of all model grid objects.
            """

    def __init__(self, bidding_time: int, resources: list, nodes: list, lines: list, grid: list,
                 resource_nodes: Optional[list] = None) -> None:
        self.bidding_time = bidding_time
        self.resources = resources
        self.nodes = nodes
        self.lines = lines
        self.grid = grid
        self.resource_nodes = resource_nodes

    def create_constraints(self, model: ConcreteModel) -> None:
        """Defines the bidding variables and constraints in the optimization model."""

        # Node power and lines power limits
        self.create_constraint_vmag_sqr_def_down(model)
        self.create_constraint_e_actual_def_down(model)
        self.create_constraint_f_actual_def_down(model)
        self.create_constraint_voltage_magnitude_cons_down(model)
        self.create_constraint_e_e_def_down(model)
        self.create_constraint_e_f_def_down(model)
        self.create_constraint_f_f_def_down(model)
        self.create_constraint_r_sqr_def_down(model)
        if TRANSF_REG:
            self.create_constraint_transformer_tap_def_down(model)
        if BRANCH_LIMIT_TYPE == BRANCH_LIMIT_APPARENT_POWER or BRANCH_LIMIT_TYPE == BRANCH_LIMIT_APPARENT_POWER:
            self.create_constraint_pij_def_down(model)
            self.create_constraint_qij_def_down(model)
        self.create_constraint_node_p_inj_down(model)
        self.create_constraint_node_q_inj_down(model)
        # self.create_constraint_node_p_gen_down(model)
        # self.create_constraint_node_q_gen_down(model)
        # self.create_constraint_node_p_load_down(model)
        # self.create_constraint_node_q_load_down(model)
        self.create_constraint_node_balance_p_down(model)
        self.create_constraint_node_balance_q_down(model)
        self.create_constraint_branch_flow_squared_down(model)
        self.create_constraint_branch_flow_limit_down(model)
        self.create_constraint_slack_penalties_down(model)

    # VOLTAGE CONSTRAINTS
    def create_constraint_vmag_sqr_def_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                m.c1.add(m.vmag_sqr_down[n, t] == m.e_actual_down[n, t] ** 2 + m.f_actual_down[n, t] ** 2)

    def create_constraint_e_actual_def_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                e_val = m.e_down[n, t]
                if SLACKS_GRID_OPERATION_VOLTAGE:
                    e_val += m.slack_e_up_down[n, t] - m.slack_e_down_down[n, t]
                m.c1.add(m.e_actual_down[n, t] == e_val)

    def create_constraint_f_actual_def_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                f_val = m.f_down[n, t]
                if SLACKS_GRID_OPERATION_VOLTAGE:
                    f_val += m.slack_f_up_down[n, t] - m.slack_f_down_down[n, t]
                m.c1.add(m.f_actual_down[n, t] == f_val)

    def create_constraint_voltage_magnitude_cons_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                vmag_sqr = m.e_down[n, t] ** 2 + m.f_down[n, t] ** 2
                if value(m.node_type[n]) == BUS_PV and ENFORCE_VG:
                    m.c1.add(inequality(-SMALL_TOLERANCE, vmag_sqr - m.vg[n] ** 2, SMALL_TOLERANCE))
                else:
                    m.c1.add(inequality(m.v_min[n] ** 2, vmag_sqr, m.v_max[n] ** 2))

    def create_constraint_e_e_def_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for fnode in self.nodes:
                for tnode in self.nodes:
                    fn = fnode.node_id
                    tn = tnode.node_id
                    if fn == tn:
                        continue
                    if Line.branch_exists(fn, tn):
                        m.c1.add(m.e_e_down[fn, tn, t] == m.e_actual_down[fn, t] * m.e_actual_down[tn, t] )

    def create_constraint_e_f_def_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for fnode in self.nodes:
                for tnode in self.nodes:
                    fn = fnode.node_id
                    tn = tnode.node_id
                    if fn == tn:
                        continue
                    if Line.branch_exists(fn, tn):
                        m.c1.add(m.e_f_down[fn, tn, t] == m.e_actual_down[fn, t] * m.f_actual_down[tn, t])

    def create_constraint_f_f_def_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for fnode in self.nodes:
                for tnode in self.nodes:
                    fn = fnode.node_id
                    tn = tnode.node_id
                    if fn == tn:
                        continue
                    if Line.branch_exists(fn, tn):
                        m.c1.add(m.f_f_down[fn, tn, t] == m.f_actual_down[fn, t] * m.f_actual_down[tn, t])

    # TRANSFORMER CONSTRAINTS
    def create_constraint_r_sqr_def_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for line in self.lines:
                l = line.line_id
                if value(m.is_transformer[l]) == 1:
                    m.c1.add(m.r_sqr_down[l, t] == m.r_down[l, t] ** 2)

    def create_constraint_transformer_tap_def_down(self, model: ConcreteModel) -> None:
            m = model
            for t in range(self.bidding_time):
                for line in self.lines:
                    l = line.line_id
                    if value(m.is_transformer[l]) == 1:
                        incr_per_tap = (m.r_max[l] - m.r_min[l]) / m.n_tap_pos[l]
                        if TRANSF_REG and m.vmag_reg[l]:
                            m.c1.add(m.r_down[l, t] == m.r_min[l] + m.transf_tap_down[l, t] * incr_per_tap)

    # BRANCH POWER FLOWS CONSTRAINTS
    def create_constraint_pij_def_down(self, model: ConcreteModel) -> None:
            m = model
            for t in range(self.bidding_time):
                for line in self.lines:
                    l = line.line_id
                    if BRANCH_LIMIT_TYPE == BRANCH_LIMIT_APPARENT_POWER or (BRANCH_LIMIT_TYPE == BRANCH_LIMIT_MIXED and value(m.is_transformer[l]) == 1):
                        fnode_idx = line.fbus
                        tnode_idx = line.tbus
                        vi_sqr = m.vmag_sqr_down[fnode_idx, t]
                        ei_ej = m.e_e_down[fnode_idx, tnode_idx, t]
                        fi_fj = m.f_f_down[fnode_idx, tnode_idx, t]
                        ei_fj = m.e_f_down[fnode_idx, tnode_idx, t]
                        ej_fi = m.e_f_down[tnode_idx, fnode_idx, t]
                        rij = m.r_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0
                        rij_sqr = m.r_sqr_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0

                        # Real power flow from i to j
                        pij = m.g[l] * vi_sqr * rij_sqr
                        pij -= m.g[l] * (ei_ej + fi_fj) * rij
                        pij -= m.b[l] * (ej_fi - ei_fj) * rij

                        m.c1.add(m.pij_down[l, t] == pij)

    def create_constraint_qij_def_down(self, model: ConcreteModel) -> None:
            m = model
            for t in range(self.bidding_time):
                for line in self.lines:
                    l = line.line_id
                    if BRANCH_LIMIT_TYPE == BRANCH_LIMIT_APPARENT_POWER or (
                            BRANCH_LIMIT_TYPE == BRANCH_LIMIT_MIXED and value(m.is_transformer[l]) == 1):
                        fnode_idx = line.fbus
                        tnode_idx = line.tbus
                        vi_sqr = m.vmag_sqr_down[fnode_idx, t]
                        ei_ej = m.e_e_down[fnode_idx, tnode_idx, t]
                        fi_fj = m.f_f_down[fnode_idx, tnode_idx, t]
                        ei_fj = m.e_f_down[fnode_idx, tnode_idx, t]
                        ej_fi = m.e_f_down[tnode_idx, fnode_idx, t]
                        rij = m.r_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0
                        rij_sqr = m.r_sqr_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0

                        # Real power flow from i to j
                        qij = -(m.b[l] + m.b_sh[l]) * vi_sqr * rij_sqr
                        qij += m.b[l] * (ei_ej + fi_fj) * rij
                        qij -= m.g[l] * (ej_fi - ei_fj) * rij

                        m.c1.add(m.qij_down[l, t] == qij)

    # Node Balance constraints
    def create_constraint_node_p_inj_down(self, model: ConcreteModel) -> None:
        m = model
        for node in self.nodes:
            n = node.node_id
            for t in range(self.bidding_time):
                if CENTRALIZED_POWERFLOW:
                    node_p_gen = 0
                    node_downward = 0
                    node_p_load = 0
                    for resource in self.resources:
                        if resource.resource_node == n:
                            node_p_gen += resource.get_electricity_output_generator(model, t)
                            node_downward += resource.get_downward_reserve_output(model, t)
                            node_p_load += resource.get_electricity_output_load(model, t)

                    # Net injection = generation - downward reserve - load
                    net_injection = node_p_gen + node_downward - node_p_load

                    m.c1.add(
                        m.pinj_node_down[n, t] == (
                                net_injection + m.p_gen_trans[n, t] - m.p_load_trans[n, t]) / m.S_base_trans
                    )

    def create_constraint_node_p_gen_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                node_p = 0
                node_downward = 0
                for resource in self.resources:
                    if resource.resource_node == n:  # match node_id
                        node_p += resource.get_electricity_output_generator(model, t)
                        node_downward += resource.get_downward_reserve_output(model, t)
                # add constraint for this specific node at this time step
                m.c1.add(m.pg_node_down[n, t] == (node_p + node_downward + m.p_gen_trans[n, t]) / m.S_base_trans)

    def create_constraint_node_p_load_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                node_p = 0
                for resource in self.resources:
                    if resource.resource_node == n:  # match node_id
                        node_p += resource.get_electricity_output_load(model, t)
                # add constraint for this specific node at this time step
                m.c1.add(m.pc_node_down[n, t] == (node_p + m.p_load_trans[n, t])  / m.S_base_trans)

    def create_constraint_node_q_inj_down(self, model: ConcreteModel) -> None:
        m = model
        for node in self.nodes:
            n = node.node_id
            for t in range(self.bidding_time):
                if CENTRALIZED_POWERFLOW:
                    node_q_gen = 0
                    node_q_load = 0
                    for resource in self.resources:
                        if resource.resource_node == n:
                            node_q_gen += resource.get_reactive_output_generator(model, t)
                            node_q_load += resource.get_reactive_output_load(model, t)

                    # Net reactive injection = reactive generation - reactive load
                    net_q_injection = node_q_gen - node_q_load

                    m.c1.add(
                        m.qinj_node_down[n, t] == (
                                net_q_injection + m.q_gen_trans[n, t] - m.q_load_trans[n, t]) / m.S_base_trans
                    )


    def create_constraint_node_q_gen_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                node_q = 0
                node_downward = 0
                for resource in self.resources:
                    if resource.resource_node == n:  # match node_id
                        node_q += resource.get_reactive_output_generator(model, t)
                        node_downward += resource.get_downward_reserve_output(model, t)
                # add constraint for this specific node at this time step
                m.c1.add(m.qg_node_down[n, t] == (node_q + m.q_gen_trans[n, t]) / m.S_base_trans)

    def create_constraint_node_q_load_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                node_q = 0
                for resource in self.resources:
                    if resource.resource_node == n:  # match node_id
                        node_q += resource.get_reactive_output_load(model, t)
                # add constraint for this specific node at this time step
                m.c1.add(m.qc_node_down[n, t] == (node_q + m.q_load_trans[n, t])  / m.S_base_trans)

    def create_constraint_node_balance_p_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                Pinj = m.pinj_node_down[n, t]
                Pd = m.pc_node_down[n, t]
                Pg = m.pg_node_down[n, t]
                Pi = m.g_node[n] * m.vmag_sqr_down[n, t]
                for line in self.lines:
                    l = line.line_id
                    if line.status == 0:
                        continue
                    if line.fbus != n and line.tbus != n:
                        continue
                    if line.fbus == n:
                        fnode_idx = line.fbus
                        tnode_idx = line.tbus
                    else:
                        fnode_idx = line.tbus
                        tnode_idx = line.fbus

                    rij = m.r_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0
                    rij_sqr = m.r_sqr_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0

                    vmag_sqr = m.vmag_sqr_down[fnode_idx, t]
                    ei_ej = m.e_e_down[fnode_idx, tnode_idx, t]
                    ei_fj = m.e_f_down[fnode_idx, tnode_idx, t]
                    ej_fi = m.e_f_down[tnode_idx, fnode_idx, t]
                    fi_fj = m.f_f_down[fnode_idx, tnode_idx, t]

                    if line.fbus == n:
                        Pi += m.g[l] * vmag_sqr * rij_sqr
                    else:
                        Pi += m.g[l] * vmag_sqr
                    Pi -= rij * (m.g[l] * (ei_ej + fi_fj) + m.b[l] * (ej_fi - ei_fj))
                if SLACKS_NODE_BALANCE_ACTIVE_POWER:
                    # m.c1.add(Pg == Pd + Pi + (m.slack_node_balance_p_up_down[n, t] - m.slack_node_balance_p_down_down[n, t]))
                    m.c1.add(Pinj == Pi + (m.slack_node_balance_p_up_down[n, t] - m.slack_node_balance_p_down_down[n, t]))

                else:
                    # m.c1.add(Pg == Pd + Pi)
                    m.c1.add(Pinj == Pi)

    def create_constraint_node_balance_q_down(self, model: ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for node in self.nodes:
                n = node.node_id
                Qinj = m.qinj_node_down[n, t]
                Qd = m.qc_node_down[n, t]
                Qg = m.qg_node_down[n, t]
                Qi = -m.b_node[n] * m.vmag_sqr_down[n, t]
                for line in self.lines:
                    l = line.line_id
                    if line.status == 0:
                        continue
                    if line.fbus != n and line.tbus != n:
                        continue
                    if line.fbus == n:
                        fnode_idx = line.fbus
                        tnode_idx = line.tbus
                    else:
                        fnode_idx = line.tbus
                        tnode_idx = line.fbus

                    rij = m.r_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0
                    rij_sqr = m.r_sqr_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0

                    vi_sqr = m.vmag_sqr_down[fnode_idx, t]
                    ei_ej = m.e_e_down[fnode_idx, tnode_idx, t]
                    ei_fj = m.e_f_down[fnode_idx, tnode_idx, t]
                    ej_fi = m.e_f_down[tnode_idx, fnode_idx, t]
                    fi_fj = m.f_f_down[fnode_idx, tnode_idx, t]

                    if line.fbus == n:
                        Qi -= (m.b[l] + 0.5 * m.b_sh[l]) * vi_sqr * rij_sqr
                        Qi += rij * (m.b[l] * (ei_ej + fi_fj) - m.g[l] * (ej_fi - ei_fj))
                    else:
                        Qi -= (m.b[l] + 0.5 * m.b_sh[l]) * vi_sqr
                        Qi += rij * (m.b[l] * (ei_ej + fi_fj) - m.g[l] * (ej_fi - ei_fj))
                if SLACKS_NODE_BALANCE_REACTIVE_POWER:
                    #m.c1.add(Qg == Qd + Qi + (m.slack_node_balance_q_up_down[n, t] - m.slack_node_balance_q_down_down[n, t]))
                    m.c1.add(Qinj == Qi + (m.slack_node_balance_q_up_down[n, t] - m.slack_node_balance_q_down_down[n, t]))

                else:
                    #m.c1.add(Qg == Qd + Qi)
                    m.c1.add(Qinj == Qi)

    def create_constraint_branch_flow_squared_down(self, model: ConcreteModel) -> None:
            m = model
            for t in range(self.bidding_time):
                for line in self.lines:
                    l = line.line_id
                    if line.status == 0:
                        continue
                    fnode_idx = line.fbus
                    tnode_idx = line.tbus

                    ei = m.e_actual_down[fnode_idx, t]
                    fi = m.f_actual_down[fnode_idx, t]
                    ej = m.e_actual_down[tnode_idx, t]
                    fj = m.f_actual_down[tnode_idx, t]

                    if BRANCH_LIMIT_TYPE == BRANCH_LIMIT_CURRENT_LONGITUDINAL:
                        current_simp_squared = (m.g[l] ** 2 + m.b[l] ** 2) * ((ei - ej) ** 2 + (fi - fj) ** 2)
                        m.c1.add(m.flow_ij_sqr_down[l, t] == current_simp_squared)
                    elif BRANCH_LIMIT_TYPE == BRANCH_LIMIT_CURRENT or (BRANCH_LIMIT_TYPE == BRANCH_LIMIT_MIXED and value(m.is_transformer[l]) == 0):
                        rij = m.r_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0
                        rij_sqr = m.r_sqr_down[l, t] if value(m.is_transformer[l]) == 1 else 1.0
                        vi_sqr = m.vmag_sqr_down[fnode_idx, t]
                        vj_sqr = m.vmag_sqr_down[tnode_idx, t]
                        ei_ej = m.e_e_down[fnode_idx, tnode_idx, t]
                        fi_fj = m.f_f_down[fnode_idx, tnode_idx, t]

                        current_squared = (m.g[l] ** 2 + m.b[l] ** 2) * (vi_sqr + rij_sqr * vj_sqr - 2 * rij * (ei_ej + fi_fj))
                        m.c_branch_flow_squared_down.add(m.flow_ij_sqr_down[l, t] == current_squared)

                    elif BRANCH_LIMIT_TYPE == BRANCH_LIMIT_APPARENT_POWER or (BRANCH_LIMIT_TYPE == BRANCH_LIMIT_MIXED and value(m.is_transformer[l]) == 1):
                        sij_sqr = m.pij_down[l, t] ** 2 + m.qij_down[l, t] ** 2
                        m.c_branch_flow_squared_down.add(m.flow_ij_sqr_down[l, t] == sij_sqr)

    def create_constraint_branch_flow_limit_down(self, model:  ConcreteModel) -> None:
        m = model
        for t in range(self.bidding_time):
            for line in self.lines:
                l = line.line_id
                if line.status == 0:
                    continue
                if value(m.rate[l]) == 0:
                    rating = BRANCH_UNKNOWN_RATING
                else:
                    rating = value(m.rate[l]) / value(m.S_base_trans)
                if SLACKS_GRID_OPERATION_BRANCH_FLOW:
                    m.c1.add(m.flow_ij_sqr_down[l, t] <= rating ** 2 + m.slack_flow_ij_sqr_down[l, t])
                else:
                    m.c1.add(m.flow_ij_sqr_down[l, t] <= rating ** 2 + EQUALITY_TOLERANCE)

    def create_constraint_slack_penalties_down(self, model: ConcreteModel) -> None:
        m = model
        base = m.S_base_trans
        for t in range(self.bidding_time):
            total = 0
            for node in self.nodes:
                n = node.node_id
                if SLACKS_GRID_OPERATION_VOLTAGE:
                    total += PENALTY_VOLTAGE * (m.slack_e_up_down[n, t] + m.slack_e_down_down[n, t])
                    total += PENALTY_VOLTAGE * (m.slack_f_up_down[n, t] + m.slack_f_down_down[n, t])
                if SLACKS_NODE_BALANCE_ACTIVE_POWER:
                    total += base * PENALTY_NODE_BALANCE * (m.slack_node_balance_p_up_down[n, t] + m.slack_node_balance_p_down_down[n, t])
                if SLACKS_NODE_BALANCE_REACTIVE_POWER:
                    total += base * PENALTY_NODE_BALANCE * (m.slack_node_balance_q_up_down[n, t] + m.slack_node_balance_q_down_down[n, t])

            for line in self.lines:
                l = line.line_id
                if SLACKS_GRID_OPERATION_BRANCH_FLOW:
                    total += base * PENALTY_BRANCH_POWER_FLOW * (m.slack_flow_ij_sqr_down[l, t])

            m.c1.add(m.total_penalty_down[t] == total)
