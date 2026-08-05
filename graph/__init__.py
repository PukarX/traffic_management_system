"""Road-network graph construction for the Kathmandu traffic control project.

The graph is the *static* spatial backbone consumed by the TGNN feature
extractor: nodes are the controlled approach lane-groups, edges are traffic
connectivity (within-intersection conflict edges + between-intersection road
edges). Dynamic traffic state is kept OUT of the graph and travels through the
environment's observation space instead.
"""
