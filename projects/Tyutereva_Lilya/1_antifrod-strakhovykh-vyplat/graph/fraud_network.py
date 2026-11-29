import threading
from typing import Dict, List, Set, Tuple
import networkx as nx
from models import GraphFeatures, InsuranceClaimEvent


class FraudNetworkGraph:
    """Граф связей страховых заявок, клиентов, объектов (VIN), телефонов, счетов и СТО на базе NetworkX."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.graph = nx.Graph()
        self.fraud_nodes: Set[str] = set()

    def _entity_nodes(self, event: InsuranceClaimEvent) -> List[Tuple[str, str]]:
        return [
            (f"claim:{event.claim_id}", "claim"),
            (f"client:{event.client_id}", "client"),
            (f"object:{event.object_id}", "object"),
            (f"phone:{event.phone}", "phone"),
            (f"bank:{event.bank_account}", "bank"),
            (f"shop:{event.repair_shop_id}", "shop"),
        ]

    def register_and_extract(self, event: InsuranceClaimEvent) -> GraphFeatures:
        """Регистрирует сущности заявки в графе и вычисляет графовые признаки риска."""
        with self._lock:
            claim_node = f"claim:{event.claim_id}"
            entities = self._entity_nodes(event)

            for node_id, ntype in entities:
                if not self.graph.has_node(node_id):
                    self.graph.add_node(node_id, node_type=ntype)

            # Связываем заявку со всеми её атрибутами; для СТО используем мягкое ребро
            for node_id, ntype in entities[1:]:
                self.graph.add_edge(claim_node, node_id, relation=f"has_{ntype}")

            # Исключаем хабовые дефолтные СТО при расчёте связности мошеннических колец
            analysis_nodes = [
                n for n in self.graph.nodes
                if n != "shop:shop_default"
            ]
            sub = self.graph.subgraph(analysis_nodes)

            component = nx.node_connected_component(sub, claim_node) if claim_node in sub else {claim_node}
            comp_claims = [n for n in component if n.startswith("claim:")]
            comp_size = len(comp_claims)

            obj_node = f"object:{event.object_id}"
            shared_object_degree = max(0, self.graph.degree(obj_node) - 1) if self.graph.has_node(obj_node) else 0

            phone_node = f"phone:{event.phone}"
            bank_node = f"bank:{event.bank_account}"
            shared_phone_bank = 0
            if self.graph.has_node(phone_node):
                shared_phone_bank += max(0, self.graph.degree(phone_node) - 1)
            if self.graph.has_node(bank_node):
                shared_phone_bank += max(0, self.graph.degree(bank_node) - 1)

            prior_fraud_neighbors = sum(
                1 for n in component if n != claim_node and n in self.fraud_nodes
            )

            # Нормированный графовый риск
            risk = 0.0
            if comp_size >= 2:
                risk += min(0.35, 0.12 * (comp_size - 1))
            if shared_object_degree >= 1:
                risk += min(0.30, 0.15 * shared_object_degree)
            if shared_phone_bank >= 1:
                risk += min(0.35, 0.18 * shared_phone_bank)
            if prior_fraud_neighbors >= 1:
                risk += min(0.45, 0.25 * prior_fraud_neighbors)

            return GraphFeatures(
                connected_component_size=comp_size,
                shared_object_degree=shared_object_degree,
                prior_fraud_neighbors=prior_fraud_neighbors,
                shared_bank_or_phone_links=shared_phone_bank,
                graph_risk_score=round(min(1.0, risk), 4),
            )

    def mark_fraud(self, claim_id: str) -> None:
        with self._lock:
            self.fraud_nodes.add(f"claim:{claim_id}")

    def get_claim_subgraph(self, claim_id: str) -> Dict[str, object]:
        """Возвращает соседние сущности и связи для интерфейса расследователя (Investigator API)."""
        with self._lock:
            claim_node = f"claim:{claim_id}"
            if not self.graph.has_node(claim_node):
                return {"claim_id": claim_id, "found": False, "nodes": [], "edges": []}

            ego = nx.ego_graph(self.graph, claim_node, radius=2)
            nodes = [
                {
                    "id": n,
                    "type": self.graph.nodes[n].get("node_type", "unknown"),
                    "is_known_fraud": n in self.fraud_nodes,
                }
                for n in ego.nodes
            ]
            edges = [
                {"source": u, "target": v, "relation": d.get("relation", "linked")}
                for u, v, d in ego.edges(data=True)
            ]
            return {
                "claim_id": claim_id,
                "found": True,
                "nodes_count": len(nodes),
                "edges_count": len(edges),
                "nodes": nodes,
                "edges": edges,
            }

    def stats(self) -> Tuple[int, int]:
        with self._lock:
            return self.graph.number_of_nodes(), self.graph.number_of_edges()
