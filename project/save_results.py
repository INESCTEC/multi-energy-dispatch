import pandas as pd
import pandas as pd
from math import sqrt, pi, acos, tan, atan2, isclose
from pyomo.environ import *
from project.helper.helper import log_and_print
from project.config import TRANSMISSION_SYSTEM, DISTRIBUTION_SYSTEM, \
    SYSTEM_RESERVES_PARTICIPATION, BIDDING_TIME, INTERVAL_COMPENSATION

# Exported results only (Excel sheets and the API JSON), never the model: solver noise such as
# 3.9e-13 or 699.99991 becomes 0.0 and 700.0.
NOISE_TOLERANCE = 1e-6
RESULT_DECIMALS = 3


def clean_number(x):
    """0.0 if |x| < NOISE_TOLERANCE, else x rounded to RESULT_DECIMALS. Ints, bools, None, NaN and
    non-numbers are returned unchanged."""
    if not isinstance(x, float) or x != x:  # numpy float64 is a float; x != x is NaN
        return x
    if abs(x) < NOISE_TOLERANCE:
        return 0.0
    return round(x, RESULT_DECIMALS) + 0.0  # + 0.0 turns -0.0 into 0.0


def clean_results(df: pd.DataFrame) -> pd.DataFrame:
    """A copy of df with clean_number applied to every float (float columns and floats in mixed
    columns); integer columns such as "Hour" keep their type."""
    df = df.copy()
    for column in df.columns:
        values = df[column]
        if pd.api.types.is_float_dtype(values):
            df[column] = values.where(values.isna() | (values.abs() >= NOISE_TOLERANCE), 0.0)                                .round(RESULT_DECIMALS) + 0.0
        elif values.dtype == object:
            df[column] = values.map(clean_number)
    return df


def save_model_variables_to_excel_debugging(model: ConcreteModel,
                                            file_name: str = "model_variables_horizontal.xlsx") -> None:
    """
    Save all Pyomo model variables to an Excel file with filtering by resource type.
    This sheet is for debugging purposes.

    - The main sheet ("All_Variables") includes all decision variables.
    - Additional sheets are created for specific resource types based on naming patterns.

    Args:
        model (ConcreteModel): The solved Pyomo model.
        file_name (str): Output Excel file name.
    """

    # Create a dictionary to store variable data
    variable_data = {}

    for var in model.component_objects(Var, active=True):  # Iterate over all active variables
        var_name = var.name
        variable_data[var_name] = {}  # Initialize a dictionary for each variable

        for index in var:
            value = var[index].value
            variable_data[var_name][index] = value

    # Convert the dictionary to a pandas DataFrame
    df = pd.DataFrame.from_dict(variable_data, orient="index")

    # Transpose so indices are rows and variables are columns
    df_t = df.transpose()

    # Save to Excel with multiple sheets
    with pd.ExcelWriter(file_name, engine="xlsxwriter") as writer:
        # Save all variables
        df_t.to_excel(writer, sheet_name="All_Variables", index_label="Index")

        # Save only columns containing 'PV'
        pv_columns = transform_df_resource(df_t.filter(like="PV"))
        if not pv_columns.empty:
            pv_columns.to_excel(writer, sheet_name="PV")
        # Save only columns containing 'WG'
        wg_columns = df_t.filter(like="WG")
        if not wg_columns.empty:
            wg_columns.to_excel(writer, sheet_name="Wind generator", index_label="Index")
        # Save only columns containing 'CHP'
        chp_columns = df_t.filter(like="CHP")
        if not chp_columns.empty:
            chp_columns.to_excel(writer, sheet_name="CHP", index_label="Index")
        # Save only columns containing 'sto_E'
        sto_e_columns = df_t.filter(like="sto_E")
        if not sto_e_columns.empty:
            sto_e_columns.to_excel(writer, sheet_name="Battery", index_label="Index")
        # Save only columns containing 'EL'
        el_columns = df_t.filter(like="EL")
        if not el_columns.empty:
            el_columns.to_excel(writer, sheet_name="Electrolyzer", index_label="Index")
        # Save only columns containing 'FC'
        fc_columns = df_t.filter(like="FC")
        if not fc_columns.empty:
            fc_columns.to_excel(writer, sheet_name="Fuel cell", index_label="Index")
        # Save only columns containing 'sto_H2'
        h2_columns = df_t.filter(like="sto_H2")
        if not h2_columns.empty:
            h2_columns.to_excel(writer, sheet_name="Hydrogen tank", index_label="Index")
        # Save only columns containing 'load'
        load_columns = df_t.filter(like="load")
        if not load_columns.empty:
            load_columns.to_excel(writer, sheet_name="Load", index_label="Index")
        # Save only columns containing 'HP'
        hp_columns = transform_df_resource(df_t.filter(like="HP"))
        if not hp_columns.empty:
            hp_columns.to_excel(writer, sheet_name="HP", index_label="Index")
        # Save only columns containing 'GeoExchanger'
        ge_columns = transform_df_resource(df_t.filter(like="GeoExchange"))
        if not ge_columns.empty:
            ge_columns.to_excel(writer, sheet_name="GeoExchange", index_label="Index")
        # Save only columns containing 'Boiler'
        boiler_columns = transform_df_resource(df_t.filter(like="Boiler"))
        if not boiler_columns.empty:
            boiler_columns.to_excel(writer, sheet_name="Boiler", index_label="Index")

    log_and_print(f"Model variables have been saved to {file_name}")


