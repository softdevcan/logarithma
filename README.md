# Logarithma

> Faster shortest paths and centrality for NetworkX, with identical results.

[![Documentation](https://readthedocs.org/projects/logarithma/badge/?version=latest)](https://logarithma.readthedocs.io/)
[![PyPI version](https://img.shields.io/pypi/v/logarithma.svg)](https://pypi.org/project/logarithma/)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**Use logarithma when your NetworkX code spends time in shortest paths or centrality.** Install
it and set `NETWORKX_BACKEND_PRIORITY=logarithma`: the same NetworkX calls (Dijkstra, BFS and
Bellman-Ford families, Johnson, Floyd-Warshall, A*, betweenness and closeness centrality) run on a Rust core and
return the same distances, the same path among equal-length paths, the same floats and the same
exceptions — NetworkX's own shortest-path, betweenness and closeness test suites pass on it.

| 100k nodes, 400k edges | vs `nx.single_source_dijkstra_path_length` |
|---|---|
| backend, first call (conversion included) | **3.6× faster** |
| backend, later calls on the same graph (NetworkX caches the conversion) | **12.7× faster** |
| 64 sources in parallel (`lg.dijkstra_batch` on an `lg.Graph`) | **32× faster** |

<sub>Windows, CPython 3.12, one 20-core machine (the batch row uses all cores); raw data in
`tests/benchmarks/results/`. Reproduce with `python scripts/dev/bench.py`.</sub>

Centrality, random directed graph with 4,000 nodes, first call (conversion included):
`betweenness_centrality` **106× faster** than NetworkX (weighted 179×), `closeness_centrality`
**48×** (with `distance` 123×), on 20 cores; on one thread at 2,000 nodes 33× / 29× and
10× / 16× (`2026-12-09_v0.9_centrality*.json`).

logarithma also ships its own implementations of other classic algorithms (A*, Bellman-Ford,
Floyd-Warshall, Johnson, BFS/DFS, MST, max-flow, SCC, topological sort), all on the Rust core, visualization helpers, and an experimental implementation of Duan et al.'s (2025) "Breaking the Sorting Barrier" SSSP.

## Installation

```bash
pip install logarithma
```

With visualization support:

```bash
pip install logarithma[viz]
```

Prebuilt wheels (with the compiled Rust core) are published for Linux x86_64/aarch64,
Windows x64 and macOS x86_64/arm64. On other platforms, and when installing from source,
pip builds the Rust core: install a Rust toolchain first (https://rustup.rs).

**Requirements:** Python 3.12+, NumPy ≥ 1.26, NetworkX ≥ 3.4

**Stability:** from 1.0.0 on logarithma follows [semantic versioning](https://semver.org): the
functions in `logarithma.__all__`, `lg.Graph`, the exceptions and the NetworkX backend change
incompatibly only in a new major version, and so do the function signatures of `logarithma.utils`
and `logarithma.visualization` (what the plots look like may change). Not covered: `breaking_barrier_sssp` (experimental),
names starting with an underscore, which of several equally good answers a function picks where
its documentation does not say, and following NetworkX when NetworkX itself changes.

## Quick Start

```python
import logarithma as lg
import networkx as nx

G = nx.Graph()
G.add_edge('A', 'B', weight=4)
G.add_edge('A', 'C', weight=2)
G.add_edge('B', 'C', weight=1)
G.add_edge('C', 'D', weight=8)

# Shortest distances from A
distances = lg.dijkstra(G, 'A')
# {'A': 0, 'C': 2, 'B': 3, 'D': 10}

# Shortest path to D
result = lg.dijkstra_with_path(G, 'A', 'D')
print(result['paths']['D'])      # ['A', 'C', 'D']
print(result['distances']['D'])  # 10
```

## Faster NetworkX shortest paths

logarithma registers itself as a [NetworkX backend](https://networkx.org/documentation/stable/reference/backends.html).
Keep your NetworkX code; shortest-path and centrality functions run on logarithma's Rust core
and return the same results — same distances with the same types (ints for integer weights),
same path among equal-length paths, same dict order, same exceptions:

```python
import networkx as nx

roads = nx.DiGraph()
roads.add_edge('s', 'a', weight=1)
roads.add_edge('a', 't', weight=2)
roads.add_edge('s', 't', weight=5)

# one call
nx.dijkstra_path(roads, 's', 't', backend='logarithma')   # ['s', 'a', 't']

# every call (or set the environment variable NETWORKX_BACKEND_PRIORITY=logarithma)
nx.config.backend_priority.algos = ['logarithma']
nx.single_source_dijkstra_path_length(roads, 's')          # {'s': 0, 'a': 1, 't': 3}
nx.config.backend_priority.algos = []
```

Supported (NetworkX ≥ 3.4; tested on 3.4, 3.5, 3.6 and 3.7):
- Dijkstra: `single_source_dijkstra[_path][_length]`, `multi_source_dijkstra[_path][_length]`,
  `dijkstra_path[_length]`, `bidirectional_dijkstra`, `all_pairs_dijkstra[_path][_length]`.
- Unweighted (weights ignored): `single_source_shortest_path[_length]`,
  `single_target_shortest_path[_length]`, `all_pairs_shortest_path[_length]`,
  `bidirectional_shortest_path`, `predecessor`.
- Bellman-Ford (negative weights run natively): `bellman_ford_predecessor_and_distance`,
  `bellman_ford_path[_length]`, `single_source_bellman_ford[_path][_length]`,
  `all_pairs_bellman_ford_path[_length]`, `negative_edge_cycle`, `find_negative_cycle`,
  `johnson`.
- Floyd-Warshall (negative weights run natively): `floyd_warshall`,
  `floyd_warshall_predecessor_and_distance`. First call, conversion included: 0.24–0.25×
  NetworkX's time at 12 nodes, 0.02–0.03× at 64, 0.008–0.012× at 200
  (`tests/benchmarks/results/2026-12-28_v0.10_floyd_warshall.json`, one run).
- A*: `astar_path`, `astar_path_length`; the heuristic stays your Python function. On a graph
  already converted: 0.04–0.10× NetworkX's time without a heuristic, 0.10–0.65× with one
  (`tests/benchmarks/results/2026-12-29_v0.10_astar_backend.json`, one run). A single query on a
  fresh graph is usually faster in NetworkX, so the priority setting converts only after
  repeated queries. The heuristic must not change the graph while it runs: the backend reads its
  converted copy.
- Centrality: `betweenness_centrality` (all options: `k`/`seed` sampling, `endpoints`,
  `normalized`, `weight`) and `closeness_centrality` (`u`, `distance`, `wf_improved`) — the same
  floats bit for bit, computed in parallel on all cores (limit with `RAYON_NUM_THREADS=<n>`).

Generic entry points such as `nx.shortest_path` / `nx.shortest_path_length` reach the backend
only through the priority setting, not with `backend="logarithma"`.

The first call on a graph converts all of it; later calls reuse the conversion. On random
directed graphs of 1,000–100,000 nodes (4 edges per node), the first call with
`backend="logarithma"`, conversion included, took this share of NetworkX's time (the `raw`
column: median over 5 random sources or source–target pairs; all-pairs functions, `johnson` and
`negative_edge_cycle` one run, all-pairs and `johnson` at 1,000 nodes only). With the priority
setting these functions convert the same way; their `policy` medians differ from these by at most
0.07. Measured on one machine (Windows 11, 20 cores, CPython 3.12, NetworkX 3.7) in one run,
`tests/benchmarks/results/2026-12-12_v0.9.1_first_call_final.json`; reproduce with
`python scripts/dev/first_call.py --save --name v0.9.1_first_call_final`. The file's speed
probe, a fixed NetworkX workload, varied 1.12× over the run.

| Functions | First call (`raw`) | Later calls (`cached`) |
|---|---|---|
| Dijkstra single-, multi-source and all-pairs | 0.06–0.40× | 0.06–0.30× |
| Bellman-Ford family, `johnson`, negative cycles | 0.13–0.25× | 0.02–0.21× |
| `dijkstra_path[_length]` | 0.44–1.09× | 0.06–0.12× |
| `single_source_shortest_path`, `predecessor`, `all_pairs_shortest_path[_length]` | 0.16–1.12× | 0.14–0.57× |

Five functions measured about NetworkX's time or more at all three sizes, conversion included:
`bidirectional_dijkstra` 3.1×, 18× and 147× at 1k, 10k and 100k nodes,
`bidirectional_shortest_path` 37×, 114× and 1,877×, `single_target_shortest_path[_length]`
1.6–2.1× and `single_source_shortest_path_length` 1.0–1.2×. With the priority setting these
run in NetworkX until the graph has a conversion that serves the call. All but
`bidirectional_shortest_path`, which only uses a conversion another call made, also convert the
graph themselves once about one conversion's worth of wall-clock time has passed since the first
such call on it; idle time between calls counts too. Their first call took 0.87–1.20× NetworkX's
time (median; `bidirectional_shortest_path`, which NetworkX answers in 6–317 µs, 1.2–1.8×). In
one run of loops of 2, 5, 20, 100, 250 and 1,000 queries (at 100k nodes up to 100 for
`single_source_shortest_path_length` and `single_target_shortest_path_length`, 20 for
`single_target_shortest_path`), the policy took at most 2.7× the better of "always NetworkX" and
"convert first"; a single query NetworkX answers in under 10 µs took up to 4.8× (under 20 µs
more) (`2026-12-28_v0.9.1_query_loop_final.json`, speed probe within 1.22×; reproduce with
`python scripts/dev/first_call.py --loop --loop-n 1 2 5 20 100 250 1000 --loop-cap 2 --repeat 3
--save --name v0.9.1_query_loop_final`).

The deferral time is an estimate in seconds (`CONVERT_SECONDS_PER_ITEM`, measured on the machine
above) scaled to the machine that runs: when the decision depends on it, the backend converts a
100-node graph a few times, once per process (about 1 ms on the machine above), and compares.
With Windows power throttling as the slower machine, that probe took 3.1× longer and real
conversions 2.5–3.5× (1k to 100k nodes, `2026-12-29_v0.10_conversion_probe.json`). A slowdown that
starts after the probe is not seen. With `nx.config.cache_converted_graphs = False`
these functions always run in NetworkX, since every call would pay the conversion again. After
another backend call has converted the graph, `single_source_shortest_path_length` takes
0.16–0.25× NetworkX's time. The four that walk the graph backwards also need the reverse arcs,
so since v0.9.1 a conversion without them no longer ends their deferral: 0.9–1.5×
(`bidirectional_shortest_path` 2.3–3.1×; `prewarmed` column). An explicit
`backend="logarithma"` always converts, and so does the first call of any other backend
function, except `astar_path[_length]`, deferred too (see above); an `lg.Graph` needs none.

A query that touches little of a large graph — a source with no or few out-edges, a small
`cutoff`, a nearby target — is answered by NetworkX in microseconds, while the backend's first
call still converts the whole graph: up to about 1,150× NetworkX's time on such a query at 10k
nodes with the priority setting, and 4,300× for `bidirectional_shortest_path` at 100k nodes with
an explicit `backend="logarithma"` (the `policy_max` and `raw_max` columns of
`2026-12-12_v0.9.1_first_call_final.json`).

- Run by NetworkX itself, transparently: negative weights in the Dijkstra family and weighted
  centrality, graphs mixing int and float weights (a missing weight counts as the int `1`),
  weights of other numeric types (Fraction, Decimal, numpy scalars), and, with the priority
  setting, small graphs: under 64 nodes (96 for the unweighted functions, 16 for
  centrality, 8 for Floyd-Warshall; an explicit `backend="logarithma"` converts these too). The backend's first call measured
  faster than NetworkX from 48 nodes for Dijkstra and from 16 for centrality; `single_source_shortest_path`
  measured slightly faster at 96 nodes in that run, but 1.12× and 1.05× NetworkX's time at 1,000
  and 10,000 nodes in the table's (`tests/benchmarks/results/2026-12-09_v0.9_small_graph_threshold.json`,
  `2026-12-09_v0.9_centrality_small_graphs.json`); the Bellman-Ford family shares the 64-node
  threshold, measured only from 1,000 nodes (table above). For Floyd-Warshall
  also: bool weights and, on NetworkX 3.4–3.6, negative cycles and graphs where only some edges
  have the weight. Weight *functions* are
  run by NetworkX when you use the priority setting; with an explicit `backend="logarithma"`
  NetworkX raises `NotImplementedError`, as for any backend.
- NetworkX caches the converted graph in `G.__networkx_cache__`, so repeated calls skip the
  conversion. Change the graph through its methods (`G.add_edge(u, v, weight=...)`), not by
  editing `G[u][v]["weight"]` in place — or call `G.__networkx_cache__.clear()` afterwards;
  this is NetworkX's rule for every backend. NetworkX notes each cache hit with a warning;
  silence it with `nx.config.warnings_to_ignore.add("cache")`.
- Keys and path nodes are the graph's own node objects. NetworkX echoes the object you pass as
  the source, so a source given as an equal object of another type (`np.int64(1)` for node `1`)
  comes back as `np.int64(1)` from NetworkX and as `1` from the backend.

For repeated queries without NetworkX's dispatch, compile once with `lg.Graph`. It keeps the
neighbour order of `G.adj` and, for a directed graph, the predecessor order of `G.pred`, so
NetworkX functions called on it return exactly what they return on `G` (a pickled `lg.Graph`
keeps both orders too).

```python
import logarithma as lg

g = lg.Graph(roads)                      # Rust CSR snapshot of roads
lg.dijkstra(g, 's')                      # {'s': 0, 'a': 1, 't': 3}
lg.dijkstra_batch(g, ['s', 'a'])         # many sources in parallel
```

## Algorithms

### Shortest Path

**Dijkstra** — `O((V + E) log V)`, non-negative weights, directed & undirected

```python
distances = lg.dijkstra(G, source='A')
result = lg.dijkstra_with_path(G, source='A', target='D')
```

**A\* (A-Star)** — heuristic-guided, optimal with admissible heuristic; runs on the Rust core, the heuristic stays your Python function

```python
from logarithma import astar, euclidean_heuristic, manhattan_heuristic, haversine_heuristic

H = nx.Graph()
H.add_weighted_edges_from([('A', 'B', 3), ('B', 'C', 4), ('A', 'C', 10)])
pos = {'A': (0, 0), 'B': (3, 0), 'C': (3, 4)}
result = astar(H, 'A', 'C', heuristic=euclidean_heuristic(pos))
print(result['distance'])  # 7.0
print(result['path'])      # ['A', 'B', 'C']
```

`lg.astar` reads the NetworkX graph directly, without converting it, so a single query gains too:
0.30–0.41× `nx.astar_path`'s time without a heuristic, 0.37–0.81× with one
(grids and random geometric graphs, 1k–100k nodes, one run, speed probe within 1.18×, `tests/benchmarks/results/2026-12-29_v0.10_lg_astar.json`).

**Bellman-Ford** — `O(V·E)`, supports negative-weight edges and cycle detection; runs on the Rust core

```python
from logarithma import bellman_ford, bellman_ford_path, NegativeCycleError

DG = nx.DiGraph()
DG.add_edge('A', 'B', weight=4)
DG.add_edge('B', 'C', weight=-3)

result = bellman_ford(DG, 'A')
# distances: {'A': 0.0, 'B': 4.0, 'C': 1.0}

try:
    bellman_ford(graph_with_cycle, 'A')
except NegativeCycleError as e:
    print(e.cycle)  # reconstructed cycle nodes
```

**Bidirectional Dijkstra** — simultaneous forward/backward search for point-to-point queries

```python
result = lg.bidirectional_dijkstra(G, source='A', target='D')
print(result['distance'])
print(result['path'])
```

> On a NetworkX graph it reads only the nodes the search reaches, without converting the graph, and checks weights only there. For many queries on one graph, pass an `lg.Graph`.

**Floyd-Warshall** — `O(V³)`, all-pairs shortest paths, negative weights; runs on the Rust core

```python
result = lg.floyd_warshall(G)
print(result['distances']['A']['D'])   # shortest distance A→D

path = lg.floyd_warshall_path(G, 'A', 'D')
print(path)   # ['A', 'C', 'D']
```

> **When to use:** All-pairs distances on dense graphs (E ≈ V²). Graph diameter, transitive closure, distance matrices.

**Johnson's** — `O(V(V + E) log V)` with the binary heap used here, all-pairs shortest paths for sparse graphs; runs on the Rust core

```python
result = lg.johnson(G)
print(result['distances']['A']['D'])

path = lg.johnson_path(G, 'A', 'D')
print(path)   # ['A', 'C', 'D']
```

> **When to use:** All-pairs distances on sparse graphs (E ≪ V² / log V), especially with negative weights. Asymptotically faster than Floyd-Warshall when the graph is sparse: at 500–2,000 nodes and 4 edges per node (random directed graph, no negative weights, 20 logical CPUs) `lg.johnson` took 0.49–0.69× the time of `lg.floyd_warshall` (`2026-12-29_v0.10_lg_johnson.json`). For a single pair, `lg.johnson_path` runs one Dijkstra, not one per node.

**Breaking the Sorting Barrier SSSP** — directed graphs, non-negative weights (paper's bound:
`O(m log²/³ n)`)

**Experimental.** An implementation (Rust) of Duan, Mao, Mao, Shu, Yin (2025) — arXiv:2504.17033v2,
whose algorithm breaks Dijkstra's sorting barrier asymptotically. Since 0.9.0 it follows Algorithms
1–3 and Assumption 2.1 of the paper, with Castro et al.'s correction (arXiv:2511.03007), and returns
the same distances as Dijkstra on every graph of the oracle sweep (1,000 random graphs in each
of 9 families, up to 40 nodes, with the paper's parameters and with (k, t) forced to five settings)
and of the unit tests (12 graphs of 500–1,000 nodes). Its heap D has Lemma 3.3's interface but not its block
structure, so it does not run in the paper's time bound. For study, not speed: use `lg.dijkstra` for
real work.

```python
import networkx as nx
import logarithma as lg

G = nx.DiGraph()
G.add_edge('s', 'A', weight=2)
G.add_edge('s', 'B', weight=5)
G.add_edge('A', 'C', weight=1)
G.add_edge('B', 'C', weight=2)

distances = lg.breaking_barrier_sssp(G, 's')
# {'s': 0.0, 'A': 2.0, 'B': 5.0, 'C': 3.0}   (lg.* functions return floats)
```

**Performance** (random directed graphs with 4 edges per node, `tests/benchmarks/results/2027-01-02_v1.0_rust_port.json`):
1.8×, 1.6× and 1.2× the time of NetworkX's Python Dijkstra at n = 1,000, 10,000 and 100,000; the Rust
version takes 0.022–0.025× the time of v0.10.0's Python one (1,000 and 10,000 nodes). With the paper's
parameters, from n = 1,000 to 64,000 (n' = 8,000 to 512,000 nodes after the constant-degree
transform), edge relaxations per transformed node stay between 8.0 and 8.7, but k = 2 and l = 3
throughout, so this cannot show a log factor; with (k, t) forced to (4, 3) they rise from 10.5 to
17.9 as l goes from 4 to 7 (n = 500 to 64,000, `2027-01-02_v1.0_breaking_barrier_ops_rust_kt43.json`). The paper's invariants (disjoint U_i, |P| ≤ |W|/k,
Lemma 3.9's |U| ≤ 4k·2^{lt}) hold in every run (`2027-01-02_v1.0_breaking_barrier_ops_rust.json`, `scripts/dev/bb_ops.py`). None of this
is the paper's bound; the heap's operations are O(log n) each. Independent implementations also
measure the algorithm slower than Dijkstra in practice (Castro et al., arXiv:2511.03007).

### Graph Traversal

These functions, and the spanning-tree, flow and graph-property ones below, run on the Rust core and
read the NetworkX graph directly. Time against v0.10.0's Python versions and against NetworkX's
functions, on random graphs with 4 edges per node (best of 3, one run, speed probe within 1.16×,
`tests/benchmarks/results/2027-01-02_v1.0_rust_port.json`, `scripts/dev/v1_port.py`):

| 1k / 10k / 100k nodes | vs v0.10.0 | vs NetworkX |
|---|---|---|
| `bfs` | 0.55 / 0.64 / 0.97× | 0.55 / 0.62 / 1.04× |
| `bfs_path` | 0.52 / 0.52 / 0.70× | 1.04 / 1.07 / 1.17× |
| `dfs` | 0.75 / 0.85 / 1.03× | 0.35 / 0.39 / 0.63× |
| `detect_cycle` (acyclic graph) | 0.42 / 0.45 / 0.77× | 0.32 / 0.37 / 0.65× |
| `tarjan_scc` | 0.31 / 0.31 / 0.53× | 0.38 / 0.38 / 0.70× |
| `topological_sort` | 0.32 / 0.37 / 0.52× | 0.34 / 0.38 / 0.59× |
| `kruskal_mst` | 0.17 / 0.22 / 0.28× | 0.12 / 0.14 / 0.14× |
| `prim_mst` | 0.18 / 0.23 / 0.22× | 0.21 / 0.26 / 0.16× |
| `max_flow` (100 / 100 / 1,000 nodes, against `edmonds_karp`) | 0.14 / 0.14 / 0.17× | 0.21 / 0.21 / 0.22× |

**BFS** and **DFS** with path reconstruction and cycle detection:

```python
# BFS — shortest path by edge count
distances = lg.bfs(G, source='A')
result = lg.bfs_path(G, source='A', target='D')

# DFS — traversal order, path finding, cycle detection
visited = lg.dfs(G, source='A')                    # order of a recursive DFS, without recursion
path = lg.dfs_path(G, source='A', target='D')

has_cycle, cycle = lg.detect_cycle(G)
```

### Utils

34 utility functions across 4 categories:

```python
from logarithma.utils import (
    # Generators
    generate_random_graph, generate_grid_graph, generate_scale_free_graph,
    # Validators
    is_connected, is_dag, has_negative_weights, validate_graph,
    # Converters
    to_adjacency_matrix, from_edge_list, to_graphml,
    # Metrics
    graph_density, diameter, graph_summary,
)

G = generate_random_graph(n=100, edge_probability=0.1, weighted=True, seed=42)
print(graph_summary(G))
# {'nodes': 100, 'edges': 474, 'density': 0.0957..., 'average_degree': 9.48, ...}
```

### MST (Minimum Spanning Tree)

**Kruskal** — `O(E log E)`, Union-Find; picks the same edges as `nx.minimum_spanning_edges`

```python
result = lg.kruskal_mst(G)
print(result['mst_edges'])     # [(u, v, weight), ...]
print(result['total_weight'])
print(result['num_components'])  # 1 = spanning tree, >1 = spanning forest
```

**Prim** — `O((V + E) log V)`, min-heap based

```python
result = lg.prim_mst(G, start='A')
```

### Network Flow

**Edmonds-Karp max flow** — `O(V·E²)`, deterministic

```python
result = lg.max_flow(G, source='s', sink='t')
print(result['flow_value'])   # total max flow
print(result['flow_dict'])    # flow on each edge
```

> An edge without a capacity is unlimited, as in NetworkX. If a path has only such edges, the flow is `inf` (NetworkX raises `NetworkXUnbounded`).

### Graph Properties

**Tarjan SCC** — `O(V+E)`, iterative, returns SCCs in reverse topological order

```python
sccs = lg.tarjan_scc(G)      # List[List[node]]
for scc in sccs:
    print(scc)
```

**Topological Sort** — `O(V+E)`, DFS or Kahn method

```python
from logarithma import NotDAGError

order = lg.topological_sort(G, method='dfs')    # or 'kahn'

try:
    order = lg.topological_sort(cyclic_graph)
except NotDAGError as e:
    print(e.cycle)   # detected cycle
```

### Visualization

24 visualization functions — requires `pip install logarithma[viz]`.

**General graph plotting:**
```python
from logarithma.visualization import plot_graph, plot_shortest_path, plot_traversal

plot_graph(G, layout='spring', title='My Graph')
plot_shortest_path(G, path, title='Shortest Path')
plot_traversal(G, visited_order, title='BFS Traversal')
```

**Algorithm-specific visualizations:**
```python
from logarithma.visualization import (
    plot_astar_search,              # expanded nodes, open set, heuristic values
    plot_bellman_ford_result,       # negative edges (dashed red), distance labels
    plot_negative_cycle,            # cycle nodes/edges highlighted in red
    plot_bidirectional_search,      # forward/backward frontiers, meeting point
    plot_shortest_path_comparison,  # Dijkstra vs A* vs BiDijkstra side by side
    plot_breaking_barrier_result,   # distance gradient colouring, path highlight
    plot_dfs_tree,                  # tree/back/cross edges, discovery-finish times
    # MST
    plot_mst,                       # MST edges highlighted on original graph
    plot_mst_comparison,            # Kruskal vs Prim side by side
    plot_kruskal_steps,             # step-by-step Kruskal animation
    # Network Flow
    plot_flow_network,              # flow/capacity labels, saturated/partial/empty
    plot_flow_paths,                # active flow paths (width ∝ flow)
    # Graph Properties
    plot_scc,                       # each SCC a distinct colour + condensation DAG
    plot_topological_order,         # left-to-right layered layout with rank numbers
)

# Breaking Barrier — distance gradient + path to target
distances = lg.breaking_barrier_sssp(G, 's')
plot_breaking_barrier_result(G, 's', distances, highlight_targets=['C'])

# DFS tree — edge classification + discovery/finish timestamps
plot_dfs_tree(G, source='A', show_discovery_finish=True, show_depth=True)

# MST step-by-step
plot_kruskal_steps(G, max_steps=6)

# SCC with condensation DAG
plot_scc(G, show_condensation=True)
```

## Error Handling

All algorithms raise descriptive exceptions from a unified hierarchy:

```python
from logarithma.algorithms.exceptions import (
    GraphError,                    # base class for all logarithma errors
    EmptyGraphError,               # graph has no nodes
    NodeNotFoundError,             # source or target not in graph (.node, .role)
    NegativeWeightError,           # negative edge in Dijkstra/A*/BiDijkstra
    NegativeCycleError,            # Bellman-Ford detected a cycle (.cycle)
    InvalidModeError,              # invalid mode string (.mode, .valid_modes)
    NotDAGError,                   # topological_sort called on cyclic graph (.cycle)
    UndirectedGraphRequiredError,  # DiGraph passed to MST algorithm
    DirectedGraphRequiredError,    # Graph passed to topological_sort / breaking_barrier_sssp
    InvalidWeightError,            # NaN / non-numeric / inexact edge weight or capacity (.u, .v, .reason)
    UnsupportedInputError,         # input of an unsupported kind (.parameter)
)

try:
    result = bellman_ford(G, source='A')
except NegativeCycleError as e:
    print(e.cycle)        # ['A', 'B', 'C', 'A']
except NodeNotFoundError as e:
    print(e.node, e.role) # 'Z', 'source'
```

All exceptions subclass `GraphError`. Most also subclass `ValueError`; `UndirectedGraphRequiredError`,
`DirectedGraphRequiredError` and `UnsupportedInputError` subclass `TypeError` instead (wrong kind
of input).

## Complexity Reference

| Algorithm | Time | Notes |
|-----------|------|-------|
| Dijkstra | `O((V + E) log V)` | non-negative weights |
| A\* | `O(b^d)` practical | heuristic-guided |
| Bellman-Ford | `O(V · E)` | negative weights, cycle detection |
| Bidirectional Dijkstra | `O((V + E) log V)` | point-to-point |
| Floyd-Warshall | `O(V³)` | all-pairs SP, dense graphs, negative weights |
| Johnson's | `O(V(V + E) log V)` | all-pairs SP, sparse graphs, negative weights |
| Breaking Barrier SSSP | paper's bound `O(m log²/³ n)`, not met by this implementation | directed, experimental |
| BFS / DFS | `O(V + E)` | traversal |
| Kruskal MST | `O(E log E)` | undirected, spanning forest |
| Prim MST | `O((V + E) log V)` | undirected, spanning forest |
| Max Flow (Edmonds-Karp) | `O(V · E²)` | directed/undirected |
| Tarjan SCC | `O(V + E)` | directed/undirected |
| Topological Sort | `O(V + E)` | DAG only |

## Documentation

Guide and API reference: **[logarithma.readthedocs.io](https://logarithma.readthedocs.io/)**

Project page with an overview of every algorithm: [softdevcan.github.io/logarithma](https://softdevcan.github.io/logarithma/)

## Research

logarithma started as an implementation of **Breaking the Sorting Barrier for Directed Single-Source
Shortest Paths** (Duan, Mao, Mao, Shu, Yin — arXiv:2504.17033v2, STOC 2025 Best Paper), which
beats the classical `O(m + n log n)` bound for directed SSSP asymptotically. The implementation
(`lg.breaking_barrier_sssp`) is experimental: see the Shortest Path section for its status.

Key components (as implemented):
- **FindPivots, BaseCase, BMSSP** (Algorithms 1–3) — line by line, logarithms base 2
- **Assumption 2.1** — every comparison, heap value and bound is the key (length, hops, node)
- **Castro et al.'s correction** to Remark 3.8 — nodes a sub-call completes leave the heap
- **D** (`PullHeap`) — Lemma 3.3's interface (Insert / BatchPrepend / Pull) on a binary heap with
  lazy deletion; not the lemma's block structure, so not its time bounds
- **Constant-degree transform** (Frederickson 1983) — graph preprocessing the paper's analysis assumes

## License

MIT — see [LICENSE](LICENSE) for details.

**Author:** Can AKYILDIRIM · [Documentation](https://logarithma.readthedocs.io/) · [GitHub](https://github.com/softdevcan/logarithma) · [PyPI](https://pypi.org/project/logarithma/)
