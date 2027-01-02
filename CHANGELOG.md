# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Documentation
- The guide and API reference are at https://logarithma.readthedocs.io; README, project page and PyPI
  link to them. The notes of 0.3.1 to 0.5.0 are in English now.

## [1.0.0rc1] - 2027-01-02

Release candidate for 1.0.0: `pip install --pre logarithma`. Every algorithm runs on the Rust core.
The API is meant to be final; from 1.0.0 on incompatible changes come only with a new major version (what that covers: README, "Stability").

### Breaking
- `lg.max_flow`: an edge without a capacity is unlimited, as in NetworkX. It counted as 1, so flows
  through such edges change; set `capacity=1` to keep them. If a path has only unlimited edges the
  flow is `inf`, where NetworkX raises `NetworkXUnbounded`. The flow plots show `inf` for such edges.
- `lg.kruskal_mst` takes edges of equal weight in the order of `graph.edges`, so it returns the
  edges `nx.minimum_spanning_edges` does. It used to compare the nodes, which picked other edges
  of the same total weight and raised a `TypeError` for nodes that do not compare (`1` and `"a"`).
- `lg.kruskal_mst`, `lg.prim_mst` and `lg.max_flow` raise `InvalidWeightError` for a weight or
  capacity that is NaN, not a number or out of the range of a float. NaN gave arbitrary results
  before, the others a `TypeError` or `OverflowError`. Total weights and `flow_value` are always
  Python floats (they were NumPy scalars for NumPy weights).
- `lg.max_flow` computes with floats unless every capacity is an int below about 2**96 or unlimited: flows of `Fraction`,
  NumPy or larger int capacities are floats now. With float capacities a flow can differ from
  v0.10.0's in the last digits (`0.2` where it gave `0.19999999999999996`).
- `lg.breaking_barrier_sssp` checks weights like `lg.dijkstra`: `InvalidWeightError` for NaN,
  non-numbers and ints beyond 2**53.
- Removed the helper modules `logarithma.algorithms.shortest_path.block_heap` and
  `graph_transform` (never exported from `logarithma`).

### Changed
- `lg.bfs`, `lg.bfs_path`, `lg.dfs`, `lg.dfs_path`, `lg.detect_cycle`, `lg.tarjan_scc`,
  `lg.topological_sort`, `lg.kruskal_mst`, `lg.prim_mst`, `lg.max_flow` and
  `lg.breaking_barrier_sssp` run on the Rust core. Apart from what is listed here, results are those
  of v0.10.0, order and types included; of nodes that are equal but spelled differently (`1` and
  `1.0`) another spelling may come back. Time against v0.10.0 on random graphs with 4 edges per
  node, 1k–100k nodes: spanning trees 0.17–0.28×, `tarjan_scc` and `topological_sort` 0.31–0.53×,
  `detect_cycle` 0.42–0.77×, `bfs_path` 0.52–0.70×, `bfs` 0.55–0.97×, `dfs` 0.75–1.03×, `max_flow`
  (100 and 1,000 nodes) 0.14–0.17×, `breaking_barrier_sssp` (1k and 10k) 0.022–0.025×
  (`tests/benchmarks/results/2027-01-02_v1.0_rust_port.json`).
- `lg.breaking_barrier_sssp` also takes an `lg.Graph`. The algorithm is the same, and so is its
  status: experimental, its heap D not Lemma 3.3's structure, so not in the paper's time bound.

### Fixed
- `lg.max_flow`: `flow_dict` on undirected graphs gave an edge's flow in both directions, or in
  neither when it ran against the order the edge was added in. Edges of infinite capacity were
  given no flow, and very large capacities lost small flows. The flow values were right.
- `lg.max_flow` with a path of infinite capacity returned `inf` with NaN capacities in the
  residual graph; it now stops at that path, and the flow along it is `inf`.
- `plot_kruskal_steps`, `plot_mst`, `plot_mst_comparison` and `plot_distance_heatmap` no longer fail
  for nodes that do not compare, plots show weights and distances like 123 as `123`, not `1.2e+02`, and the flow plots show an
  undirected edge whose flow runs against the order it was added in.
- `lg.topological_sort(method="kahn")` raised `NotDAGError` for a graph with parallel edges.
- `lg.bellman_ford` and `lg.bellman_ford_path` give the right answer when sums of finite weights
  leave the range of a float (weights around `1e308`). A negative cycle could go unreported, with
  distances of `-inf`; `lg.bellman_ford_path` could report one on a cycle of weight zero; and a node
  behind a distance beyond the range looked unreachable. A distance that is itself beyond the range
  is still `inf` or `-inf`, now with its predecessor and path. Graphs in
  which no sum overflows give the results they gave before. A weight of `-inf` still hides the
  negative cycles it reaches, now also when it lies behind such a distance.
- `lg.johnson` and `lg.johnson_path` likewise: such graphs gave distances of `inf` and `nan` instead
  of the distance or the `NegativeCycleError`. Two limits stay. A weight of `-inf` still
  gives `inf` and `nan`. And as before, a weight is lost next to one more than about `1e16` times
  larger, because Johnson's algorithm adds and subtracts the sums of both.
- The `NegativeCycleError` of `lg.johnson` and `lg.johnson_path` names the cycle where its `cycle`
  was an empty list, also on graphs with ordinary weights. Only rounding can still leave it empty.

### Documentation
- A guide and API reference built with Sphinx (`documentation/`, set up for Read the Docs).

### Known limits
- `lg.floyd_warshall` can give `-inf` instead of a distance around `-1e308` on a cycle of weight
  zero, and `lg.johnson` can report such a cycle as negative when weights differ by more than about
  `1e16` times (rounding). Both as in v0.10.0.

## [0.10.0] - 2026-12-30

