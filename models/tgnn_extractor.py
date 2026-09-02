"""
SB3-compatible TGNN feature extractor (Temporal Graph Neural Network).

Pipeline (per forward pass):
    1. Reshape the flat history obs ``(B, T*N*F + mask)`` →
       ``(T, B*N, F)`` and encode each node per step with a small MLP.
    2. Temporal encoding: a single-layer GRU runs over the T-step sequence for
       every node, giving a per-node embedding that fuses the traffic time series.
    3. Spatial encoding: GAT message passing over the static road graph.
       Batched via torch_geometric.data.Batch — all B graphs are stacked into one
       large disconnected graph and processed in a single GATConv call instead of
       the original Python loop, eliminating B sequential kernel launches.
    4. Per-TLS mean-pooling over each signal's lane-group nodes → flatten.

Backward-compatibility note
---------------------------
Models saved before the LayerNorm / residual additions (e.g. the defense zips)
were trained without ``ln_in``, ``ln_temporal``, ``ln_gat``, or ``res_proj``.
Set ``use_layer_norm=False`` (the default) to match those checkpoints exactly.
Set ``use_layer_norm=True`` when training fresh — it improves stability.
"""

from __future__ import annotations

import os

import torch
import torch.nn as nn
import torch.nn.functional as F
from stable_baselines3.common.torch_layers import BaseFeaturesExtractor
from torch_geometric.data import Batch, Data
from torch_geometric.nn import GATConv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_GRAPH = os.path.join(ROOT, "results/road_graph.json")


class TGNFeatureExtractor(BaseFeaturesExtractor):
    """
    Temporal Graph Neural Network feature extractor for SB3 PPO.

    Args:
        observation_space:  gym Box space, shape (obs_dim,).
        graph_path:         Path to road_graph.json.
        history_steps:      Temporal window length (default 10).
        n_phases:           Action phases per TLS (default 4).
        hidden:             MLP / GAT per-head hidden dim (default 32).
        temporal_hidden:    GRU hidden dim (default 32).
        gat_heads:          GAT attention heads (default 2).
        use_layer_norm:     Add LayerNorm + residual connection (default False).
                            Must be False when loading pre-trained defense zips.
                            Set True for new training runs.
    """

    def __init__(
        self,
        observation_space,
        features_dim: int | None = None,   # overridden internally
        graph_path: str = DEFAULT_GRAPH,
        history_steps: int = 10,
        n_phases: int = 4,
        hidden: int = 32,
        temporal_hidden: int = 32,
        gat_heads: int = 2,
        use_layer_norm: bool = False,       # False = matches existing .zip files
    ):
        from graph.road_graph import load_graph

        graph = load_graph(graph_path)
        self.n_tls         = len(graph.tls_ids)
        self.n_nodes       = graph.n_nodes
        self.history_steps = int(history_steps)
        self.n_phases      = int(n_phases)
        self.use_layer_norm = bool(use_layer_norm)

        obs_size = observation_space.shape[0]
        self.mask_len = self.n_tls * self.n_phases
        self.feat_len = obs_size - self.mask_len
        per_step = self.feat_len // (self.history_steps * self.n_nodes)
        if per_step * self.history_steps * self.n_nodes != self.feat_len:
            raise ValueError(
                f"obs_size={obs_size} is not consistent with "
                f"history={self.history_steps} × nodes={self.n_nodes} × feats "
                f"+ mask={self.mask_len}.  Check graph_path matches the env."
            )
        self.n_feats = int(per_step)
        out_dim = hidden * gat_heads

        super().__init__(observation_space, int(self.n_tls * out_dim))

        # ── Buffers ───────────────────────────────────────────────────────
        node_tls = [graph.tls_ids.index(t) for t, _ in graph.node_lanes]
        self.register_buffer("node_tls",
                             torch.tensor(node_tls, dtype=torch.long))

        edge_seen: set = set()
        edge_list = []
        for e in list(graph.edge_index) + [(i, i) for i in range(self.n_nodes)]:
            if e not in edge_seen:
                edge_seen.add(e)
                edge_list.append(e)
        self.register_buffer(
            "edge_index",
            torch.tensor(edge_list, dtype=torch.long).t().contiguous(),
        )
        self.register_buffer(
            "edge_attr",
            torch.tensor(graph.edge_attr, dtype=torch.float32)
            if graph.edge_attr else torch.empty(0, 3),
        )

        # ── Layers ────────────────────────────────────────────────────────
        self.fc_in   = nn.Linear(self.n_feats, hidden)
        self.temporal = nn.GRU(hidden, temporal_hidden, batch_first=False)
        self.gat      = GATConv(
            temporal_hidden, hidden, heads=gat_heads,
            concat=True, add_self_loops=False, dropout=0.0,
        )

        # Optional additions — only present when use_layer_norm=True.
        # Keeping them out of the module when False means the state_dict
        # exactly matches checkpoints trained without them.
        if self.use_layer_norm:
            self.ln_in       = nn.LayerNorm(hidden)
            self.ln_temporal = nn.LayerNorm(temporal_hidden)
            self.ln_gat      = nn.LayerNorm(out_dim)
            self.res_proj    = (
                nn.Linear(hidden, temporal_hidden)
                if hidden != temporal_hidden else nn.Identity()
            )

    # ── forward ───────────────────────────────────────────────────────────────
    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        batch_size = obs.size(0)

        # 1. Reshape: (B, T*N*F) → (T, B*N, F)
        hist = obs[:, :self.feat_len]
        hist = hist.view(batch_size, self.history_steps, self.n_nodes, self.n_feats)
        hist = hist.permute(1, 0, 2, 3).reshape(
            self.history_steps, batch_size * self.n_nodes, self.n_feats
        )

        # 2. Per-step MLP
        h_mlp = F.relu(self.fc_in(hist))                      # (T, B*N, hidden)
        if self.use_layer_norm:
            h_mlp = self.ln_in(h_mlp)

        # 3. Temporal GRU
        gru_out, _ = self.temporal(h_mlp)                     # (T, B*N, temporal_hidden)
        last = gru_out[-1]                                     # (B*N, temporal_hidden)
        if self.use_layer_norm:
            last = self.ln_temporal(last + self.res_proj(h_mlp[-1]))

        node_emb = last.view(batch_size, self.n_nodes, -1)    # (B, N, temporal_hidden)

        # 4. Batched GAT via torch_geometric.data.Batch
        data_list = [
            Data(x=node_emb[b], edge_index=self.edge_index)
            for b in range(batch_size)
        ]
        big   = Batch.from_data_list(data_list)
        gat_x = F.relu(self.gat(big.x, big.edge_index))       # (B*N, out_dim)
        if self.use_layer_norm:
            gat_x = self.ln_gat(gat_x)
        gat_out = gat_x.view(batch_size, self.n_nodes, -1)    # (B, N, out_dim)

        # 5. Per-TLS mean-pool
        onehot = F.one_hot(self.node_tls, num_classes=self.n_tls).float()
        counts = onehot.sum(dim=0).clamp(min=1.0)
        pooled = (
            torch.matmul(
                gat_out.transpose(1, 2),
                onehot.unsqueeze(0).expand(batch_size, -1, -1),
            ) / counts
        )                                                      # (B, out_dim, n_tls)
        return pooled.transpose(1, 2).reshape(batch_size, -1) # (B, n_tls*out_dim)