def save_model_to_excel(model: ConcreteModel, resources: list, file_name: str = "model_variables_horizontal.xlsx",
                        up_powerflow=None, dso=None, agg=None, prices=None,
                        system_reserves=None) -> None:
    """
            Save resource-specific results to Excel.

            Depending on the system configuration, this function saves:
            - Distribution power flow results
            - Transmission power flow results
            - Or only resource results (no power flow)
    """

    # Initialize Excel writer
    writer = pd.ExcelWriter(file_name, engine="xlsxwriter")

    save_cel_reserves(model, writer, BIDDING_TIME, resources, prices, system_reserves)
    if up_powerflow is not None:
        save_powerflow_results(model, writer, BIDDING_TIME,
                                   nodes=up_powerflow.nodes,
                                   lines=up_powerflow.lines)

    # -------------------------
    # Resource results
    # -------------------------
    battery_dfs = []
    boiler_dfs = []
    chp_dfs = []
    electrolyzer_dfs = []
    fuelcell_dfs = []
    geoexchange_dfs = []
    hp_dfs = []
    hydrogenstorage_dfs = []
    pv_dfs = []
    windgenerator_dfs = []
    convgen_dfs = []
    ev_dfs = []
    loads_electrical_dfs = []
    loads_hydrogen_dfs = []
    loads_thermal_dfs = []

    for resource in resources:
        df = resource.save_results(model)

        if resource.type == "Battery":
            battery_dfs.append(df)
        elif resource.type == "ConvGen":
            convgen_dfs.append(df)
        elif resource.type == "Boiler":
            boiler_dfs.append(df)
        elif resource.type == "CHP":
            chp_dfs.append(df)
        elif resource.type == "Electrolyzer":
            electrolyzer_dfs.append(df)
        elif resource.type == "FuelCell":
            fuelcell_dfs.append(df)
        elif resource.type == "GeoExchange":
            geoexchange_dfs.append(df)
        elif resource.type == "HeatPump":
            hp_dfs.append(df)
        elif resource.type == "HydrogenStorage":
            hydrogenstorage_dfs.append(df)
        elif resource.type == "WindGenerator":
            windgenerator_dfs.append(df)
        elif resource.type == "PV":
            pv_dfs.append(df)
        elif resource.type == "ElectricalLoad":
            loads_electrical_dfs.append(df)
        elif resource.type == "HydrogenLoad":
            loads_hydrogen_dfs.append(df)
        elif resource.type == "ThermalLoad":
            loads_thermal_dfs.append(df)
        elif resource.type == "ElectricVehicle":
            ev_dfs.append(df)
    # -------------------------
    # Write combined sheets
    # -------------------------
    def write(sheet, dfs):
        if dfs:
            clean_results(pd.concat(dfs, ignore_index=True)).to_excel(writer, sheet_name=sheet, index=False)

    write("ConvGen", convgen_dfs)
    write("Battery", battery_dfs)
    write("Boiler", boiler_dfs)
    write("CHP", chp_dfs)
    write("Electrolyzer", electrolyzer_dfs)
    write("FuelCell", fuelcell_dfs)
    write("GeoExchange", geoexchange_dfs)
    write("HP", hp_dfs)
    write("HydrogenStorage", hydrogenstorage_dfs)
    write("WindGenerator", windgenerator_dfs)
    write("PV", pv_dfs)
    write("ElectricalLoad", loads_electrical_dfs)
    write("HydrogenLoad", loads_hydrogen_dfs)
    write("ThermalLoad", loads_thermal_dfs)
    write("EV cluster", ev_dfs)
    # -------------------------
    # Save and close
    # -------------------------
    writer.close()
    log_and_print(f"Model variables have been saved to {file_name}")

