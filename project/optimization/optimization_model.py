import time
from abc import ABC
from typing import Optional, List, Dict, Any, Tuple

from pyomo.environ import (
    ConcreteModel,
    ConstraintList,
    Constraint,
    Objective,
    SolverFactory,
    SolverStatus,
    TerminationCondition,
    minimize,
    Var,
    Suffix,
    value
)
from project.helper.helper import log_and_print
from project.helper.exceptions import OptimizationError

from project.config import TRANSMISSION_SYSTEM, DISTRIBUTION_SYSTEM, ENFORCE_DISCRETE, \
    TRANSF_REG, POWERFLOW

# Terminations accepted as a solved model (ipopt and other local NLP solvers may report
# locallyOptimal instead of optimal).
SUCCESS_TERMINATIONS = (TerminationCondition.optimal, TerminationCondition.locallyOptimal)

# Options are solver-specific: these are Ipopt's, and are passed only when SOLVER = "ipopt".
# Other solvers (HiGHS, the default) get no options and keep their own defaults. HiGHS rejects
# unknown names such as "tol" (with solver output on it prints 'Option "tol" is unknown').
IPOPT_OPTIONS = {
    'tol': 1e-3,
    'constr_viol_tol': 1e-3,
    'acceptable_tol': 1e-3,
    'mu_strategy': 'adaptive',
}
# Ipopt warm start from the previous solution's bound multipliers (ENFORCE_DISCRETE only)
IPOPT_WARM_START_OPTIONS = {
    'warm_start_init_point': 'yes',
    'warm_start_bound_push': 1e-9,
    'warm_start_bound_frac': 1e-9,
    'warm_start_slack_bound_frac': 1e-9,
    'warm_start_slack_bound_push': 1e-9,
    'warm_start_mult_bound_push': 1e-9,
}


def solver_options(solver_name: str, warm_start: bool = False) -> dict:
    """
    The options to set on SolverFactory(solver_name): Ipopt's tolerances (and, with warm_start,
    its warm start options) for "ipopt"; nothing for any other solver.
    """
    if solver_name.strip().lower() != "ipopt":
        return {}
    return {**IPOPT_OPTIONS, **(IPOPT_WARM_START_OPTIONS if warm_start else {})}