### Breaking
- `lg.bidirectional_dijkstra` on a NetworkX graph checks weights only where the
  search reads them. A negative, NaN, non-numeric or too large weight elsewhere in the graph no
  longer raises, and nothing is read when source and target are the same node. An `lg.Graph` is
  still checked as a whole: `lg.bidirectional_dijkstra(lg.Graph(G), s, t)` keeps the old checks.
  In exchange a query no longer converts the graph: random pairs took 0.0016–0.077× the time
  of converting first, as v0.9.1 did, on random directed graphs (1k–100k nodes, 4 edges per node) and 0.19–0.79× on
  grids, and 0.21–0.33× that of `nx.bidirectional_dijkstra` in NetworkX's own Python. When the search reads
  nearly the whole graph the gain goes: between opposite corners of a grid 0.80–0.81× at 1k and 10k
  nodes and 1.43× at 100k; compile an `lg.Graph` for such queries
  (medians; `tests/benchmarks/results/2026-12-30_v0.10_lg_bidirectional.json`). Paths and distances are
  unchanged; in graphs mixing int and other weights the distance is now an int when every weight
  on the path is one and the sum is below 2**53, as in NetworkX (it was a float). In the path,
  source and target are the objects you passed and the other nodes are spelled as the first edge
  read spells them (`1` or `1.0`, equal either way); they were the graph's own node objects.

### Added
- NetworkX backend: `floyd_warshall` and `floyd_warshall_predecessor_and_distance` on a new Rust
  kernel, with NetworkX's results (values, types, predecessors, dict order, exceptions). The
  first call, conversion included, took 0.49–0.58× NetworkX's time at 8 nodes, 0.24–0.25× at 12, 0.02–0.03× at 64
  and 0.008–0.012× at 200 (random directed graph, 4 edges per node, one run,
  `tests/benchmarks/results/2026-12-28_v0.10_floyd_warshall.json`; its speed probe varied 1.10×
  up to the 200-node rows and 1.57× after the 400-node ones). With the priority setting, graphs
  under 8 nodes stay in NetworkX.
  NetworkX 3.4–3.6 compute these functions differently from 3.7 (no error on a negative cycle, a
  missing weight is the float `1.0`, another key order): the backend follows the installed
  version. Graphs with bool weights run in NetworkX, and so do, on 3.4–3.6, negative cycles,
  graphs where only some edges have the weight, and a few rare cases (float weights of zero on
  self-loops or in multigraphs, undirected views whose two directions differ).

- NetworkX backend: `astar_path` and `astar_path_length`, with NetworkX's results, errors and
  heuristic calls (same order, each made once). The heuristic stays your Python function. On a
  graph already converted a query took 0.04–0.10× NetworkX's time without a heuristic and
  0.10–0.65× with one (Euclidean, great-circle; medians over 5 pairs, grids and random geometric
  graphs of 1k–100k nodes). A first call with a heuristic would take 1.4–3× on random pairs from 10k nodes
  on, and up to 884× on near ones, so with the priority setting both functions stay in NetworkX until about one
  conversion's time has passed, like `bidirectional_dijkstra`
  (`tests/benchmarks/results/2026-12-29_v0.10_astar_backend.json`). Heuristic values that float64
  arithmetic does not reproduce (NaN, Fraction, ints beyond 2**53, ...) hand the query to NetworkX.

### Changed
- `lg.floyd_warshall` and `lg.floyd_warshall_path` run on the Rust kernel. Results and errors are
  those of the Python loop they replace: distances (floats), predecessors among equal-length
  paths, dict order, the node a `NegativeCycleError` names, and the weights accepted (whatever
  `float()` takes; NaN edges are ignored). `lg.floyd_warshall` was 35×, 61×, 93× and 115× faster than
  `nx.floyd_warshall_predecessor_and_distance` in NetworkX's own Python at 50, 100, 200 and 400 nodes
  (random directed graph, 4 edges per node; `tests/benchmarks/results/2026-12-29_v0.10_lg_floyd_warshall.json`).
- `lg.johnson` and `lg.johnson_path` run in the Rust core, the Dijkstra runs in parallel. Results
  and errors are those of the Python loops they replace: distances (floats), predecessors among
  equal-length paths, dict order, the node and cycle in a `NegativeCycleError`, and the weights
  accepted (whatever `float()` takes). `lg.johnson` was 27–30× faster than v0.9.1 and took
  0.49–0.69× the time of the Rust `lg.floyd_warshall` (500–2,000 nodes, random directed graph, 4 edges per
  node, no negative weights, 20 logical CPUs; `tests/benchmarks/results/2026-12-29_v0.10_lg_johnson.json`).
  With 100 edges per node it was 0.48–0.77× (20 logical CPUs, one run; the speed probe was 1.23× slower
  after the Floyd-Warshall runs than after Johnson's, so the gap may be smaller;
  `2026-12-29_v0.10_lg_johnson_dense.json`).
  `lg.johnson_path` now runs one Dijkstra instead of one per node: 5 ms at 2,000 nodes, where
  `lg.johnson` takes 0.45 s.
  Nodes in the results are always the graph's own node objects: when an edge was added with an
  equal key of another type (`1.0` for node `1`), predecessors used to show the edge's.
- `lg.bellman_ford` and `lg.bellman_ford_path` run in the Rust core. Results and errors are those
  of the Python loop they replace: distances, predecessors among equal-length paths, dict order,
  the cycle in a `NegativeCycleError`, and a weight that cannot be added to a float (`"3"`,
  `None`) raises only if the search reaches its edge. `lg.bellman_ford` took 0.18–0.31× the time of
  v0.9.1 and 0.23–0.52× that of `nx.bellman_ford_predecessor_and_distance` in NetworkX's own Python
  (100–100,000 nodes, random directed graph, 4 edges per node, no negative weights;
  `tests/benchmarks/results/2026-12-30_v0.10_lg_bellman_ford.json`). Differences: with several such
  weights another one may be reported first, and in a graph that also has a negative cycle the
  weight's error can come instead of the `NegativeCycleError`; distances are always Python floats, and
  `numpy.float32` weights are summed in float64 instead of being rounded at each step; nodes are
  the graph's own node objects, as in `lg.johnson`.
- `lg.astar` and `lg.astar_with_stats` run in the Rust core; the heuristic stays your Python
  function. The search reads only the neighbour lists it expands, straight from the NetworkX
  graph, without converting it. Time relative to v0.9.1's
  Python loop: 0.19–0.44× on random pairs, 0.007–0.41× on near ones; relative to
  `nx.astar_path`: 0.30–0.41× without a heuristic, 0.37–0.81× with one (Euclidean, great-circle;
  medians over 5 pairs, grids and random geometric graphs of 1k–100k nodes, one run,
  speed probe within 1.18×, `tests/benchmarks/results/2026-12-29_v0.10_lg_astar.json`). Paths, counters, errors and heuristic
  calls are those of the Python loop, except for the fix under Fixed. `distance` is now always a Python float, so weights and
  heuristic values must convert to one. Adding a `numpy.float32` weight still rounds to float32, but
  the running sum is a float64 and never decreases: graphs mixing it with other weights can differ
  in the last digits.
  The graph is read through its adjacency, as NetworkX's A* does: a subclass that overrides
  `neighbors()` or `__getitem__` no longer changes the search.
