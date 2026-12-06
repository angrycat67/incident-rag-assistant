import json
from pathlib import Path

import networkx as nx


class ServiceGraph:
    def __init__(self, path: Path):
        nodes = json.loads(path.read_text(encoding="utf-8"))["nodes"]
        self.network = nx.DiGraph()
        for node in nodes:
            self.network.add_node(node["service"], team=node["team"], tier=node["tier"])
        for node in nodes:
            for dependency in node["depends_on"]:
                if dependency not in self.network:
                    raise ValueError(f"Unknown dependency: {dependency}")
                self.network.add_edge(node["service"], dependency)

    def context(self, service: str) -> dict:
        if service not in self.network:
            raise ValueError(f"Unknown service: {service}")
        node = self.network.nodes[service]
        return {"service": service, "owning_team": node["team"], "service_tier": node["tier"],
                "dependencies": list(self.network.successors(service))}

    def hops(self, service: str) -> dict[str, int]:
        self.context(service)
        return dict(nx.single_source_shortest_path_length(self.network, service, cutoff=1))
