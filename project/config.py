"""
Configuration for the optimization model.

This module centralizes runtime parameters, file paths, and required
resource field definitions. It is intended to be imported by other
modules (not executed directly).

Contents:
- Runtime parameters: cell name, bidding horizon, reserves settings, solver.
- Paths: input Excel file and output result files.
- Required labels for market prices.
- Required fields by resource type (validation dictionaries).

Notes:
- Update CELL_NAME to switch between different input datasets.
- SYSTEM_RESERVES_PARTICIPATION switches the reserves market (band and activation) on for the
  whole system; each resource then takes part only if its own "Reserves participation" is 1.
- Paths are relative to the project root.
"""
from pathlib import Path

# Optimization type: Centralized
CENTRALIZED_POWERFLOW = True  # True False

# Runtime parameters
CELL_NAME = "resources_example2"

# Optimization definitions
ENFORCE_DISCRETE = False
TRANSF_REG = True
ENFORCE_VG = True

# Reserves market (band and activation): 1 = on ("reserves"), 0 = no reserve market ("none").
# Default for the API: POST /optimize can override it per request ("reserves": {"mode": ...}).
SYSTEM_RESERVES_PARTICIPATION = 0

# Run with powerflow (1) or without it (0)
POWERFLOW = 0

# Definition of a network type: active (1) not active (0)
DISTRIBUTION_SYSTEM = 0
TRANSMISSION_SYSTEM = 0

# Node given to every EV cluster created from datafev. All clusters are assumed to be at the same
# node and EVs are not part of the power flow, so this is a label, not a grid node.
EV_DATAFEV_NODE = "datafev"

# Bidding time is the number of timesteps per day (1h resolution: 24; 15 min: 96)
BIDDING_TIME = 96
# Variable created to convert power into energy for the different  time steps resolutions
INTERVAL_COMPENSATION = 24 / BIDDING_TIME

# Branch limit type
BRANCH_LIMIT_APPARENT_POWER = 0
BRANCH_LIMIT_MIXED = 1
BRANCH_LIMIT_CURRENT = 2
BRANCH_LIMIT_CURRENT_LONGITUDINAL = 3

# ← Change this value between simulations
BRANCH_LIMIT_TYPE = BRANCH_LIMIT_APPARENT_POWER  # or 1, 2, 3

# Define if simulation runs with (1) voltage slacks or without (0)
SLACKS_GRID_OPERATION_VOLTAGE = 1
SLACKS_GRID_OPERATION_BRANCH_FLOW = 1

SLACKS_NODE_BALANCE_ACTIVE_POWER = 1
SLACKS_NODE_BALANCE_REACTIVE_POWER = 1

V_SLACK = 1
ANGLE_SLACK = 0
# Total upward reserve = RATIO_UPWARD_DOWNWARD_RESERVE x total downward reserve, in every time
# step. Applies to the reserves market; ignored when SYSTEM_RESERVES_PARTICIPATION is 0.
# A number > 0, or None for no relation between upward and downward reserve (no constraint).
# POST /optimize can override it per request ("reserves": {"ratio": ...}).
RATIO_UPWARD_DOWNWARD_RESERVE = 2
SOLVER = "highs"

# Units of the input data, used only for labels (results headers, logs). The model is unit-agnostic:
# all inputs (capacities, profiles, loads, prices) must use the same scale, e.g. kW/kWh/€/kWh or MW/MWh/€/MWh.
POWER_UNIT = "kW"                          # "kW" or "MW"
ENERGY_UNIT = f"{POWER_UNIT}h"             # kWh / MWh
REACTIVE_UNIT = f"{POWER_UNIT[:-1]}var"    # kvar / Mvar
PRICE_UNIT = f"€/{ENERGY_UNIT}"            # €/kWh / €/MWh