- NetworkX backend, priority setting: the time the deferred functions wait before converting a
  graph follows the machine's speed instead of being fixed in seconds. A small conversion, timed
  once per process and only when the decision depends on it (about 1 ms), gives the factor
  (limited to 0.25–8). With Windows power throttling as the slower machine the probe slowed
  down 3.1× and conversions 2.5–3.5× (`2026-12-29_v0.10_conversion_probe.json`).

### Fixed
- `lg.astar` and `lg.astar_with_stats` could return a path that was not the shortest although the
  heuristic never overestimated, when it was inconsistent (`h(u) > w(u, v) + h(v)` on some edge):
  an expanded node was never looked at again. On `0→1 1, 0→2 4, 1→2 1, 2→3 9` with `h(1) = 5` and 0
  elsewhere they returned 13 instead of 11. Such a node is now expanded again when a cheaper way to
  it turns up; `nodes_expanded` counts each time, and a very inconsistent heuristic can make the search
  much longer. A negative weight on an edge back to an expanded node can now be noticed
  (`NegativeWeightError`). `plot_astar_search` follows the same search; it now raises
  `NegativeWeightError` too and reads a multigraph's parallel edges as their minimum weight.
- `lg.floyd_warshall_path`, `lg.bellman_ford_path` and `reconstruct_path` (Floyd-Warshall) never
  returned when float rounding of weights of very different size closed a cycle of predecessors
  (`s→a 1, a→b 1e17, b→a -1e17`: 1 + 1e17 - 1e17 is 0 in float64). They now raise
  `NegativeCycleError`, as `nx.bellman_ford_path` raises `NetworkXUnbounded` on that graph.

## [0.9.1] - 2026-12-28

### Fixed
- NetworkX backend, priority setting: `bidirectional_dijkstra` (which `nx.shortest_path(G, s, t,
  weight=...)` calls) converted the whole graph for one query: on a fresh graph its first call
  took 3.1×, 18× and 147× NetworkX's time at 1k, 10k and 100k nodes (median of 5 random pairs).
  It now stays in NetworkX until the graph has a conversion that serves the call, or until about
  one conversion's wall-clock time has passed since the first such call on
  that graph, then converts; so do `single_target_shortest_path` (1.6×, 1.9×, 1.8×),
  `single_source_shortest_path_length` and `single_target_shortest_path_length`, which until now
  waited for another call to convert the graph, as `bidirectional_shortest_path` still does. For the four that walk
  the graph backwards, a conversion without the reverse arcs (or for another weight) no longer
  ends the deferral. First call now 0.87–1.20× NetworkX's time for these (median; except
  `bidirectional_shortest_path`, 1.2–1.8× of 6–317 µs); in one run, loops of 2 to 1,000 queries
  (at 100k nodes up to 100 for the two `_length` functions, 20 for `single_target_shortest_path`)
  took at most 2.7× the better of "always NetworkX" and "convert first"
  (`tests/benchmarks/results/2026-12-12_v0.9.1_first_call_final.json`,
  `2026-12-28_v0.9.1_query_loop_final.json`). An explicit `backend="logarithma"` still converts; with
  `nx.config.cache_converted_graphs = False` these functions always run in NetworkX.
- NetworkX backend: a graph view (`G.subgraph(...)`, `nx.reverse_view(G)`,
  `G.to_undirected(as_view=True)`, ...) answered from a stale conversion after the underlying
  graph changed: NetworkX caches the conversion in the view's own cache, which a change to the
  graph does not clear. The backend now converts a view on every call, and the deferred
  functions stay in NetworkX on a view (`test_view_follows_its_graph`). Present since v0.8.0.
- NetworkX backend: a copy of a graph made with `copy.deepcopy` or `pickle` carried the
  deferral clock of the original and converted on its first deferred call; it now starts its
  own (`test_copied_graph_starts_its_own_clock`).
- NetworkX backend: on a graph with a weight the core cannot use (a non-numeric weight, for
  example) after a weighted backend call, every unweighted call (`single_source_shortest_path`,
  `bidirectional_shortest_path`, unweighted centrality, ...) compiled the graph's structure again;
  it is now compiled once per graph version and reused, and the deferred functions count it as a
  conversion that serves them (`test_delegate_structure_is_compiled_once`). Present since v0.9.0.
- README: "above these sizes the first call measured faster than NetworkX" was not true of
  every function; replaced by per-family measurements on 1k–100k-node graphs, with the
  few-nodes-reached exception stated.
