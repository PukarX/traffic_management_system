"""
SB3-compatible TGNN feature extractor (Temporal Graph Neural Network).

Pipeline (per observation step):
    1. Reshape the flat history obs ``(T, N, F)`` and encode each node's
       per-step features with a small MLP.
    2. Temporal encoding: a GRU runs over the T-step history for every node,
       producing a per-node embedding that fuses the traffic time series.
    3. Spatial encoding: GAT message passing over the static road graph
       (lane-group nodes, intra-TLS cliques + inter-TLS road edges) so each
       node sees the traffic state of its road-neighbours.
    4. Per-TLS mean-pooling over each signal's ``lanes_per_tls`` lane-group
       nodes, then flatten -> policy features.

The observation ends with the per-TLS green-phase validity mask; it is sliced
off and not consumed here (the env already enforces it in ``step``).
"""

from __future__ import annotations

import os

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from stable_baselines3.common.torch_layers import BaseFeaturesExtractor
from torch_geometric.nn import GATConv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_GRAPH = os.path.join(ROOT, "results/road_graph.json")


class TGNFeatureExtractor(BaseFeaturesExtractor):
    def __init__(self, observation_space, features_dim: int | None = None,
                 graph_path: str = DEFAULT_GRAPH, history_steps: int = 10,
                 n_phases: int = 4, hidden: int = 32, temporal_hidden: int = 32,
                 gat_heads: int = 2):
        from graph.road_graph import load_graph  # local import: keep SB3 import light

        graph = load_graph(graph_path)
        self.n_tls = len(graph.tls_ids)
        self.n_nodes = graph.n_nodes
        self.history_steps = int(history_steps)
        self.n_phases = int(n_phases)

        obs_size = observation_space.shape[0]
        self.mask_len = self.n_tls * self.n_phases
        self.feat_len = obs_size - self.mask_len
        per_step = self.feat_len // (self.history_steps * self.n_nodes)
        if per_step * self.history_steps * self.n_nodes != self.feat_len:
            raise ValueError(
                f"obs_size={obs_size} not consistent with history={self.history_steps} "
                f"x nodes={self.n_nodes} x feats + mask={self.mask_len}"
            )
        self.n_feats = int(per_step)

        out_dim = hidden * gat_heads
        super().__init__(observation_space, int(self.n_tls * out_dim))

        # node index -> TLS index (for the per-TLS mean-pool)
        node_tls = [graph.tls_ids.index(t) for t, _ in graph.node_lanes]
        self.register_buffer("node_tls", torch.tensor(node_tls, dtype=torch.long))

        # edge_index (+ self-loops for GAT stability)
        edges = graph.edge_index
        edge_seen = set()
        edge_set = []
        for e in list(edges) + [(i, i) for i in range(self.n_nodes)]:
            if e not in edge_seen:
                edge_seen.add(e)
                edge_set.append(e)
        self.register_buffer(
            "edge_index",
            torch.tensor(edge_set, dtype=torch.long).t().contiguous(),
        )
        self.register_buffer(
            "edge_attr",
            torch.tensor(graph.edge_attr, dtype=torch.float32) if graph.edge_attr
            else torch.empty(0, 3),
        )

        self.fc_in = nn.Linear(self.n_feats, hidden)
        self.temporal = nn.GRU(hidden, temporal_hidden, batch_first=False)
        self.gat = GATConv(temporal_hidden, hidden, heads=gat_heads,
                           concat=True, add_self_loops=False, dropout=0.0)

    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        batch = obs.size(0)
        hist = obs[:, :self.feat_len]
        hist = hist.view(batch, self.history_steps, self.n_nodes, self.n_feats)
        # (T, B*N, F) for the temporal GRU
        hist = hist.permute(1, 0, 2, 3).reshape(
            self.history_steps, batch * self.n_nodes, self.n_feats
        )
        h = F.relu(self.fc_in(hist))
        out, _ = self.temporal(h)
        node_emb = out[-1].view(batch, self.n_nodes, -1)  # (B, N, temporal_hidden)

        gat_out = []
        for b in range(batch):
            e = F.relu(self.gat(node_emb[b], self.edge_index))  # (N, hidden*heads)
            gat_out.append(e)
        gat_out = torch.stack(gat_out, dim=0)  # (B, N, out_dim)

        # per-TLS mean-pool: onehot (N, n_tls) -> weighted sum / counts
        onehot = F.one_hot(self.node_tls, num_classes=self.n_tls).float()
        counts = onehot.sum(dim=0).clamp(min=1.0)  # (n_tls,)
        pooled = torch.matmul(gat_out.transpose(1, 2), onehot.unsqueeze(0).expand(batch, -1, -1)) / counts  # (B, out_dim, n_tls)
        pooled = pooled.transpose(1, 2).reshape(batch, -1)  # (B, n_tls * out_dim)
        return pooled
