"""Graph-based fraud detection using NetworkX (cycles, PageRank, fan-in/out, risk propagation)."""
from collections import deque
from typing import Any

import networkx as nx

from backend.app.ml.features import parse_fraud_label, safe_number


def _build_full_digraph(transactions: list[dict[str, Any]]) -> nx.DiGraph:
    """Construct a directed account-relationship graph across transactions."""
    graph = nx.DiGraph()
    for tx in transactions:
        src = str(tx.get("nameOrig") or "").strip()
        dst = str(tx.get("nameDest") or "").strip()
        if not src or not dst:
            continue
        amount = max(0.0, safe_number(tx, "amount"))
        is_fraud = parse_fraud_label(tx) == 1
        lvl = str(tx.get("risk_level") or "Low")
        high_risk = is_fraud or lvl in {"Critical", "High"}

        for node in (src, dst):
            if node not in graph:
                graph.add_node(node, tx_count=0, total_volume=0.0, high_risk_hits=0)
            graph.nodes[node]["tx_count"] += 1
            graph.nodes[node]["total_volume"] += amount
            if high_risk:
                graph.nodes[node]["high_risk_hits"] += 1

        if graph.has_edge(src, dst):
            edge = graph[src][dst]
            edge["weight"] += amount
            edge["count"] += 1
            edge["high_risk"] = edge["high_risk"] or high_risk
        else:
            graph.add_edge(src, dst, weight=amount, count=1, high_risk=high_risk)

    return graph


def _has_bounded_path(graph: nx.DiGraph, source: str, target: str, max_hops: int = 4) -> bool:
    """Return True if a directed path from source to target exists within max_hops."""
    if source == target:
        return True
    if source not in graph or target not in graph:
        return False
    visited = {source}
    queue = deque([(source, 0)])
    while queue:
        node, depth = queue.popleft()
        if depth >= max_hops:
            continue
        next_depth = depth + 1
        for neighbor in graph.successors(node):
            if neighbor == target:
                return True
            if neighbor not in visited:
                visited.add(neighbor)
                if next_depth < max_hops:
                    queue.append((neighbor, next_depth))
    return False


class GraphRiskContext:
    def __init__(self, transactions: list[dict[str, Any]]):
        self.graph = _build_full_digraph(transactions)
        self._cycle_cache: dict[tuple[str, str], bool] = {}
        try:
            self.pagerank = (
                nx.pagerank(self.graph, alpha=0.85, weight="weight")
                if self.graph.number_of_edges() > 0
                else {}
            )
        except Exception:
            self.pagerank = {}

    def has_cycle(self, dest: str, orig: str) -> bool:
        if orig == dest:
            return False
        key = (dest, orig)
        cached = self._cycle_cache.get(key)
        if cached is not None:
            return cached
        found = _has_bounded_path(self.graph, dest, orig, max_hops=4)
        self._cycle_cache[key] = found
        return found

    def score(self, transaction: dict[str, Any]) -> dict[str, Any]:
        return compute_graph_risk(transaction, context=self)


def create_graph_risk_context(transactions: list[dict[str, Any]]) -> GraphRiskContext:
    return GraphRiskContext(transactions)


def compute_graph_risk(
    transaction: dict[str, Any],
    all_transactions: list[dict[str, Any]] | None = None,
    context: GraphRiskContext | None = None,
) -> dict[str, Any]:
    """Compute graph-based fraud risk score (0.0-1.0) and structural signals."""
    orig = str(transaction.get("nameOrig") or "").strip()
    dest = str(transaction.get("nameDest") or "").strip()
    amount = max(0.0, safe_number(transaction, "amount"))
    old_balance = safe_number(transaction, "oldbalanceOrg")
    new_balance = safe_number(transaction, "newbalanceOrig")

    # Local balance depletion signal (when graph history is small or absent)
    depletion_signal = 0.65 if (old_balance > 0 and new_balance == 0) else (0.25 if amount > 50000 else 0.08)

    if not orig or not dest or (context is None and not all_transactions):
        return {
            "network_score": round(min(1.0, depletion_signal), 4),
            "cycle_detected": False,
            "fan_out_degree": 0,
            "fan_in_degree": 0,
            "pagerank_orig": 0.0,
            "pagerank_dest": 0.0,
            "high_risk_neighbors": 0,
            "repeat_counterparty": 0,
            "suspicious_patterns": ["Origin balance depleted"] if (old_balance > 0 and new_balance == 0) else [],
        }

    if context is not None:
        graph = context.graph
        pagerank = context.pagerank
    else:
        # Include current transaction in a temporary copy for structural analysis.
        combined = list(all_transactions)
        tx_id = str(transaction.get("id") or "")
        if not tx_id or not any(str(t.get("id") or "") == tx_id for t in combined):
            combined.append(transaction)
        graph = _build_full_digraph(combined)
        try:
            pagerank = nx.pagerank(graph, alpha=0.85, weight="weight") if graph.number_of_edges() > 0 else {}
        except Exception:
            pagerank = {}
    if orig not in graph or dest not in graph:
        return {
            "network_score": round(min(1.0, depletion_signal), 4),
            "cycle_detected": False,
            "fan_out_degree": 0,
            "fan_in_degree": 0,
            "pagerank_orig": 0.0,
            "pagerank_dest": 0.0,
            "high_risk_neighbors": 0,
            "repeat_counterparty": 0,
            "suspicious_patterns": [],
        }

    # 1. Cycle / Circular money-flow detection (dest -> ... -> orig within 4 hops)
    if orig == dest:
        cycle_detected = False
    elif context is not None:
        cycle_detected = context.has_cycle(dest, orig)
    else:
        cycle_detected = _has_bounded_path(graph, dest, orig, max_hops=4)

    # 2. Fan-out / Fan-in (smurfing / mule hub detection)
    fan_out = graph.out_degree(orig)
    fan_in = graph.in_degree(dest)

    # 3. PageRank centrality
    pr_orig = float(pagerank.get(orig, 0.0))
    pr_dest = float(pagerank.get(dest, 0.0))

    # 4. Neighbor risk propagation (1-hop neighbors of orig and dest)
    neighbors = set(graph.predecessors(orig)) | set(graph.successors(orig)) | set(graph.predecessors(dest)) | set(graph.successors(dest))
    neighbors.discard(orig)
    neighbors.discard(dest)
    high_risk_neighbors = sum(
        1 for n in neighbors if graph.nodes[n].get("high_risk_hits", 0) > 0
    )

    # 5. Repeat counterparty edge count
    edge_data = graph.get_edge_data(orig, dest) or {}
    repeat_counterparty = max(0, int(edge_data.get("count", 1)) - 1)

    # Combine graph structural signals with depletion context
    graph_risk = 0.0
    patterns: list[str] = []

    if cycle_detected:
        graph_risk += 0.35
        patterns.append("Circular fund flow / cycle detected")
    if fan_in >= 3:
        graph_risk += min(0.25, 0.08 * fan_in)
        patterns.append(f"High fan-in mule hub ({fan_in} inbound accounts)")
    if fan_out >= 3:
        graph_risk += min(0.20, 0.06 * fan_out)
        patterns.append(f"High fan-out dispersal ({fan_out} outbound accounts)")
    if high_risk_neighbors > 0:
        graph_risk += min(0.25, 0.12 * high_risk_neighbors)
        patterns.append(f"Connected to {high_risk_neighbors} high-risk peer account(s)")
    if repeat_counterparty >= 2:
        graph_risk += min(0.15, 0.05 * repeat_counterparty)
        patterns.append(f"Repeated transfers ({repeat_counterparty + 1}x) to same counterparty")

    # Blend structural graph risk with local depletion baseline
    combined_network = min(1.0, max(depletion_signal * 0.75 + graph_risk, graph_risk))

    return {
        "network_score": round(combined_network, 4),
        "cycle_detected": cycle_detected,
        "fan_out_degree": fan_out,
        "fan_in_degree": fan_in,
        "pagerank_orig": round(pr_orig, 4),
        "pagerank_dest": round(pr_dest, 4),
        "high_risk_neighbors": high_risk_neighbors,
        "repeat_counterparty": repeat_counterparty,
        "suspicious_patterns": patterns,
    }