- `dfs`, `dfs_path` and `detect_cycle` no longer recurse: on a path longer than ~1000 nodes they
  raised `RecursionError`. The visit order is unchanged (`nx.dfs_preorder_nodes`'s), and both
  `dfs` modes return it. Swept against NetworkX on two new oracle families of 1500-3000-node
  graphs (`deep`, `deepundirected`; `tests/oracle.py`).
- `detect_cycle` finds the cycle two parallel edges form in an undirected `MultiGraph`
  (found by the new oracle check).
- Every `lg.*` algorithm raises `UnsupportedInputError` for a graph that is not a NetworkX
  graph, instead of an `AttributeError` or `TypeError` from inside. A compiled `lg.Graph` is
  still read by `dijkstra`, `dijkstra_with_path`, `dijkstra_batch` and `bidirectional_dijkstra`;
  the others now say so (`tests/unit/test_input_contract.py`). `UnsupportedInputError` is a
  `TypeError` subclass: code that caught the old `AttributeError` must catch it instead.
- `detect_cycle` no longer reports a cycle through a NaN node (a node unequal to itself).

### Added
- `scripts/dev/first_call.py`: first-call, policy and cached cost of every backend function
  against NetworkX on random sources and pairs, and (`--loop`) the cost of N queries in a row.
- `scripts/dev/bench.py` and `first_call.py` opt their process out of Windows power throttling,
  which, forced on, made NetworkX 2.1× and a first call (conversion included) 2.2× slower in one
  run (`2026-12-11_throttling_effect.json`, `scripts/dev/throttling_effect.py`), and record a
  speed probe at the start and after each algorithm (`bench.py`) or size (`first_call.py`)
  (`speed_probe_s`, `speed_drift`) so a run whose machine slowed down shows it.
- Oracle family `selfloopundirected`; `dfs_path` is now checked against the path in NetworkX's
  DFS tree.

## [0.9.0] - 2026-12-09

### Added
- NetworkX backend: the unweighted shortest-path family — `single_source_shortest_path[_length]`,
  `single_target_shortest_path[_length]`, `all_pairs_shortest_path[_length]`,
  `bidirectional_shortest_path`, `predecessor` — on a new Rust BFS kernel, with NetworkX's
  results (discovery order, first-discoverer paths, `predecessor`'s cutoff rules, exceptions and
  messages). Measured on a random directed graph, 100k nodes / 400k edges, against the same
  NetworkX function (`tests/benchmarks/results/2026-12-08_v0.9_unweighted.json`):
  `single_source_shortest_path` 2.6x faster on the first call (conversion included) and 8.2x
  on a converted graph, `predecessor` 3.0x / 9.8x, `single_source_shortest_path_length` and
  `single_target_shortest_path_length` 6.2x / 7.1x on a converted graph, the first 64 rows of
  `all_pairs_shortest_path_length` 9.0x on a converted graph.

- NetworkX backend: `betweenness_centrality` and `closeness_centrality` on a new Rust kernel,
  bit-identical to NetworkX (every option; per-source work runs in parallel and is summed in
  NetworkX's order; closeness sums with CPython's own float summation). Measured on random
  directed graphs with 4 edges per node, first call (conversion included), against NetworkX
  (`tests/benchmarks/results/2026-12-09_v0.9_centrality.json`, 20 cores): at 4,000 nodes
  `betweenness_centrality` 106x faster (weighted 179x), `closeness_centrality` 48x (with
  `distance` 123x); on one thread at 2,000 nodes 33x / 29x and 10x / 16x
  (`2026-12-09_v0.9_centrality_1thread.json`).

- NetworkX backend: the Bellman-Ford family on a new Rust kernel —
  `bellman_ford_predecessor_and_distance`, `bellman_ford_path[_length]`,
  `single_source_bellman_ford[_path[_length]]`, `all_pairs_bellman_ford_path[_length]`,
  `negative_edge_cycle`, `find_negative_cycle` and `johnson`. Negative weights run natively;
  results, predecessor order and negative-cycle exceptions match NetworkX. No speed claim yet
  (not benchmarked).
- The backend test suite (`tests/unit/test_nx_backend.py`, which compares results by `repr`:
  values, types and dict order) passes on NetworkX 3.4.2, 3.5, 3.6 and 3.7; CI runs it on each.
  On NetworkX 3.7, `closeness_centrality(sp=...)` runs NetworkX's own code.
- `lg.DirectedGraphRequiredError` (a `GraphError` and `TypeError`), raised by algorithms that
  need a directed graph.

### Changed (breaking)
- `topological_sort` on an undirected graph raises `DirectedGraphRequiredError`; it raised
  `UndirectedGraphRequiredError`, whose message said the opposite. Code that catches
  `GraphError` or `TypeError` is unaffected; code that catches `UndirectedGraphRequiredError`
  around `topological_sort` must catch `DirectedGraphRequiredError` instead.
- `breaking_barrier_sssp` on an undirected graph raises `DirectedGraphRequiredError` (was an
  `AttributeError`).

### Changed
- With the priority setting (`NETWORKX_BACKEND_PRIORITY=logarithma`), the unweighted functions
  above now run on the backend too, and the conversion they make stays in
  `G.__networkx_cache__`. `bidirectional_shortest_path`, `single_source_shortest_path_length`
  and `single_target_shortest_path_length` stay in NetworkX until the graph is converted:
  a conversion costs more than NetworkX's answer (first call: `single_source_shortest_path_length`
  about 1.0-1.1x NetworkX's time, `single_target_shortest_path_length` 2x, `bidirectional_shortest_path`
  146-402x; `2026-12-08_v0.9_unweighted.json`).
- `lg.Graph(G)` on a directed graph also snapshots the predecessor order of `G.pred`, so
  backward searches on it match NetworkX exactly; building one takes ~1.5x longer (100k nodes:
  0.11 s -> 0.17 s, `2026-12-08_v0.9_graph_conversion_with_pred.json`).
- A multigraph edge whose key dict was emptied in place (`G._adj[u][v].clear()`) raises
  `InvalidWeightError` in `lg.Graph`; the backend hands such graphs to NetworkX.
- `max_flow` on a `MultiGraph` / `MultiDiGraph` raises `UnsupportedInputError` (as NetworkX
  does; was a bare `TypeError`).
