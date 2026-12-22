from multiprocessing.context import get_spawning_popen

from pandas.compat.numpy.function import validate_min

from project.grid_models.nodes import Node


def initialize_nodes(node_data_list: list, bidding_time: int,  grid_type: str = "dist") -> list:
    nodes = []
    node_id_list = get_nodes_id_list()
    for node_data in node_data_list:
        node = Node(
            node_id=node_data["node_id"],
            type=node_data["type"],
            v_base=node_data["v_base"],
            v_setpoint=node_data["v_setpoint"],
            is_slack=node_data.get("Slack", 0),
            v_min=node_data["v_min"],
            v_max=node_data["v_max"],
            gs=node_data["gs"],
            bs=node_data["bs"],
            p_gen=node_data.get("p_gen", []),
            q_gen=node_data.get("q_gen", []),
            p_load=node_data.get("p_load", []),
            q_load=node_data.get("q_load", []),
            hours=bidding_time,
            grid_type=grid_type,
        )
        node_id_list['Node'] = node_id_list['Node'] + 1
        nodes.append(node)

    return nodes


def get_nodes_id_list() -> dict:
    """Get nodes id list."""
    return {
        "Node": 0,
    }
