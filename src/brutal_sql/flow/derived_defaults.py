"""Default caps for a run over a graph extended with derived nodes (M4).

Derived-node candidates are opt-in: they are built only when the caller
passes a graph extended with generate_derived_nodes. Such a run has many
more trees than the base graph, so it has its own defaults:

* DERIVED_NODE_MAX_AGGS: each derived node holds one aggregate item
  (generate_derived_nodes(graph, DERIVED_NODE_MAX_AGGS));
* DERIVED_DEFAULT_CAPS: up to 4 tables (derived nodes count toward them),
  2 attribute phrases, 2 group columns and 2 aggregates.

On joins_shop, the base DEFAULT_CAPS (5 tables) over the extended graph give
1,024,890 candidates, over MAX_CANDIDATES; DERIVED_DEFAULT_CAPS give
179,274. Both counts are after candidate_trees drops the trees where a
summary contradicts its source (ANT-90). The base pipeline's DEFAULT_CAPS are unchanged.
"""

from brutal_sql.candidates import Caps
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.graph import Graph, generate_derived_nodes

DERIVED_NODE_MAX_AGGS = 1
DERIVED_DEFAULT_CAPS = Caps(4, 2, 2, 2, MAX_CANDIDATES)


def extend_with_derived_nodes(graph: Graph) -> Graph:
    """Return a copy of graph with its derived nodes at DERIVED_NODE_MAX_AGGS.

    graph itself is never changed. Raises GraphError if graph is not a Graph
    or would get more derived nodes than generate_derived_nodes allows.
    """
    return generate_derived_nodes(graph, DERIVED_NODE_MAX_AGGS)