class OptimizationModel(ABC):
    """
    Encapsulates the complete Pyomo optimization model lifecycle.

    This class:
    - Initializes a Pyomo ConcreteModel and shared constraint list.
    - Adds resource-specific variables and constraints.
    - Integrates bidding and energy balance components.
    - Solves the model using a specified solver.

    Args:
        resources (list): List of resource objects with Pyomo hooks (`get_variables`, `get_constraints`).
        nodes (list): List of node objects with Pyomo hooks (`get_variables`, `get_constraints`).
        lines (list): List of line objects with Pyomo hooks (`get_variables`, `get_constraints`).
        grid (list): List of grid objects with Pyomo hooks (`get_variables`, `get_constraints`).
        prices (dict): Dictionary of time-indexed market prices.
        bidding (Bidding): Bidding logic handler (adds bidding variables, constraints, objective).
        energy_balance (EnergyBalance): Energy balancing logic (adds multi-energy carrier constraints).
        up_powerflow (UpPowerflow): Powerflow logic for upward reserve (adds grid constraints).
        down_powerflow(DownPowerflow): Powerflow logic for downward reserve (adds grid constraints).
        bidding_time (int): Time horizon of the problem (number of time steps).
        system_reserves_participation (int): 1 if reserves markets are considered, else 0.
        solver (str): Name of the Pyomo-compatible solver to use (e.g., "cplex", "glpk").
    """

    def __init__(self,
                 resources: Optional[List[Any]] = None,
                 nodes_dist: Optional[List[Any]] = None,
                 grid_dist: Optional[List[Any]] = None,
                 lines_dist: Optional[List[Any]] = None,
                 nodes_trans: Optional[List[Any]] = None,
                 grid_trans: Optional[List[Any]] = None,
                 lines_trans: Optional[List[Any]] = None,
                 prices: Optional[Dict[str, List[float]]] = None,
                 bidding: Optional[Any] = None,
                 energy_balance: Optional[Any] = None,
                 up_powerflow: Optional[Any] = None,
                 down_powerflow: Optional[Any] = None,
                 bidding_time: int = 24,
                 system_reserves_participation: int = 0,
                 solver: str = "cplex"):
        self.model = ConcreteModel()
        # Count active variables

        self.model.c1 = ConstraintList()
        self.model.c_vmag_sqr_def = ConstraintList()
        self.model.c_e_actual_def = ConstraintList()
        self.model.c_f_actual_def = ConstraintList()
        self.model.c_voltage_magnitude_cons = ConstraintList()
        self.model.c_e_e_def = ConstraintList()
        self.model.c_e_f_def = ConstraintList()
        self.model.c_f_f_def = ConstraintList()
        self.model.c_r_sqr_def = ConstraintList()
        self.model.c_transformer_tap_def = ConstraintList()
        self.model.c_pij_def = ConstraintList()
        self.model.c_qij_def = ConstraintList()
        # self.model.c_node_p_gen = ConstraintList()
        # self.model.c_node_q_gen = ConstraintList()
        # self.model.c_node_p_load = ConstraintList()
        # self.model.c_node_q_load = ConstraintList()
        self.model.c_node_balance_p = ConstraintList()
        self.model.c_node_balance_q = ConstraintList()
        self.model.c_branch_flow_squared = ConstraintList()
        self.model.c_branch_flow_squared_down = ConstraintList()
        self.model.c_branch_flow_limit = ConstraintList()
        self.model.c_slack_penalties = ConstraintList()

        self.nodes_dist = nodes_dist
        self.lines_dist = lines_dist
        self.grid_dist = grid_dist
        self.nodes_trans = nodes_trans
        self.lines_trans = lines_trans
        self.grid_trans = grid_trans
        self.resources = resources
        self.prices = prices
        self.bidding = bidding
        self.energy_balance = energy_balance
        self.up_powerflow = up_powerflow
        self.down_powerflow = down_powerflow
        self.bidding_time = bidding_time
        self.system_reserves_participation = system_reserves_participation
        self.solver = solver

    def _print_model_summary(self) -> None:
        from pyomo.environ import Var, Param, Constraint, Expression
        print("\n========== MODEL SUMMARY ==========")

        print("\n--- VARIABLES ---")
        for v in self.model.component_objects(Var, active=True):
            print(f"  {v.name}: {len(list(v))} indices")

        print("\n--- PARAMETERS ---")
        for p in self.model.component_objects(Param, active=True):
            print(f"  {p.name}: {len(list(p))} indices")

        print("\n--- CONSTRAINTS ---")
        total = 0
        for c in self.model.component_objects(Constraint, active=True):
            count = len(list(c))
            total += count
            print(f"  {c.name}: {count} constraints")
        print(f"  TOTAL: {total}")

        print("\n--- EXPRESSIONS ---")
        for e in self.model.component_objects(Expression, active=True):
            print(f"  {e.name}: {len(list(e))} indices")

        print("====================================\n")

    def _print_constraint_expressions(self) -> None:
        from pyomo.environ import Constraint

        print("\n========== CONSTRAINT EXPRESSIONS ==========")
        for c in self.model.component_objects(Constraint, active=True):
            print(f"\n--- {c.name} ---")
            for idx in list(c.keys())[:3]:  # print first 3 indices only
                print(f"  [{idx}]: {c[idx].expr}")
        print("============================================\n")

    def _print_variable_bounds(self) -> None:
        from pyomo.environ import Var

        print("\n========== VARIABLE BOUNDS ==========")
        for v in self.model.component_objects(Var, active=True):
            print(f"\n--- {v.name} ---")
            for idx in list(v.keys())[:3]:  # first 3 indices
                var = v[idx]
                print(f"  [{idx}]: lb={var.lb}, ub={var.ub}, init={var.value}")
        print("=====================================\n")

    def build_model(self) -> None:
        """
        Build the full optimization model by:
        - Defining resource variables and constraints
        - Adding energy balance constraints
        - Adding bidding variables, constraints, and objective
        """
        self.define_resources_variables()
        self.define_resources_constraints()
        self.energy_balance.create_constraints(self.model)

        if POWERFLOW:
            if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
                self.define_grid_variables(self.grid_dist)
                self.define_nodes_variables(self.nodes_dist)
                self.define_lines_variables(self.lines_dist)
            else:
                # TRANSMISSION_SYSTEM only, or combined
                self.define_grid_variables(self.grid_trans)
                self.define_nodes_variables(self.nodes_trans)
                self.define_lines_variables(self.lines_trans)
            self.up_powerflow.create_constraints(self.model)
            self.down_powerflow.create_constraints(self.model)

        self.bidding.create_bidding(self.model)

        if ENFORCE_DISCRETE:
            self.model.ipopt_zL_out = Suffix(direction=Suffix.IMPORT)
            self.model.ipopt_zU_out = Suffix(direction=Suffix.IMPORT)
            self.model.ipopt_zL_in = Suffix(direction=Suffix.EXPORT)
            self.model.ipopt_zU_in = Suffix(direction=Suffix.EXPORT)
            self.model.dual = Suffix(direction=Suffix.IMPORT_EXPORT)

        # self._print_model_summary()
        # self._print_constraint_expressions()
        # self._print_variable_bounds()
        n_vars = sum(1 for v in self.model.component_data_objects(Var, active=True))
        print(f"Variables: {n_vars}")

        # Count active constraints
        n_cons = sum(1 for c in self.model.component_data_objects(Constraint, active=True))
        print(f"Constraints: {n_cons}")

        # Degrees of freedom
        dof = n_vars - n_cons
        print(f"Degrees of Freedom: {dof}")
    def define_resources_variables(self):
        """Call `get_variables()` on each resource to add its decision variables."""
        for resource in self.resources:
            resource.get_variables(self.model)

    def define_resources_constraints(self):
        """Call `get_constraints()` on each resource to add its constraints."""
        for resource in self.resources:
            resource.get_constraints(self.model)

    if DISTRIBUTION_SYSTEM or TRANSMISSION_SYSTEM:

        def define_nodes_variables(self, nodes):
            """Call `get_variables()` on each node to add its decision variables."""
            for node in nodes:
                node.get_variables(self.model)

        def define_lines_variables(self, lines):
            """Call `get_variables()` on each line to add its decision variables."""
            for line in lines:
                line.get_variables(self.model)

        def define_grid_variables(self, grid):
            """Call `get_variables()` on each grid to add its decision variables."""
            for grid in grid:
                grid.get_variables(self.model)

    def solve_model(self) -> tuple:
        """
        Solve the optimization model using the configured solver.

        Returns:
            tuple:
                - ConcreteModel: Solved Pyomo model
                - float: Objective value (total cost)
                - float: Computation time in seconds

        Raises:
            OptimizationError: If solver fails or solution is not optimal
        """
        try:
            start_time = time.time()
            solver = SolverFactory(self.solver)

            if ENFORCE_DISCRETE:
                self.model.ipopt_zL_in.clear()
                self.model.ipopt_zU_in.clear()

                for v in self.model.component_data_objects(Var, active=True, descend_into=True):
                    if v.fixed:
                        continue
                    if v in self.model.ipopt_zL_out:
                        self.model.ipopt_zL_in[v] = self.model.ipopt_zL_out[v]
                    if v in self.model.ipopt_zU_out:
                        self.model.ipopt_zU_in[v] = self.model.ipopt_zU_out[v]

            for name, option_value in solver_options(self.solver, warm_start=ENFORCE_DISCRETE).items():
                solver.options[name] = option_value

            # Load the solution only after checking the result: with load_solutions=True Pyomo
            # raises a generic ValueError on a bad status and the termination condition is lost.
            results = solver.solve(self.model, tee=False, load_solutions=False)
            for o in self.model.component_objects(Objective, active=True):
                print("Objective name:", o.name)
            status = results.solver.status
            termination = results.solver.termination_condition

            if status == SolverStatus.ok and termination in SUCCESS_TERMINATIONS:
                self.model.solutions.load_from(results)
                log_and_print("Flow optimized")
            else:
                log_and_print(f"Solver status: {status}")
                log_and_print(f"Termination condition: {termination}")

                raise OptimizationError(
                    f"Model did not converge. Solver status: {status}, Termination: {termination}",
                    termination_condition=termination,
                    solver_status=status,
                )

            computation_time = time.time() - start_time
            log_and_print(f"Execution time={computation_time:.2f}")

            cost_value = value(self.model.value)  # ← replace 'obj' with your objective name
            log_and_print(f"Cost= {cost_value:.2f} €")

            return self.model, cost_value, computation_time

        except OptimizationError as e:
            log_and_print(f"Optimization failed: {e}")
            raise
        except Exception as e:
            log_and_print(f"Optimization failed: {e}")
            raise OptimizationError(f"Optimization failed: {e}") from e

    def set_discrete_variables(self) -> None:
        log_and_print("Setting discrete variable values...")
        if TRANSF_REG:
            if self.lines_dist:
                for line in self.lines_dist:
                    l = line.line_id
                    if value(self.model.is_transformer_dist[l]) == 1:
                        for t in range(self.bidding_time):
                            transf_tap_dist = round(value(self.model.transf_tap_dist[l, t]))
                            self.model.transf_tap_dist[l, t].fix(transf_tap_dist)
                            transf_tap_down_dist = round(value(self.model.transf_tap_down_dist[l, t]))
                            self.model.transf_tap_down_dist[l, t].fix(transf_tap_down_dist)

            if self.lines_trans:
                for line in self.lines_trans:
                    l = line.line_id
                    if value(self.model.is_transformer[l]) == 1:
                        for t in range(self.bidding_time):
                            transf_tap = round(value(self.model.transf_tap[l, t]))
                            self.model.transf_tap[l, t].fix(transf_tap)
                            transf_tap_down = round(value(self.model.transf_tap_down[l, t]))
                            self.model.transf_tap_down[l, t].fix(transf_tap_down)
