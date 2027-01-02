# Getting started

## Install

```bash
pip install logarithma          # the library
pip install "logarithma[viz]"   # with the plotting functions
```

logarithma needs Python 3.12 or later and NetworkX 3.4 or later. There are prebuilt wheels for
Linux (x86_64, aarch64), Windows (x64) and macOS (x86_64, arm64). Elsewhere pip compiles the Rust
core, so install a [Rust toolchain](https://rustup.rs) first.

## Your first shortest path

Graphs are ordinary NetworkX graphs. The weight of an edge is its `weight` attribute, and an edge
without one counts as 1.

```pycon
>>> import networkx as nx
>>> import logarithma as lg
>>> roads = nx.Graph()
>>> roads.add_edge("home", "park", weight=4)
>>> roads.add_edge("home", "shop", weight=2)
>>> roads.add_edge("shop", "park", weight=1)
>>> roads.add_edge("shop", "work", weight=8)
```

Distances from one node to all others:

```pycon
>>> lg.dijkstra(roads, "home")
{'home': 0, 'shop': 2, 'park': 3, 'work': 10}
```

One route, with its length:

```pycon
>>> route = lg.bidirectional_dijkstra(roads, "home", "work")
>>> route["path"]
['home', 'shop', 'work']
>>> route["distance"]
10
```

If your weights have another name, pass it:

```pycon
>>> roads.add_edge("home", "work", minutes=30)
>>> lg.dijkstra(roads, "home", weight="minutes", cutoff=1)
{'home': 0, 'park': 1, 'shop': 1}
```

`weight` is accepted by the Dijkstra functions, `lg.bidirectional_dijkstra`, the spanning trees and
`lg.Graph`. The other shortest-path functions always read the attribute `weight`.

## Where to go next

- You already have NetworkX code: [](networkx-backend.md).
- You are not sure which function fits: [](choosing.md).
- You ask many questions about one graph: [](repeated-queries.md).