def _reserve_market(system_reserves) -> int:
    """Whether the model was built with the reserves market; None means the config.py value."""
    return SYSTEM_RESERVES_PARTICIPATION if system_reserves is None else system_reserves


def _step_costs(prices, t, p_e, p_g, p_bio, u_e, d_e, system_reserves) -> tuple:
    """
    (electricity, gas, biomass, reserves) cost of step t for the given power and reserve, with the
    same formulas as Bidding.aggregate_all_bids (bidding.py). Linear, so the costs of parts of the
    system (a CEL, the EV clusters) add up to the cost of the whole.
    """
    # Energy terms are €/kWh x kW x h per step, as in bidding.py (INTERVAL_COMPENSATION)
    p_bid_elec = prices["Energy"][t] * p_e * INTERVAL_COMPENSATION
    p_bid_gas = prices["Gas"][t] * p_g * INTERVAL_COMPENSATION
    p_bid_bio = prices["Biomass"][t] * p_bio * INTERVAL_COMPENSATION

    band = prices["Secondary band up"][t] * u_e + prices["Secondary band down"][t] * d_e
    if system_reserves:
        # Same as bidding.py: band is revenue, downward activation a cost, upward activation revenue
        p_bid_res = (-band
                     + (prices["Downward activation"][t] * prices["Ratio down"][t] * d_e
                        - prices["Upward activation"][t] * prices["Ratio up"][t] * u_e)
                     * INTERVAL_COMPENSATION)
    else:
        p_bid_res = 0
    return p_bid_elec, p_bid_gas, p_bid_bio, p_bid_res


def fixed_input_cost(model, resources, prices, bidding_time, system_reserves=None) -> float:
    """
    The share of the total cost that comes from the fixed inputs (EV clusters, Resource.fixed_input):
    their power and reserves priced with the same formulas as the model. The model's cost minus
    this is the optimized portfolio's cost. 0.0 when there are no fixed inputs.
    """
    system_reserves = _reserve_market(system_reserves)
    fixed = [r for r in resources if getattr(r, "fixed_input", False)]
    total = 0.0
    for t in range(bidding_time if fixed else 0):
        total += sum(_step_costs(
            prices, t,
            sum(value(r.get_electricity_output(model, t)) for r in fixed),
            sum(value(r.get_gas_output(model, t)) for r in fixed),
            sum(value(r.get_biomass_output(model, t)) for r in fixed),
            sum(value(r.get_upward_reserve_output(model, t)) for r in fixed),
            sum(value(r.get_downward_reserve_output(model, t)) for r in fixed),
            system_reserves))
    return total