- `closeness_centrality` and `johnson` on the backend respond to Ctrl+C between batches.
- Small-graph thresholds now follow measurements: the unweighted functions run on the backend
  from 96 nodes (was 64: at 64 nodes the first call measured 1.11x NetworkX's time); Dijkstra
  stays at 64 and centrality at 16 (`2026-12-09_v0.9_small_graph_threshold.json`,
  `2026-12-09_v0.9_centrality_small_graphs.json`).

### Removed
- `logarithma.algorithms.shortest_path.block_heap.BlockHeap` (not exported, but listed as a key
  component in 0.8.0's README): it deviated from Lemma 3.3. Its replacement `PullHeap` has only
  the lemma's interface (Insert / BatchPrepend / Pull), on a binary heap with lazy deletion.

### Fixed
- **Wrong results after a weighted call (since 0.8.0).** On the same NetworkX graph, a call
  with `weight="weight"` (or another attribute) followed by a call with `weight=None` reused
  the cached weighted conversion and answered the weighted question — e.g.
  `dijkstra_path_length(G, 0, 2, weight=None)` returned 12 instead of 2, and
  `negative_edge_cycle(G, weight=None)` could return `True`. Every weighted backend function now
  runs on a conversion made for the weight it is asked for.
- On NetworkX 3.6 and later, 0.8.0's Dijkstra `paths` dicts were keyed in a different order than
  NetworkX's (3.6 keys them in settle order; values and paths were right), and
  `bidirectional_dijkstra` could pick a different equal-length path on float-weight ties.
  Both now follow the installed NetworkX version.
- `negative_edge_cycle` on the backend: a negative self-loop lost in float arithmetic
  (`-1e-20`) or of weight `-inf` now counts as a negative cycle, and undirected graphs with
  `-inf` weights give NetworkX's answer.
- `bellman_ford_predecessor_and_distance` on the backend defaulted to `heuristic=True`
  (NetworkX: `False`); only direct calls to the backend module were affected.
- Building all Bellman-Ford paths (`single_source_bellman_ford`, `all_pairs_bellman_ford_path`)
  allocated and cleared an n-sized buffer for every target; one buffer is now reused.
- `bfs_path(G, s, target=0)` ignored the target: node `0` was treated as "no target".
- `astar`, `astar_with_stats`, `johnson` and `prim_mst` read a `MultiGraph`'s parallel edges as
  weight 1; they now use the minimum parallel weight, as NetworkX does. `johnson` on a
  `MultiDiGraph` also kept the last parallel edge instead of the lightest.
- `prim_mst` and `johnson` raised `TypeError` on equal weights between nodes of different types
  (e.g. `1` and `"a"`).
- `breaking_barrier_sssp` on a `MultiDiGraph` used the last-added parallel edge instead of the
  lightest.
- **`breaking_barrier_sssp` returned wrong distances or missed reachable nodes** on ~0.2% of
  random graphs (present since at least 0.6). Root cause: a condition not in the paper skipped
  Algorithm 3 line 21 (re-inserting pulled nodes a partial sub-call did not complete) whenever
  Pull had emptied the heap. Fixed by the rewrite in the next entry, whose evidence covers it.
- **`breaking_barrier_sssp` now follows the paper** (Algorithms 1–3, Assumption 2.1 in every
  comparison, heap value and bound; Castro et al.'s correction to Remark 3.8, arXiv:2511.03007;
  B' = B when D empties, per §3.1 step 5 and Lemma 3.9; logarithms base 2). Removed: an extra
  propagation sweep not in the paper and two patches it needed. Evidence: oracle 1,000 seeds ×
  9 families with the paper's parameters and five forced (k, t) settings, no failure; the paper's
  invariants (disjoint U_i, |P| ≤ |W|/k, Lemma 3.9's |U| ≤ 4k·2^{lt}) hold in every run (`2026-12-09_v0.9_breaking_barrier_ops_faithful.json`); 66–71× slower than NetworkX's Dijkstra at 1,000–8,000 nodes,
  time ≈ n^1.10 (`2026-12-09_v0.9_breaking_barrier_faithful.json`; before: 335–767×, ≈ n^1.63). The heap D (`PullHeap`) has Lemma 3.3's
  interface, not its structure: the paper's time bound is not claimed. `BlockHeap` was removed.
- On a directed `lg.Graph` built with `lg.Graph(G)`, `bidirectional_dijkstra` could choose a
  different equal-length path than NetworkX (0.8.0 known issue); now it matches.
- Pickling an `lg.Graph` (and `lg.Graph.to_networkx()`) kept arc order only within each row of
  the source; neighbour and predecessor order are now kept exactly.
- `all_pairs_*` with a small `cutoff` on a large graph no longer pays O(nodes) per worker for
  search state (1M nodes, 64 sources, cutoff 1: 73 ms -> 7 ms).

## [0.8.0] - 2026-12-08

**Faster shortest paths for NetworkX, with identical results.** logarithma is now a NetworkX
backend: the Dijkstra family runs on the Rust core and returns NetworkX's results (values,
types, equal-length path choice, exceptions). `lg.Graph` compiles a graph once for repeated
queries; `lg.dijkstra_batch` runs many sources in parallel.

### Known issues
Tracked as strict-xfail repros in `tests/unit/test_known_bugs.py`:
- `breaking_barrier_sssp` (experimental) returns wrong distances / misses reachable nodes on a
  small fraction of graphs, and raises `AttributeError` (not a `GraphError`) on undirected input.
- `bfs_path(G, s, target=0)` ignores a target node equal to `0`.
- `topological_sort` on an undirected graph raises `UndirectedGraphRequiredError`, whose message
  says the opposite.
- Multigraph edge weights are still read incorrectly (no error) by `astar`, `johnson` and
  `prim_mst` (the Dijkstra family, `bellman_ford`, `floyd_warshall` and `kruskal_mst` are correct).
- `prim_mst` raises `TypeError` on mixed-type node labels with equal edge weights.

### Changed (breaking)
- NetworkX 3.4+ required (was 3.2+): the backend relies on `nx.config.backend_priority.algos`.
- Integer edge weights beyond 2**53 (not exact as float64) are rejected with `InvalidWeightError`
  by the `lg.*` Dijkstra functions; the NetworkX backend hands such graphs to NetworkX.
- `dijkstra`, `dijkstra_with_path` and `bidirectional_dijkstra` run on the Rust core and follow
  NetworkX semantics exactly (same settle order, same path among equal-length paths; checked on
  2,100 random graphs against `nx.single_source_dijkstra*` / `nx.bidirectional_dijkstra`):
  - unreachable nodes are omitted from results (were `float('inf')` / `[]`);
  - distances have NetworkX's types: ints when every weight is an int, floats when every weight
    is a float (a source is the int `0`); graphs mixing int and float weights get floats;
  - negative weights are rejected anywhere in the graph (`NegativeWeightError`), not only on
    reachable edges; NaN / non-numeric weights raise `InvalidWeightError`.
- New optional parameters: `weight=` (all three), `cutoff=` (`dijkstra`, `dijkstra_with_path`).
  All three accept a NetworkX graph or an `lg.Graph`.

### Added
- **NetworkX backend** (`backend="logarithma"` or `NETWORKX_BACKEND_PRIORITY=logarithma`) for
  `single_source_dijkstra[_path][_length]`, `multi_source_dijkstra[_path][_length]`,
  `dijkstra_path[_length]`, `bidirectional_dijkstra` and `all_pairs_dijkstra[_path][_length]`:
  same results, types and exceptions as NetworkX. Run by NetworkX itself: negative weights,
  mixed int/float or non-native numeric weights, graphs under 64 nodes, and weight functions
  (with the priority setting). `lg.Graph` objects can be passed to these NetworkX functions
  directly; one compiled with another `weight` is refused, never silently used. On a directed
  `lg.Graph` built by the user, `bidirectional_dijkstra` may choose another equal-length path
  than NetworkX (distances equal); calls on the NetworkX graph match exactly. Requires
  NetworkX >= 3.4.
- `dijkstra_batch(G, sources)`: many single-source runs in parallel on all cores, GIL released.
- Speed (100k nodes / 400k edges, vs `nx.single_source_dijkstra_path_length`; JSON in
  `tests/benchmarks/results/`): backend first call incl. conversion 3.6x, later calls on the
  same graph 12.7x, 64 sources via `dijkstra_batch` 32x. Search state is reused per `lg.Graph`,
  so a query costs O(nodes reached): nearby point-to-point queries stay cheap on large graphs.
  Results are returned as NetworkX-ordered dicts, which costs part of the raw kernel speed.
- `lg.Graph`: immutable CSR snapshot of any NetworkX graph (incl. multigraphs and views), built
  in the Rust core. Weight semantics match NetworkX (`data.get(weight, 1)`, minimum over parallel
  edges); neighbour order follows `G.adj`. Converting 100k nodes / 400k edges takes ~0.11 s.
- `InvalidWeightError` (`GraphError`, `ValueError`): NaN or non-numeric edge weight.
- `UnsupportedInputError` (`GraphError`, `TypeError`): input of an unsupported kind (not a NetworkX
  graph, `weight` that is not an attribute name).
- All logarithma exceptions can be pickled (multiprocessing, joblib).

### Changed
- README / PyPI description / documentation site lead with the positioning "Faster shortest paths
  for NetworkX, with identical results." and measured numbers; `llms.txt` added. Claims about
  `breaking_barrier_sssp` ("first Python implementation", "surpasses Dijkstra") replaced by its
  actual status (experimental).

### Fixed
- `dijkstra_with_path(G, s, target=0)` ignored a target equal to `0`.
- `dijkstra` / `dijkstra_with_path` raised `TypeError` on mixed-type node labels.
- Multigraph edge weights were read incorrectly by the Dijkstra family.
- `plot_shortest_path_comparison` unpacked the `dijkstra_with_path` dict into its keys.
- `plot_graph_interactive` failed with plotly 6 (`titleside` / `titlefont_size` were removed).
- `examples/visualization/01` and `02` crashed (plotly 6; `dijkstra_with_path` / `bfs_path` /
  `bfs` result shapes); all example scripts run again.

## [0.7.0] - 2026-12-08

Infrastructure release: new build system and CI ahead of the Rust core (v0.8.0).
No algorithm changed behaviour.

### Known issues
Tracked as strict-xfail repros in `tests/unit/test_known_bugs.py`; fixes land with the
Rust core in v0.8.0.
- `breaking_barrier_sssp` returns wrong distances / misses reachable nodes on ~0.1–0.3% of
  random graphs, and raises `AttributeError` (not a `GraphError`) on undirected input.
- `dijkstra_with_path(G, s, target=0)` and `bfs_path(G, s, target=0)` ignore a target node equal to `0`.
- `dijkstra`, `dijkstra_with_path` and `prim_mst` raise `TypeError` on mixed-type node labels
  with tied distances / weights.
- Multigraphs: edge weights are read incorrectly (no error).
- `topological_sort` on an undirected graph raises `UndirectedGraphRequiredError`, whose message
  says the opposite ("requires an undirected graph"); a directed-graph error class is planned.

### Changed (breaking)
- The `fast` extra (`pip install "logarithma[fast]"`) no longer exists (Cython tier removed).
- Build backend is now maturin with a Rust extension (`logarithma._core`, abi3, Python ≥3.12).
  Prebuilt wheels: Linux x86_64/aarch64 (manylinux + musllinux), Windows x64, macOS x86_64/arm64.
  Algorithms still run in Python; they move to the Rust core from v0.8.0. Installing from source
  (or on platforms without a wheel) needs a Rust toolchain.
- Python 3.12+ required (was 3.8+); minimum NumPy 1.26, NetworkX 3.2 — matches current
  NetworkX/NumPy/SciPy support windows.

### Fixed
- `utils.generate_tree_graph` crashed on NetworkX ≥ 3.4 (`nx.random_tree` was removed);
  now uses `nx.random_labeled_tree` when available.
- Documentation examples (README, index.html) that used wrong result keys or arguments:
  `max_flow` → `flow_value`, MST → `mst_edges`, `generate_random_graph(edge_probability=...)`,
  `validate_graph(G, requirements)`; now checked by `tests/unit/test_docs.py`.
- README Quick Start used `result['path']` / `result['distance']`; the API returns
  `result['paths'][target]` / `result['distances'][target]`.

### Added
- Test CI on Linux/Windows × Python 3.12/3.14, including an oracle sweep vs NetworkX.
- Differential test harness (`tests/oracle.py`), known-bug repros, `scripts/dev/check.py`
  gate and `scripts/dev/bench.py` scaling benchmark.

### Removed
- Optional Cython acceleration (`logarithma[fast]`, `setup_ext.py`, `*.pyx`): never shipped in
  wheels, and superseded by the Rust core. `breaking_barrier_sssp` runs in pure Python until its
  Rust rewrite.
- Stale `requirements.txt` / `requirements-dev.txt` (conda environment dumps); dependencies
  live in `pyproject.toml`.

## [0.6.0] - 2026-04-06

### Added

- **Cython acceleration for `breaking_barrier_sssp`** (optional, fallback to pure Python)
  - `block_heap.pyx` — Cython port of BlockHeap (Lemma 3.3): cdef classes, C-level double arithmetic
  - `breaking_barrier_core.pyx` — Cython core: `_should_relax` as `cdef inline nogil`, `_find_pivots`, `_base_case`, `_bmssp` with typed memoryviews (`double[::1]`, `Py_ssize_t[::1]`)
  - `setup_ext.py` — standalone build script: `python setup_ext.py build_ext --inplace`
  - `pyproject.toml` optional dep: `pip install "logarithma[fast]"` pulls Cython
  - Automatic fallback: pure Python runs unchanged when `.pyd/.so` not present

### Changed

- **`breaking_barrier.py` — pure-Python tier optimizations (v0.6.0)**
  - Node ID mapping: all original nodes mapped to contiguous integers `0..n-1` — eliminates `repr()` calls in hot-path tiebreaking (was ~11% of total runtime)
  - `dist_est`, `pred`, `alpha` switched from `dict` to pre-allocated `list` — O(1) index vs dict lookup, removes `.get()` overhead
  - `_should_relax` uses integer comparison (`u < pred[v]`) instead of `repr(u) < repr(pred.get(v))`

- **`graph_transform.py` — NetworkX overhead reduction**
  - `to_constant_degree` collects all nodes/edges into plain lists first, then calls `add_nodes_from` + `add_weighted_edges_from` once — avoids per-edge NetworkX `add_edge` overhead

### Performance (sparse graphs, m ≈ 2n)

| n | v0.5.0 vs Dijkstra | v0.6.0 vs Dijkstra | Improvement |
|---|---|---|---|
| 500 | 99x | 75x | ~24% faster |
| 1000 | 129x | 26x | **~5x faster** |
| 2000 | 162x | 21x | **~7x faster** |

### Updated
- `__version__` → `"0.6.0"`
- `pyproject.toml` version → `"0.6.0"`, added `[fast]` optional dependency

---

## [0.5.0] - 2026-04-06

### Added

- **Breaking the Sorting Barrier SSSP** — main goal completed
  - `breaking_barrier_sssp(graph, source)` — O(m log^{2/3} n) deterministic SSSP
  - Duan, Mao, Mao, Shu, Yin (2025) — arXiv:2504.17033v2
  - Directed graphs, non-negative real weights
  - First Python implementation to break Dijkstra's Ω(n log n) sorting barrier
  - *Correction (2027): this version could return wrong distances and was not in the paper's time
    bound. The distances are right since 0.9.0; the bound is still not met.*

- **New data structures** (`src/logarithma/algorithms/shortest_path/`)
  - `block_heap.py` — BlockHeap (Lemma 3.3): D0/D1 block-linked-list, Insert/BatchPrepend/Pull
  - `graph_transform.py` — `to_constant_degree()` + `map_distances_back()` (Frederickson 1983)

- **Assumption 2.1 + tiebreaking** (`breaking_barrier.py`)
  - `_should_relax()` — lexicographic tuple comparison (distance, alpha, node)
  - `pred[]` + `alpha[]` maps — deterministic predecessor forest
  - W-sweep propagation — edge relaxation for the constant-degree transform

- **1 new visualization function** (24 in total)
  - `plot_breaking_barrier_result(graph, source, distances, ...)` — distance gradient colouring, target path highlight

- **99 new unit tests** (281 in total)
  - `tests/unit/test_breaking_barrier.py` (63 tests) — verification against Dijkstra
  - `tests/unit/test_graph_transform.py` (36 tests) — constant-degree transform

- **Benchmark script**
  - `tests/benchmarks/benchmark_breaking_barrier.py` — Dijkstra vs breaking_barrier_sssp, n scaling, plot support

### Updated
- `__version__` → `"0.5.0"`
- Public API: `lg.breaking_barrier_sssp` available at top level
- `plot_breaking_barrier_result` added to the visualization module

---

## [0.4.0] - 2026-03-31

### Added

- **MST algorithms** (`src/logarithma/algorithms/mst/`)
  - `kruskal_mst(graph, weight='weight')` — Kruskal's MST with Union-Find (path compression + union by rank), O(E log E)
  - `prim_mst(graph, start=None, weight='weight')` — Prim's MST with a min-heap, O(E + V log V)
  - Both return a spanning forest on a disconnected graph; `num_components` reports the number of components

- **Network Flow** (`src/logarithma/algorithms/network_flow/`)
  - `max_flow(graph, source, sink, capacity='capacity', method='edmonds_karp')` — Edmonds-Karp algorithm, O(V·E²)
  - `method='ford_fulkerson'` is accepted as an alias
  - Returns the residual graph, flow_dict and flow_value
  - Directed and undirected graph support

- **Graph Properties** (`src/logarithma/algorithms/graph_properties/`)
  - `tarjan_scc(graph)` — Tarjan's SCC algorithm, iterative implementation, O(V+E)
  - `topological_sort(graph, method='dfs')` — DFS (post-order) and Kahn (BFS/in-degree) methods, O(V+E)
  - Both with directed and undirected graph support

- **2 new exceptions** (`exceptions.py`)
  - `NotDAGError` — topological_sort applied to a cyclic graph; the cycle found is in the `.cycle` attribute
  - `UndirectedGraphRequiredError` — an undirected-only algorithm applied to a directed graph
  - `validate_undirected()` validator helper added

- **7 new visualization functions** (23 in total)
  - `plot_mst(graph, mst_result, algorithm, ...)` — MST edges green/thick, non-MST grey
  - `plot_mst_comparison(graph)` — Kruskal and Prim side by side
  - `plot_kruskal_steps(graph, max_steps)` — Kruskal step by step (one subplot per step)
  - `plot_flow_network(graph, flow_result, source, sink)` — colour coding for saturated/partial/empty edges
  - `plot_flow_paths(graph, flow_result, source, sink)` — active flow paths (width ∝ flow)
  - `plot_scc(graph, scc_result, show_condensation)` — a different colour per SCC; optional condensation DAG
  - `plot_topological_order(graph, order, layout='layered')` — left-to-right alignment, rank numbers

- **70 new unit tests** (182 in total)
  - `tests/unit/test_kruskal.py` (14 tests)
  - `tests/unit/test_prim.py` (15 tests)
  - `tests/unit/test_max_flow.py` (14 tests)
  - `tests/unit/test_tarjan_scc.py` (12 tests)
  - `tests/unit/test_topological_sort.py` (15 tests)

- **3 new example files**
  - `examples/mst_examples.py`
  - `examples/network_flow_examples.py`
  - `examples/graph_properties_examples.py`

### Updated
- `__version__` → `"0.4.0"`
- Public API: `lg.kruskal_mst`, `lg.prim_mst`, `lg.max_flow`, `lg.tarjan_scc`, `lg.topological_sort` available at top level
- `NotDAGError`, `UndirectedGraphRequiredError` added to the top-level exports

---

## [0.3.3] - 2026-03-31

### Added
- **Algorithm-specific visualization module** (`src/logarithma/visualization/shortest_path_viz.py`)
  - `plot_astar_search` — colour coding for expanded (closed set) / open set nodes, optional heuristic value labels
  - `plot_bellman_ford_result` — negative edges dashed red, a distance label on every node, target path highlight
  - `plot_negative_cycle` — cycle nodes/edges in thick red, total cycle weight in the title
  - `plot_bidirectional_search` — forward (blue) / backward (green) frontier, meeting point (yellow), overlap (purple)
  - `plot_shortest_path_comparison` — Dijkstra / A\* / Bidirectional Dijkstra compared side by side
  - Internal `_astar_trace`, `_bidirectional_trace` helpers (collect step-by-step data without touching the public API)

- **DFS tree visualization** (`src/logarithma/visualization/traversal_viz.py`)
  - `plot_dfs_tree` — tree edges (black), back edges (dashed red), cross/forward edges (dashed grey, DiGraph)
  - Node colour: source=green, cycle node=red, others a blue gradient by depth
  - `show_discovery_finish=True`: discovery/finish timestamps (parenthesis theorem)
  - `show_depth=True`: recursion depth label
  - The visit order is shown as text at the bottom

- **`_get_layout()` helper** (`graph_plotter.py`)
  - All visualization files use the shared layout dict through this helper (DRY)

- **New example file** (`examples/visualization/04_algorithm_specific_viz.py`)
  - 6 demos: A\* search, Bellman-Ford, negative cycle, BiDijkstra, comparison, DFS tree

### Updated
- `graph_plotter.py` — repeated layout dicts removed from `plot_graph`, `plot_shortest_path`, `plot_traversal`, `plot_graph_interactive`; they use `_get_layout()`
- `visualization/__init__.py` — 6 new functions exported (16 functions in total)
- `CLAUDE.md`, `README.md`, `docs/ALGORITHM_ROADMAP.md` — visualization and error handling documentation updated

## [0.3.2] - 2026-03-30

### Added
- **Centralized error handling** (`src/logarithma/algorithms/exceptions.py`)
  - Exception hierarchy: `GraphError` (base) → `EmptyGraphError`, `NodeNotFoundError`, `NegativeWeightError`, `NegativeCycleError`, `InvalidModeError`
  - Every exception subclasses both `GraphError` and `ValueError` — backward compatible
  - The `NegativeCycleError.cycle` attribute carries the list of cycle nodes
  - 4 validator helpers: `validate_graph`, `validate_source`, `validate_target`, `validate_weight`
  - All algorithms (Dijkstra, A\*, Bellman-Ford, BiDijkstra, BFS, DFS) moved to this structure

- **New example files** (`examples/basic_usage/`)
  - `04_astar_examples.py` — A\* heuristic comparison, grid pathfinding, stats
  - `05_bellman_ford_examples.py` — negative weights, using NegativeCycleError
  - `06_bidirectional_dijkstra_examples.py` — large graph benchmark, BiDijkstra vs Dijkstra

### Updated
- Exception imports of all algorithm modules moved to `exceptions.py`
- `__init__.py` — all exception classes exported at top level
- `index.html` version updated

## [0.3.1] - 2026-03-30

### Fixed
- PyPI badge URL updated in README.md
- GitHub Pages `index.html` version label updated to v0.3.1

## [0.3.0] - 2026-03-30

### Added
- **A\* Algorithm** (`astar`, `astar_with_stats`)
  - Heuristic-guided shortest path — optimal with admissible heuristic
  - Three built-in heuristics: `euclidean_heuristic`, `manhattan_heuristic`, `haversine_heuristic`
  - `zero_heuristic` degenerates A* to Dijkstra (baseline comparison)
  - `astar_with_stats` returns diagnostic node-expansion counts
  - Supports directed and undirected graphs
  - 31 unit tests

- **Bellman-Ford Algorithm** (`bellman_ford`, `bellman_ford_path`)
  - Supports directed graphs with negative-weight edges
  - `NegativeCycleError` (ValueError subclass) raised with reconstructed cycle
  - Early-termination optimisation when no relaxation occurs in a pass
  - `bellman_ford_path` convenience wrapper with path reconstruction
  - Documents the undirected + negative-weight → always 2-cycle constraint
  - 32 unit tests

- **Bidirectional Dijkstra** (`bidirectional_dijkstra`)
  - Simultaneous forward/backward search for point-to-point queries
  - Backward search on DiGraph follows reversed edges (predecessors)
  - ~2× fewer node expansions vs standard Dijkstra (Pohl 1971 criterion)
  - Supports directed and undirected graphs, non-negative weights
  - 23 unit tests

### Fixed
- `dijkstra_with_path`: unreachable nodes now included in `paths` dict with
  value `[]` instead of being silently omitted

### Updated
- Public API (`__init__.py`): all new algorithms exported at top level
- Version bumped to `0.3.0`
- `ALGORITHM_ROADMAP.md`, `DEVELOPMENT.md`, `CLAUDE.md` updated to reflect
  v0.3.0 completions

## [0.2.0] - 2026-01-31

### Added
- **Graph Traversal Algorithms**
  - BFS (Breadth-First Search) with path finding
  - DFS (Depth-First Search) with recursive and iterative implementations
  - Cycle detection for directed and undirected graphs

- **Comprehensive Utils Module**
  - **Graph Generators**: 9 functions for creating various graph types
    - Random graphs, grid graphs, complete graphs, trees, etc.
  - **Validators**: 8 functions for graph property validation
    - Connectivity checks, DAG validation, negative weight detection, etc.
  - **Converters**: 8 functions for graph format conversion
    - Adjacency matrix, edge list, adjacency list conversions
  - **Metrics**: 9 functions for graph analysis
    - Density, degree statistics, diameter, clustering coefficient, etc.

- **Examples and Documentation**
  - Example scripts for Dijkstra, BFS/DFS, and utils module
  - Benchmark framework for performance testing
  - Comprehensive documentation updates

### Improved
- **Dijkstra Algorithm Enhancements**
  - Added support for directed graphs (nx.DiGraph)
  - Negative weight validation with proper error handling
  - Enhanced error messages for missing nodes
  - Improved docstrings with detailed examples
  - Better time complexity documentation (O(E + V log V))

- **Test Coverage**
  - Expanded Dijkstra tests from 2 to 17+ test cases
  - Added edge case testing (disconnected graphs, single nodes, etc.)
  - Comprehensive error handling tests

- **Code Quality**
  - Removed debug print statements for production readiness
  - Added type hints throughout the codebase
  - Improved module organization and imports
  - Better docstring coverage

### Documentation
- Updated README with v0.2.0 features
- Created comprehensive development guides
- Added algorithm roadmap for future implementations
- Documented the Breaking the Sorting Barrier SSSP (2025) as primary goal

## [0.1.0] - 2024-06-XX

### Added
- Initial release
- Basic Dijkstra's shortest path algorithm
- NetworkX integration
- PyPI package setup
