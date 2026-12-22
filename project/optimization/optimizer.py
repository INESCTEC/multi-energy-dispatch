"""
Orchestrates the complete optimization workflow.

This module:
- Loads data from the input Excel file
- Initializes energy resources
- Sets up the bidding and energy balance components
- Builds and solves the optimization model using Pyomo

Returns the solved model, cost, computation time, and initialized resources.
"""
from pyomo.environ import value
from project.config import DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM, ENFORCE_DISCRETE, POWERFLOW
from project.initialize_resources import initialize_resources, reset_resource_registries
from project.initialize_nodes import initialize_nodes
from project.initialize_lines import initialize_lines
from project.initialize_grid import initialize_grid


from project.optimization.optimization_model import OptimizationModel
from project.optimization.bidding import Bidding
from project.optimization.energy_balance import EnergyBalance
from project.grid_models.nodes import Node
from project.grid_models.lines import Line
from project.grid_models.grid import Grid
from project.optimization.up_powerflow_distribution import UpPowerflowDistribution
from project.optimization.down_powerflow_distribution import DownPowerflowDistribution
from project.optimization.up_powerflow_transmission import UpPowerflowTransmission
from project.optimization.down_powerflow_transmission import DownPowerflowTransmission
from project.helper.helper import log_and_print


def run_centralized_optimization(data_loader, bidding_time: int, system_reserves_participation: int,
                                 solver: str,
                                 ratio_upward_downward_reserve: float | None) -> tuple:
    """ratio_upward_downward_reserve: U_E = ratio * D_E, or None for no relation (see Bidding)."""
    # Reset class-level state
    Node.node_ids = []
    Node.node_ids_dist = []
    Node.node_ids_trans = []
    Node.all_nodes = []
    Node.node_count = 0

    Line.line_ids = []
    Line.line_ids_dist = []
    Line.line_ids_trans = []
    Line.all_lines = []
    Line.line_count = 0

    Grid.all_grid = []
    Grid.grid_count = 0

    reset_resource_registries()

    # Load data — single resources list, no dist_trans split
    (resources_data, prices,
     nodes_data_dist, lines_data_dist, grid_data_dist,
     nodes_data_trans, lines_data_trans, grid_data_trans,
     nodes_data_dist_trans, lines_data_dist_trans, grid_data_dist_trans) = data_loader.load_data()

    if POWERFLOW and DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
        resources_dist = initialize_resources(resources_data, bidding_time, system_reserves_participation)

        energy_balance = EnergyBalance(resources=resources_dist, bidding_time=bidding_time)
        nodes_dist = initialize_nodes(nodes_data_dist, bidding_time, grid_type="dist")
        lines_dist = initialize_lines(lines_data_dist, bidding_time, grid_type="dist")
        grid_dist = initialize_grid(grid_data_dist, grid_type="dist")

        up_powerflow = UpPowerflowDistribution(resources=resources_dist, nodes=nodes_dist,
                                               lines=lines_dist, grid=grid_dist,
                                               bidding_time=bidding_time)
        down_powerflow = DownPowerflowDistribution(resources=resources_dist, nodes=nodes_dist,
                                                   lines=lines_dist, grid=grid_dist,
                                                   bidding_time=bidding_time)
        bidding = Bidding(resources=resources_dist, prices=prices, bidding_time=bidding_time,
                          system_reserves_participation=system_reserves_participation,
                          ratio_upward_downward_reserve=ratio_upward_downward_reserve)

        model = OptimizationModel(lines_dist=lines_dist, nodes_dist=nodes_dist, resources=resources_dist,
                                  grid_dist=grid_dist, prices=prices, bidding=bidding,
                                  energy_balance=energy_balance, bidding_time=bidding_time,
                                  up_powerflow=up_powerflow, down_powerflow=down_powerflow,
                                  system_reserves_participation=system_reserves_participation, solver=solver)
        model.build_model()
        log_and_print("Solving the optimization problem...")
        results, cost_value, computation_time = model.solve_model()
        if ENFORCE_DISCRETE:
            model.set_discrete_variables()
            log_and_print("Re-solving with discrete variables enforced...")
            results, cost_value, computation_time = model.solve_model()
        return results, cost_value, computation_time, resources_dist, up_powerflow

    elif POWERFLOW and TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
        resources_trans = initialize_resources(resources_data, bidding_time, system_reserves_participation)

        energy_balance_trans = EnergyBalance(resources=resources_trans, bidding_time=bidding_time)
        nodes_trans = initialize_nodes(nodes_data_trans, bidding_time, grid_type="trans")
        lines_trans = initialize_lines(lines_data_trans, bidding_time, grid_type="trans")
        grid_trans = initialize_grid(grid_data_trans, grid_type="trans")

        up_powerflow_trans = UpPowerflowTransmission(resources=resources_trans, nodes=nodes_trans,
                                                     lines=lines_trans, grid=grid_trans,
                                                     bidding_time=bidding_time)
        down_powerflow_trans = DownPowerflowTransmission(resources=resources_trans, nodes=nodes_trans,
                                                         lines=lines_trans, grid=grid_trans,
                                                         bidding_time=bidding_time)
        bidding = Bidding(resources=resources_trans, prices=prices, bidding_time=bidding_time,
                          system_reserves_participation=system_reserves_participation,
                          ratio_upward_downward_reserve=ratio_upward_downward_reserve)

        model = OptimizationModel(lines_trans=lines_trans, nodes_trans=nodes_trans, resources=resources_trans,
                                  grid_trans=grid_trans, prices=prices, bidding=bidding,
                                  energy_balance=energy_balance_trans, bidding_time=bidding_time,
                                  up_powerflow=up_powerflow_trans, down_powerflow=down_powerflow_trans,
                                  system_reserves_participation=system_reserves_participation, solver=solver)
        model.build_model()
        log_and_print("Solving the optimization problem...")
        results, cost_value, computation_time = model.solve_model()
        if ENFORCE_DISCRETE:
            model.set_discrete_variables()
            log_and_print("Re-solving with discrete variables enforced...")
            results, cost_value, computation_time = model.solve_model()
        return results, cost_value, computation_time, resources_trans, up_powerflow_trans

    elif POWERFLOW and DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
        all_resources = initialize_resources(resources_data, bidding_time, system_reserves_participation)

        energy_balance = EnergyBalance(resources=all_resources, bidding_time=bidding_time)
        all_nodes = initialize_nodes(nodes_data_dist_trans, bidding_time, grid_type="trans")
        all_lines = initialize_lines(lines_data_dist_trans, bidding_time, grid_type="trans")  # DSO + TSO + boundary
        all_grid = initialize_grid(grid_data_dist_trans, grid_type="trans")

        up_powerflow = UpPowerflowTransmission(bidding_time=bidding_time, resources=all_resources,
                                               nodes=all_nodes, lines=all_lines, grid=all_grid)
        down_powerflow = DownPowerflowTransmission(bidding_time=bidding_time, resources=all_resources,
                                                   nodes=all_nodes, lines=all_lines, grid=all_grid)
        bidding = Bidding(resources=all_resources, prices=prices, bidding_time=bidding_time,
                          system_reserves_participation=system_reserves_participation,
                          ratio_upward_downward_reserve=ratio_upward_downward_reserve)

        model = OptimizationModel(resources=all_resources, nodes_trans=all_nodes, lines_trans=all_lines,
                                  grid_trans=all_grid, prices=prices, bidding=bidding,
                                  energy_balance=energy_balance,
                                  up_powerflow=up_powerflow, down_powerflow=down_powerflow,
                                  bidding_time=bidding_time,
                                  system_reserves_participation=system_reserves_participation, solver=solver)
        model.build_model()
        log_and_print("Solving the optimization problem...")
        results, cost_value, computation_time = model.solve_model()
        if ENFORCE_DISCRETE:
            model.set_discrete_variables()
            log_and_print("Re-solving with discrete variables enforced...")
            results, cost_value, computation_time = model.solve_model()
        return results, cost_value, computation_time, all_resources, up_powerflow

    elif not POWERFLOW and DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
        resources_dist = initialize_resources(resources_data, bidding_time, system_reserves_participation)
        energy_balance_dist = EnergyBalance(resources=resources_dist, bidding_time=bidding_time)
        bidding = Bidding(resources=resources_dist, prices=prices, bidding_time=bidding_time,
                          system_reserves_participation=system_reserves_participation,
                          ratio_upward_downward_reserve=ratio_upward_downward_reserve)

        model = OptimizationModel(resources=resources_dist, prices=prices, bidding=bidding,
                                  energy_balance=energy_balance_dist, bidding_time=bidding_time,
                                  system_reserves_participation=system_reserves_participation, solver=solver)
        model.build_model()
        log_and_print("Solving the optimization problem...")
        results, cost_value, computation_time = model.solve_model()
        return results, cost_value, computation_time, resources_dist, None

    elif not POWERFLOW and TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
        resources_trans = initialize_resources(resources_data, bidding_time, system_reserves_participation)
        energy_balance_trans = EnergyBalance(resources=resources_trans, bidding_time=bidding_time)
        bidding = Bidding(resources=resources_trans, prices=prices, bidding_time=bidding_time,
                          system_reserves_participation=system_reserves_participation,
                          ratio_upward_downward_reserve=ratio_upward_downward_reserve)

        model = OptimizationModel(resources=resources_trans, prices=prices, bidding=bidding,
                                  energy_balance=energy_balance_trans, bidding_time=bidding_time,
                                  system_reserves_participation=system_reserves_participation, solver=solver)
        model.build_model()
        log_and_print("Solving the optimization problem...")
        results, cost_value, computation_time = model.solve_model()
        return results, cost_value, computation_time, resources_trans, None

    elif not POWERFLOW and DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
        all_resources = initialize_resources(resources_data, bidding_time, system_reserves_participation)
        energy_balance = EnergyBalance(resources=all_resources, bidding_time=bidding_time)
        bidding = Bidding(resources=all_resources, prices=prices, bidding_time=bidding_time,
                          system_reserves_participation=system_reserves_participation,
                          ratio_upward_downward_reserve=ratio_upward_downward_reserve)

        model = OptimizationModel(resources=all_resources, prices=prices, bidding=bidding,
                                  energy_balance=energy_balance, bidding_time=bidding_time,
                                  system_reserves_participation=system_reserves_participation, solver=solver)
        model.build_model()
        log_and_print("Solving the optimization problem...")
        results, cost_value, computation_time = model.solve_model()
        return results, cost_value, computation_time, all_resources, None

    elif not POWERFLOW and not DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
        all_resources = initialize_resources(resources_data, bidding_time, system_reserves_participation)
        energy_balance = EnergyBalance(resources=all_resources, bidding_time=bidding_time)
        bidding = Bidding(resources=all_resources, prices=prices, bidding_time=bidding_time,
                          system_reserves_participation=system_reserves_participation,
                          ratio_upward_downward_reserve=ratio_upward_downward_reserve)

        model = OptimizationModel(resources=all_resources, prices=prices, bidding=bidding,
                                  energy_balance=energy_balance, bidding_time=bidding_time,
                                  system_reserves_participation=system_reserves_participation, solver=solver)
        model.build_model()
        log_and_print("Solving the optimization problem...")
        results, cost_value, computation_time = model.solve_model()
        return results, cost_value, computation_time, all_resources, None

    else:
        log_and_print("No valid configuration found. Check POWERFLOW, DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM flags.")
        raise ValueError("Invalid combination of POWERFLOW/DISTRIBUTION_SYSTEM/TRANSMISSION_SYSTEM flags.")