REQUIRED_LABELS_PRICES = [
    "Energy",
    "Secondary band up",
    "Secondary band down",  # era "Secondary band"
    "Upward activation",
    "Downward activation",
    "Gas",               # era "Gas"
    "Biomass",
    "Ratio up",
    "Ratio down",
]
# Fields required to be filled in the Excel input file for each resource type
REQUIRED_FIELDS_BY_TYPE = {
    "PV": ["profile"],
    "ElectricVehicle": ["profile_downward", "profile_upward", "profile_cluster_power"],
    "WindGenerator": ["profile", "max_power"],
    "Battery": ["max_capacity", "max_power_charging", "max_power_discharging", "efficiency_ch", "efficiency_dis"],
    "CHP": ["max_power", "efficiency_heat", "efficiency_electricity"],
    "Electrolyzer": ["max_power", "efficiency"],
    "FuelCell": ["max_power", "efficiency"],
    "HydrogenStorage": ["max_capacity", "max_power", "efficiency_ch", "efficiency_dis"],
    "HeatPump": ["load", "max_power", "COP", "flexibility_range"],
    "ElectricalLoad": ["profile_electrical_load"],
    "ThermalLoad": ["profile_thermal_load"],
    "HydrogenLoad": ["profile_hydrogen_load"],
    "GeoExchange": ["max_power", "flexibility_range", "efficiency_heat"],
    "Boiler": ["max_power", "efficiency_heat"],
    "ConvGen": ["pmax"],
    "ConvLoad": ["pmax"]
}

REQUIRED_FIELDS_NODES = {
    "node_id", "Slack", "v_base"
}
REQUIRED_FIELDS_LINES = {
    "line_id", "lines_nodes", "R", "X", "s_max"
}
REQUIRED_FIELDS_GRID = {
    "s_base", "is_transmission"
}

# Excel sheet names - read_inputs.py
PARAM_SHEET = "Energy resources"
SHEET_ELECTRICAL_LOADS = "Electrical loads"
SHEET_THERMAL_LOADS = "Thermal loads"
SHEET_HYDROGEN_LOADS = "Hydrogen loads"
SHEET_PV = "PV generation"
SHEET_WIND = "Wind generation"
SHEET_HP = "HP loads"
SHEET_ELECTRICAL_LOADS_Q = "Electrical loads (Q)"
SHEET_PV_Q = "PV generation (Q)"
SHEET_CHP = "CHP"
SHEET_BOILER = "Boiler"
SHEET_GEO = "GeoExchange"

SHEET_PRICES = "Prices"
SHEET_NODES_DIST = "Nodes DSO"
SHEET_NODES_TRANS = "Nodes TSO"
SHEET_LINES_DIST = "Lines DSO"
SHEET_LINES_TRANS = "Lines TSO"
SHEET_DSO_TSO_CONNECTION_LINE = "Line Connect"
SHEET_GRID_DIST = "Grid DSO"
SHEET_GRID_TRANS = "Grid TSO"

# Column mapping for the parameters sheet - read_inputs.py
COLUMN_MAPPING = {
    "Cel": "resource_cel",
    "Node": "resource_node",
    "Maximum capacity": "max_capacity",
    "Minimum capacity": "min_capacity",
    "Initial SOC": "initial_SOC",
    "Maximum power": "max_power",
    "Maximum charging power": "max_power_charging",
    "Maximum discharging power": "max_power_discharging",
    "COP": "COP",
    "Efficiency": "efficiency",
    "Efficiency heat": "efficiency_heat",
    "Efficiency electricity": "efficiency_electricity",
    "Efficiency charging": "efficiency_ch",
    "Efficiency discharging": "efficiency_dis",
    "Reserves participation": "ReservesParticipation",
    "Losses": "losses",
    "Flexibility range": "flexibility_range",
    "Pmax": "pmax",
    "Pmin": "pmin",
    "Qmax": "qmax",
    "Qmin": "qmin",
}

# Node mapping
BUS_PQ = 1
BUS_PV = 2
BUS_REF = 3
BUS_ISOLATED = 4

EQUALITY_TOLERANCE = 1e-6
SMALL_TOLERANCE = 1e-6
VIOLATION_TOLERANCE = 1e-6

# Over/undervoltage allowed, ratio (±10%)
VMAG_VIOLATION_ALLOWED = 1  # 0.10
# Branch power flow violation allowed, ratio (+50%)
SIJ_VIOLATION_ALLOWED = 0.5  # 0.50
# Node balance slacks' limit
NODE_BALANCE_SLACK_LIMIT = 1e-4  # 1e-4

BRANCH_UNKNOWN_RATING = 999

PENALTY_VOLTAGE = 10000
PENALTY_NODE_BALANCE = 10000
PENALTY_BRANCH_POWER_FLOW = 10000


# Paths
INPUT_FILE= Path("data_inputs") / f"data_inputs_{CELL_NAME}.xlsx"