def _build_bids_rows(model, resources, prices, bidding_time, system_reserves=None):
    """
    Extracted row-building logic from save_cel_reserves, returns (bids_rows, cel_rows).
    system_reserves: whether the model was built with the reserves market (the API can
    override config.py per request); None means the config.py value.
    """
    m = model
    system_reserves = _reserve_market(system_reserves)

    # --- Bids rows ---
    bids_rows = []
    for t in range(bidding_time):
        bids_rows.append({
            "Hour": t + 1,
            "P_E": value(m.P_E[t]) if hasattr(m, 'P_E') else None,
            "P_G": value(m.P_G[t]) if hasattr(m, 'P_G') else None,
            "P_biomass": value(m.P_biomass[t]) if hasattr(m, 'P_biomass') else None,
            "U_E": value(m.U_E[t]) if hasattr(m, 'U_E') else None,
            "D_E": value(m.D_E[t]) if hasattr(m, 'D_E') else None,
            "P_total_bidding (€)": value(m.P_bidding[t]) if hasattr(m, 'P_bidding') else None,
            "P_electricity(€)": value(m.P_bidding_electricity[t]) if hasattr(m, 'P_bidding_electricity') else None,
            "P_reserves(€)": value(m.P_bidding_reserves[t]) if hasattr(m, 'P_bidding_reserves') else None,
            "P_gas(€)": value(m.P_bidding_gas[t]) if hasattr(m, 'P_bidding_gas') else None,
            "P_biomass(€)": value(m.P_bidding_biomass[t]) if hasattr(m, 'P_bidding_biomass') else None,
            "P_total_penalty_up": value(m.total_penalty_up[t]) if hasattr(m, 'total_penalty_up') else None,
            "P_total_penalty_up_dist": value(m.total_penalty_up_dist[t]) if hasattr(m, 'total_penalty_up_dist') else None,
            "P_total_penalty_down": value(m.total_penalty_down[t]) if hasattr(m, 'total_penalty_down') else None,
            "P_total_penalty_down_dist": value(m.total_penalty_down_dist[t]) if hasattr(m, 'total_penalty_down_dist') else None,
        })

    # --- CEL rows ---
    cel_rows = []
    # One block per CEL. The loader gives every resource (DB and EV) the same CEL form (clean_cel),
    # so equal CELs compare equal here. Numeric CELs in numeric order, then the others.
    cel_ids = sorted(
        {getattr(r, 'resource_cel', None) for r in resources} - {None},
        key=lambda c: (0, int(c), "") if str(c).isdigit() else (1, 0, str(c)),
    )

    for cel in cel_ids:
        resources_in_cel = [r for r in resources if getattr(r, 'resource_cel', None) == cel]
        for t in range(bidding_time):
            p_e = sum(value(r.get_electricity_output(m, t)) for r in resources_in_cel)
            p_g = sum(value(r.get_gas_output(m, t)) for r in resources_in_cel)
            p_bio = sum(value(r.get_biomass_output(m, t)) for r in resources_in_cel)
            u_e = sum(value(r.get_upward_reserve_output(m, t)) for r in resources_in_cel)
            d_e = sum(value(r.get_downward_reserve_output(m, t)) for r in resources_in_cel)

            p_bid_elec, p_bid_gas, p_bid_bio, p_bid_res = _step_costs(
                prices, t, p_e, p_g, p_bio, u_e, d_e, system_reserves)

            cel_rows.append({
                "CEL": cel,
                "Hour": t + 1,
                "P_E_cel": p_e,
                "P_G_cel": p_g,
                "P_biomass_cel": p_bio,
                "U_E_cel": u_e,
                "D_E_cel": d_e,
                "P_bidding_electricity_cel": p_bid_elec,
                "P_bidding_gas_cel": p_bid_gas,
                "P_bidding_biomass_cel": p_bid_bio,
                "P_bidding_reserves_cel": p_bid_res,
                "P_bidding_cel": p_bid_elec + p_bid_gas + p_bid_bio + p_bid_res,
            })

    return bids_rows, cel_rows


