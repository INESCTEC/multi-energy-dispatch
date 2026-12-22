from project.grid_models.lines import Line


def initialize_lines(line_data_list: list, bidding_time: int,  grid_type: str = "dist") -> list:
    lines = []
    line_id_list = get_lines_id_list()
    for line_data in line_data_list:
        line = Line(
            line_id=line_data["line_id"],
            lines_nodes=line_data["lines_nodes"],
            fbus=line_data["fbus"],
            tbus=line_data["tbus"],
            R=line_data["R"],
            X=line_data["X"],
            B=line_data["B"],
            s_max=line_data["s_max"],
            hours=bidding_time,
            transformer=line_data["transformer"],
            ratio=line_data["ratio"],
            r_min=line_data["r_min"],
            r_max=line_data["r_max"],
            status=line_data["status"],
            n_tap_pos=line_data["n_tap_pos"],
            vmag_reg=line_data["vmag_reg"],
            grid_type=grid_type,
        )
        line_id_list['Line'] = line_id_list['Line'] + 1
        lines.append(line)

    return lines

def get_lines_id_list() -> dict:
    """Get nodes id list."""
    return {
        "Line": 0,
    }