OUTPUT_FOLDER = Path(__file__).resolve().parent / "data_outputs"

OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_TRANS = OUTPUT_FOLDER / "results_with_reserves_no_powerflow_dist_trans.xlsx"
OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_TRANS_DEBUG = OUTPUT_FOLDER / "results_with_reserves_no_powerflow_dist_trans_debugging.xlsx"
OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_TRANS = OUTPUT_FOLDER / "results_no_reserves_no_powerflow_dist_trans.xlsx"
OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_TRANS_DEBUG = OUTPUT_FOLDER / "results_no_reserves_no_powerflow_dist_trans_debugging.xlsx"
OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST = OUTPUT_FOLDER / "results_with_reserves_no_powerflow_dist.xlsx"
OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_DEBUG = OUTPUT_FOLDER / "results_with_reserves_no_powerflow_dist_debugging.xlsx"
OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST = OUTPUT_FOLDER / "results_no_reserves_no_powerflow_dist.xlsx"
OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_DEBUG = OUTPUT_FOLDER / "results_no_reserves_no_powerflow_dist_debugging.xlsx"
OUTPUT_WITH_RESERVES_NO_POWERFLOW_TRANS = OUTPUT_FOLDER / "results_with_reserves_no_powerflow_trans.xlsx"
OUTPUT_WITH_RESERVES_NO_POWERFLOW_TRANS_DEBUG = OUTPUT_FOLDER / "results_with_reserves_no_powerflow_trans_debugging.xlsx"
OUTPUT_NO_RESERVES_NO_POWERFLOW_TRANS = OUTPUT_FOLDER / "results_no_reserves_no_powerflow_trans.xlsx"
OUTPUT_NO_RESERVES_NO_POWERFLOW_TRANS_DEBUG = OUTPUT_FOLDER / "results_no_reserves_no_powerflow_trans_debugging.xlsx"

OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_TRANS = OUTPUT_FOLDER / "results_with_reserves_with_powerflow_dist_trans.xlsx"
OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_TRANS_DEBUG = OUTPUT_FOLDER / "results_with_reserves_with_powerflow_dist_trans_debugging.xlsx"

OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_TRANS = OUTPUT_FOLDER / "results_no_reserves_with_powerflow_dist_trans.xlsx"
OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_TRANS_DEBUG = OUTPUT_FOLDER / "results_no_reserves_with_powerflow_dist_trans_debugging.xlsx"

OUTPUT_WITH_RESERVES_NO_POWERFLOW = OUTPUT_FOLDER / "results_with_reserves_no_powerflow.xlsx"
OUTPUT_WITH_RESERVES_NO_POWERFLOW_DEBUG = OUTPUT_FOLDER / "results_with_reserves_no_powerflow_debugging.xlsx"

OUTPUT_WITH_RESERVES_WITH_POWERFLOW_TRANS = OUTPUT_FOLDER / "results_reserves_powerflow_transmission.xlsx"
OUTPUT_WITH_RESERVES_WITH_POWERFLOW_TRANS_DEBUG = OUTPUT_FOLDER / "results_reserves_powerflow_transmisson_debugging.xlsx"

OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST = OUTPUT_FOLDER / "results_reserves_powerflow_distribution.xlsx"
OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_DEBUG = OUTPUT_FOLDER / "results_reserves_powerflow_distribution_debugging.xlsx"

OUTPUT_NO_RESERVES_NO_POWERFLOW = OUTPUT_FOLDER / "results_no_reserves_no_powerflow.xlsx"
OUTPUT_NO_RESERVES_NO_POWERFLOW_DEBUG = OUTPUT_FOLDER / "results_no_reserves_no_powerflow_debugging.xlsx"

OUTPUT_NO_RESERVES_WITH_POWERFLOW_TRANS = OUTPUT_FOLDER / "results_no_reserves_powerflow_transmission.xlsx"
OUTPUT_NO_RESERVES_WITH_POWERFLOW_TRANS_DEBUG = OUTPUT_FOLDER / "results_no_reserves_powerflow_transmission_debugging.xlsx"

OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST = OUTPUT_FOLDER / "results_no_reserves_powerflow_distribution.xlsx"
OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_DEBUG = OUTPUT_FOLDER / "results_no_reserves_powerflow_distribution_debugging.xlsx"
