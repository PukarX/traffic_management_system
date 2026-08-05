"""
Temporal Graph Network (TGN) for traffic state encoding.
Captures spatial (graph) and temporal (memory) dependencies across intersections.
Used as feature extractor before the RL policy network.
"""

import torch
import torch.nn as nn
from torch_geometric.nn import GATConv


class TrafficMemory(nn.Module):
    """Node memory module — stores temporal state per intersection."""

    def __init__(self, n_nodes, memory_dim):
        super().__init__()
        self.memory = nn.Parameter(
            torch.zeros(n_nodes, memory_dim), requires_grad=False
        )
        self.gru = nn.GRUCell(memory_dim, memory_dim)

    def update(self, node_ids, messages):
        current = self.memory[node_ids]
        updated = self.gru(messages, current)
        self.memory.data[node_ids] = updated.detach()
        return updated

    def get(self, node_ids):
        return self.memory[node_ids]

    def reset(self):
        self.memory.data.zero_()


class TGNEncoder(nn.Module):
    """
    TGN-style encoder:
    1. Retrieve node memories
    2. Combine with current traffic features
    3. Run GAT message passing for spatial context
    4. Update node memories
    """

    def __init__(self, n_nodes, node_feat_dim, memory_dim=64, hidden_dim=128, out_dim=64, n_heads=4):
        super().__init__()
        self.memory = TrafficMemory(n_nodes, memory_dim)

        # Project input features + memory to hidden
        self.feat_proj = nn.Linear(node_feat_dim + memory_dim, hidden_dim)

        # GAT layers for spatial message passing
        self.gat1 = GATConv(hidden_dim, hidden_dim // n_heads, heads=n_heads, dropout=0.1)
        self.gat2 = GATConv(hidden_dim, out_dim, heads=1, concat=False, dropout=0.1)

        # Message generator for memory update
        self.msg_proj = nn.Linear(out_dim, memory_dim)

        self.act = nn.ELU()
        self.norm1 = nn.LayerNorm(hidden_dim)
        self.norm2 = nn.LayerNorm(out_dim)

    def forward(self, x, edge_index, node_ids=None):
        """
        x: [N, node_feat_dim] — current traffic features
        edge_index: [2, E] — road graph connectivity
        node_ids: which nodes to update (default: all)
        Returns: [N, out_dim] node embeddings
        """
        n = x.size(0)
        if node_ids is None:
            node_ids = torch.arange(n, device=x.device)

        # Retrieve memories
        mem = self.memory.get(node_ids)

        # Combine features + memory
        h = torch.cat([x, mem], dim=-1)
        h = self.act(self.feat_proj(h))
        h = self.norm1(h)

        # Spatial message passing
        h = self.act(self.gat1(h, edge_index))
        h = self.norm2(self.gat2(h, edge_index))

        # Update memory with new embeddings
        messages = self.msg_proj(h)
        self.memory.update(node_ids, messages)

        return h


class TGNFeatureExtractor(nn.Module):
    """
    Wraps TGNEncoder as a Stable-Baselines3 compatible feature extractor.
    Flattens node embeddings for the RL policy head.
    """

    def __init__(self, n_nodes, node_feat_dim, edge_index, memory_dim=64, out_dim=64):
        super().__init__()
        self.encoder = TGNEncoder(n_nodes, node_feat_dim, memory_dim, out_dim=out_dim)
        self.register_buffer("edge_index", edge_index)
        self.features_dim = n_nodes * out_dim

    def forward(self, x):
        # x: [batch, n_nodes * node_feat_dim]
        batch = x.size(0)
        n_nodes = self.encoder.memory.memory.size(0)
        node_feat_dim = x.size(-1) // n_nodes
        x = x.view(batch, n_nodes, node_feat_dim)

        out = []
        for i in range(batch):
            emb = self.encoder(x[i], self.edge_index)
            out.append(emb.flatten())
        return torch.stack(out)