def build_resource_dataframes(model, resources, prices, bidding_time,
                              system_reserves=None) -> dict:
    """
    Shared core: builds all result DataFrames without writing anywhere.
    Returns a dict mapping sheet name -> DataFrame.
    """
    type_to_sheet = {
        "Battery": "Battery", "ConvGen": "ConvGen", "Boiler": "Boiler",
        "CHP": "CHP", "Electrolyzer": "Electrolyzer", "FuelCell": "FuelCell",
        "GeoExchange": "GeoExchange", "HeatPump": "HP", "HydrogenStorage": "HydrogenStorage",
        "WindGenerator": "WindGenerator", "PV": "PV", "ElectricalLoad": "ElectricalLoad",
        "HydrogenLoad": "HydrogenLoad", "ThermalLoad": "ThermalLoad",
        "ElectricVehicle": "EV cluster",  # same sheet name as the Excel output
    }
    buckets: dict[str, list] = {sheet: [] for sheet in type_to_sheet.values()}

    for resource in resources:
        sheet = type_to_sheet.get(resource.type)
        if sheet:
            buckets[sheet].append(resource.save_results(model))

    result = {
        sheet: pd.concat(dfs, ignore_index=True)
        for sheet, dfs in buckets.items()
        if dfs
    }

    bids_rows, cel_rows = _build_bids_rows(model, resources, prices, bidding_time,
                                           system_reserves)
    result["Bids"] = pd.DataFrame(bids_rows)
    result["CEL_Breakdown"] = pd.DataFrame(cel_rows)

    return result


def model_results_to_json(model, resources, prices, system_reserves=None) -> dict:
    """Returns all optimization results as a JSON-serializable dict (market: see _build_bids_rows)."""
    sheets = build_resource_dataframes(model, resources, prices, BIDDING_TIME, system_reserves)
    return {
        name: clean_results(df).pipe(lambda d: d.where(pd.notna(d), None)).to_dict(orient="records")
        for name, df in sheets.items()
    }


def save_cel_reserves(model, writer, bidding_time, resources, prices, system_reserves=None):
    bids_rows, cel_rows = _build_bids_rows(model, resources, prices, bidding_time,
                                           system_reserves)

    df_bids = clean_results(pd.DataFrame(bids_rows))
    sheet_name = "Bids_TOTAL" if hasattr(model, 'total_penalty_up_dist') else "Bids_TOTAL"
    df_bids.to_excel(writer, sheet_name=sheet_name, index=False)

    clean_results(pd.DataFrame(cel_rows)).to_excel(writer, sheet_name="CEL_Breakdown", index=False)


