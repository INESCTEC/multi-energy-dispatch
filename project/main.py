"""
Run the day-ahead optimization and export results.

This script:
  1) Loads input data from an Excel file.
  2) Builds and solves the optimization model.
  3) Exports model variables and summaries to Excel.

Assumptions/Constraints:
- The reserves market is on with SYSTEM_RESERVES_PARTICIPATION = 1 (0: no reserve market).
  RATIO_UPWARD_DOWNWARD_RESERVE (a number > 0, or None for no up/down relation) is checked
  at start. Each resource takes part only if its own "Reserves participation" is 1.

Configuration is read from `config.py`.
"""
from config import (
    BIDDING_TIME, SYSTEM_RESERVES_PARTICIPATION,
    RATIO_UPWARD_DOWNWARD_RESERVE, SOLVER, POWERFLOW, INPUT_FILE,
)
from project.config import DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM
from project.optimization.optimizer import run_centralized_optimization
from project.helper.reserves import validate_reserves_config
from utils.output_selector import get_output_names
from read_inputs import DataLoader
from save_results import save_model_variables_to_excel_debugging, save_model_to_excel
from helper.helper import log_and_print
import time


def main():
    """Main function to run the optimization process."""
    validate_reserves_config(RATIO_UPWARD_DOWNWARD_RESERVE)

    # Initialize global model
    log_and_print("Starting optimization process...")
    initial_logging()

    # Read resource data from Excel
    log_and_print("Loading data...")
    data_loader = DataLoader(INPUT_FILE, BIDDING_TIME)

    # Run the optimization process
    log_and_print("Setting up the optimization model...")

    results, cost_value, computation_time, resources, up_powerflow = (
                run_centralized_optimization(
                    data_loader=data_loader, bidding_time=BIDDING_TIME,
                    system_reserves_participation=SYSTEM_RESERVES_PARTICIPATION,
                    solver=SOLVER,
                    ratio_upward_downward_reserve=RATIO_UPWARD_DOWNWARD_RESERVE))

    # Save model variables to Excel
    start_time = time.time()

    log_and_print("Saving results to Excel...")

    OUTPUT_NAME, OUTPUT_NAME_DEBUGGING = get_output_names(
            system_reserves=SYSTEM_RESERVES_PARTICIPATION,
            distribution=DISTRIBUTION_SYSTEM,
            transmission=TRANSMISSION_SYSTEM,
            powerflow=POWERFLOW,
        )

    save_model_to_excel(model=results, resources=resources, up_powerflow=up_powerflow,
                             file_name=OUTPUT_NAME, dso=None, agg=None, prices=data_loader.data_prices)

    excel_saving_time = time.time() - start_time
    log_and_print(f"Execution time={excel_saving_time:.2f}")
    results = {"cost": cost_value, "run_time": computation_time}


def initial_logging():
    """Log initial configuration settings."""
    log_and_print("========== Run Configuration ==========")
    log_and_print(f"Solver: {SOLVER}")
    log_and_print(f"Bidding time: {BIDDING_TIME} time steps per day")
    # Computed outside the f-string: a multi-line expression inside {} needs Python 3.12+
    reserves_label = "Reserves participation" if SYSTEM_RESERVES_PARTICIPATION else "No reserves participation"
    log_and_print(f"Reserves participation: {reserves_label}")
    log_and_print(
        f"Powerflow considered: {'Yes' if POWERFLOW else 'No'}")

    system_type = (
        "DISTRIBUTION" if (DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM)
        else
        "TRANSMISSION" if (TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM)
        else
        "DISTRIBUTION AND TRANSMISSION" if (TRANSMISSION_SYSTEM and DISTRIBUTION_SYSTEM)
        else "No system considered"
    )
    log_and_print(f"Distribution or Transmission system: {system_type}")
    log_and_print(f"Input file: {INPUT_FILE}")
    log_and_print("=======================================")


if __name__ == "__main__":
    main()
