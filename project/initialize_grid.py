from project.grid_models.grid import Grid


def initialize_grid(grid_data_list: list, grid_type: str = "dist") -> list:
    grid = []
    grid_id_list = get_grid_id_list()
    for grid_data in grid_data_list:
        new_grid = Grid(
            s_base=grid_data["s_base"],
            is_transmission=grid_data["is_transmission"],
            grid_type=grid_type
        )
        grid_id_list['Grid'] = grid_id_list['Grid'] + 1
        grid.append(new_grid)

    return grid

def get_grid_id_list() -> dict:
    """Get nodes id list."""
    return {
        "Grid": 0,
    }