def save_powerflow_results(model, writer, bidding_time, nodes=None, lines=None):
    m = model

    # --- Nodes ---
    if nodes:
        # detect if dist or trans variables
        is_dist = hasattr(m, 'e_actual_dist')
        e_var = 'e_actual_dist' if is_dist else 'e_actual'
        f_var = 'f_actual_dist' if is_dist else 'f_actual'
        pinj = 'pinj_node_up_dist' if is_dist else 'pinj_node_up'
        qinj = 'qinj_node_up_dist' if is_dist else 'qinj_node_up'
        sheet_name = "Nodes_DSO" if is_dist else "Nodes_TSO"

        rows_nodes = []
        for node in nodes:
            n = node.node_id
            for t in range(bidding_time):
                e = value(getattr(m, e_var)[n, t])
                f = value(getattr(m, f_var)[n, t])
                pinj_node_up = value(getattr(m, pinj)[n, t]) * 100
                qinj_node_up = value(getattr(m, qinj)[n, t]) * 100
                vmag = sqrt(e ** 2 + f ** 2)
                vang = atan2(f, e) * (180 / pi)
                rows_nodes.append({
                    "Hour": t + 1,
                    "Node": n,
                    "V_mag": vmag,
                    "V_ang": vang,
                    "p_inj": pinj_node_up,
                    "q_inj": qinj_node_up,
                })
        df_nodes = pd.DataFrame(rows_nodes)
        df_nodes = df_nodes.sort_values(by=["Hour", "Node"]).reset_index(drop=True)
        clean_results(df_nodes).to_excel(writer, sheet_name=sheet_name, index=False)

    # --- Lines ---
    if lines:
        is_dist = hasattr(m, 'g_dist')
        sheet_name = "Lines_DSO" if is_dist else "Lines_TSO"

        g = m.g_dist if is_dist else m.g
        b = m.b_dist if is_dist else m.b
        b_sh = m.b_sh_dist if is_dist else m.b_sh
        S_base = value(m.S_base_dist) if is_dist else value(m.S_base_trans)
        e_var = 'e_actual_dist' if is_dist else 'e_actual'
        f_var = 'f_actual_dist' if is_dist else 'f_actual'
        r_var = 'r_dist' if is_dist else 'r'
        tap_var = 'transf_tap_dist' if is_dist else 'transf_tap'

        rows_lines = []
        for line in lines:
            l = line.line_id
            fbus_idx = line.fbus
            tbus_idx = line.tbus
            for t in range(bidding_time):
                rij = value(getattr(m, r_var)[l, t])
                ei = value(getattr(m, e_var)[fbus_idx, t])
                fi = value(getattr(m, f_var)[fbus_idx, t])
                ej = value(getattr(m, e_var)[tbus_idx, t])
                fj = value(getattr(m, f_var)[tbus_idx, t])

                pij = g[l] * (ei**2 + fi**2) * rij**2 - g[l] * (ei*ej + fi*fj) * rij - b[l] * (fi*ej - ei*fj) * rij
                qij = -(b[l] + b_sh[l] * 0.5) * (ei**2 + fi**2) * rij**2 + b[l] * (ei*ej + fi*fj) * rij - g[l] * (fi*ej - ei*fj) * rij
                pji = g[l] * (ej**2 + fj**2) - g[l] * (ei*ej + fi*fj) * rij - b[l] * (fj*ei - ej*fi) * rij
                qji = -(b[l] + b_sh[l] * 0.5) * (ej**2 + fj**2) + b[l] * (ei*ej + fi*fj) * rij - g[l] * (fj*ei - ej*fi) * rij

                p_loss = pij + pji
                q_loss = qij + qji

                rows_lines.append({
                    "Hour": t + 1,
                    "Line_id": l,
                    "From_Node": line.fbus,
                    "To_Node": line.tbus,
                    "TAP_POSITION": value(getattr(m, tap_var)[l, t]),
                    "P_up(f->t) [MW]": pij * S_base,
                    "Q_up(f->t) [MVAr]": qij * S_base,
                    "P_up(t->f) [MW]": pji * S_base,
                    "Q_up(t->f) [MVAr]": qji * S_base,
                    "P_loss [MW]": p_loss * S_base,
                    "Q_loss [MVAr]": q_loss * S_base,
                })

        df_lines = pd.DataFrame(rows_lines)
        df_lines = df_lines.sort_values(by=["Hour", "Line_id"]).reset_index(drop=True)
        clean_results(df_lines).to_excel(writer, sheet_name=sheet_name, index=False)

    return writer

def transform_df_resource(df):
    """
    Transforms a DataFrame of Pyomo variables into a readable format:
    - Splits the multi-index column into 'id' and 'time'
    - Drops missing values
    - Moves 'id' and 'time' to the front of the DataFrame

    Args:
        df (pd.DataFrame): DataFrame with index column as (resource_id, time) tuples.

    Returns:
        pd.DataFrame: Transformed and cleaned DataFrame.
    """
    df = df.reset_index()

    # Only process rows where index is a tuple
    mask = df['index'].apply(lambda x: isinstance(x, tuple))
    df.loc[mask, 'id'] = df.loc[mask, 'index'].apply(lambda x: x[0])
    df.loc[mask, 'time'] = df.loc[mask, 'index'].apply(lambda x: x[1])

    # Drop the original index column
    df = df.drop(columns=["index"])

    # Put id and time as first columns
    df = df[["id", "time"] + [col for col in df.columns if col not in ["id", "time"]]]

    # Drop nan values
    df = df.dropna()

    return df