def build_transaction_network(
    transaction: dict[str, Any],
    all_transactions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build an enriched account-relationship ego graph with graph-fraud metrics."""
    orig = str(transaction.get("nameOrig") or "UnknownOrig")
    dest = str(transaction.get("nameDest") or "UnknownDest")
    tx_id = str(transaction.get("id") or "")

    # Gather 1-hop and 2-hop related transactions
    direct = [
        tx for tx in all_transactions
        if tx.get("nameOrig") in {orig, dest} or tx.get("nameDest") in {orig, dest}
    ]
    hop_accounts = {orig, dest}
    for tx in direct:
        if tx.get("nameOrig"):
            hop_accounts.add(str(tx["nameOrig"]))
        if tx.get("nameDest"):
            hop_accounts.add(str(tx["nameDest"]))

    two_hop = [
        tx for tx in all_transactions
        if tx.get("nameOrig") in hop_accounts or tx.get("nameDest") in hop_accounts
    ]
    related = two_hop if two_hop else direct
    if not any(str(tx.get("id")) == tx_id for tx in related):
        related.insert(0, transaction)
    related = related[:18]

    node_stats: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    repeat_counterparty = 0

    for tx in related:
        src = str(tx.get("nameOrig") or "Unknown")
        dst = str(tx.get("nameDest") or "Unknown")
        amt = float(tx.get("amount") or 0)
        lvl = str(tx.get("risk_level") or "Low")
        is_current = str(tx.get("id")) == tx_id
        if src == orig and dst == dest and not is_current:
            repeat_counterparty += 1

        for acc in (src, dst):
            if acc not in node_stats:
                role = "origin" if acc == orig else "destination" if acc == dest else "peer"
                node_stats[acc] = {
                    "id": acc,
                    "label": acc,
                    "role": role,
                    "tx_count": 0,
                    "total_volume": 0.0,
                    "is_high_risk": False,
                }
            node_stats[acc]["tx_count"] += 1
            node_stats[acc]["total_volume"] = round(node_stats[acc]["total_volume"] + amt, 2)
            if lvl in {"Critical", "High"} or parse_fraud_label(tx) == 1:
                node_stats[acc]["is_high_risk"] = True

        edges.append({
            "id": str(tx.get("id")),
            "source": src,
            "target": dst,
            "amount": amt,
            "type": str(tx.get("type") or "PAYMENT"),
            "risk_level": lvl,
            "is_current": is_current,
        })

    graph_signals = compute_graph_risk(transaction, all_transactions)

    return {
        "nodes": list(node_stats.values()),
        "edges": edges,
        "metrics": {
            "connected_accounts": len(node_stats),
            "related_transactions": len(edges),
            "repeat_counterparty": repeat_counterparty,
            "cycle_detected": graph_signals["cycle_detected"],
            "fan_in_degree": graph_signals["fan_in_degree"],
            "fan_out_degree": graph_signals["fan_out_degree"],
            "high_risk_neighbors": graph_signals["high_risk_neighbors"],
            "pagerank_orig": graph_signals["pagerank_orig"],
            "pagerank_dest": graph_signals["pagerank_dest"],
            "network_risk_score": round(graph_signals["network_score"] * 100, 1),
            "suspicious_patterns": graph_signals["suspicious_patterns"],
        },
    }
