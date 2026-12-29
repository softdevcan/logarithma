//! Johnson's all-pairs shortest paths behind `lg.johnson`. Plain Rust, no PyO3.
//!
//! Step for step the Python loops it replaces: Bellman-Ford passes over the arcs in node
//! order from a virtual source with an arc of weight 0 to every node, then one binary-heap
//! Dijkstra per source on the arcs `w + h[u] - h[v]`. Same sums in the same order, same
//! predecessor among equal-length paths, same node and cycle for a negative cycle.
//!
//! The NetworkX backend's `johnson` does not use this module: NetworkX runs another
//! Bellman-Ford and returns paths (`bf.rs`).

use std::cmp::Ordering;
use std::collections::BinaryHeap;

use rayon::prelude::*;

use crate::graph::{CsrBuilder, CsrGraph};

/// "No predecessor".
pub const NONE: u32 = u32::MAX;
/// Nodes plus arcs over all sources of a batch: below this `rows` runs on one thread.
const PARALLEL_WORK: usize = 1 << 16;

/// Bellman-Ford from the virtual source, which has id `n`. Starts after the pass that
/// gives every node distance 0; at most `n - 1` further passes are needed.
pub struct Potentials {
    pub h: Vec<f64>,
    pred: Vec<u32>,
}

impl Potentials {
    pub fn new(n: usize) -> Self {
        let mut pred = vec![n as u32; n + 1];
        pred[n] = NONE;
        Potentials {
            h: vec![0.0; n],
            pred,
        }
    }

    /// One pass over all arcs; false if nothing changed.
    pub fn pass(&mut self, g: &CsrGraph) -> bool {
        let mut updated = false;
        for u in 0..g.n() {
            for (v, w) in g.neighbors(u) {
                // h[u] is read again for every arc: a self-loop changes it
                let d = self.h[u] + w;
                if d < self.h[v] {
                    self.h[v] = d;
                    self.pred[v] = u as u32;
                    updated = true;
                }
            }
        }
        updated
    }

    /// After the last pass: the end of the first arc that still shortens a distance, and
    /// the cycle found by walking back from it (first node repeated at the end; empty if
    /// the walk reaches the virtual source).
    pub fn negative_cycle(&self, g: &CsrGraph) -> Option<(usize, Vec<u32>)> {
        (0..g.n()).find_map(|u| {
            g.neighbors(u)
                .find(|&(v, w)| self.h[u] + w < self.h[v])
                .map(|(v, _)| (v, self.trace(v)))
        })
    }

    fn trace(&self, entry: usize) -> Vec<u32> {
        let mut start = entry as u32;
        for _ in 0..self.pred.len() {
            start = self.pred[start as usize];
            if start == NONE {
                return Vec::new();
            }
        }
        // more steps than nodes: `start` is on a cycle
        let mut cycle = vec![start];
        let mut current = self.pred[start as usize];
        while current != start {
            cycle.push(current);
            current = self.pred[current as usize];
        }
        cycle.push(start);
        cycle.reverse();
        cycle
    }
}

/// Distances and predecessors from one source, indexed by node.
pub struct Row {
    /// Infinity: unreachable.
    pub dist: Vec<f64>,
    /// `NONE`: the source, or unreachable.
    pub pred: Vec<u32>,
}

/// The graph with reweighted arcs, ready for one Dijkstra per source.
pub struct Reweighted {
    g: CsrGraph,
    h: Vec<f64>,
}

struct Entry {
    d: f64,
    counter: usize,
    node: u32,
}

impl Ord for Entry {
    /// Reversed (`BinaryHeap` pops the greatest). Distances are never NaN: a NaN fails the
    /// `<` in front of every push. `partial_cmp` and not `total_cmp`, so -0.0 equals 0.0.
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .d
            .partial_cmp(&self.d)
            .unwrap_or(Ordering::Equal)
            .then(other.counter.cmp(&self.counter))
    }
}

impl PartialOrd for Entry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl PartialEq for Entry {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other) == Ordering::Equal
    }
}

impl Eq for Entry {}

impl Reweighted {
    pub fn new(g: &CsrGraph, h: Vec<f64>) -> Self {
        let mut b = CsrBuilder::with_capacity(g.n(), g.arcs());
        for u in 0..g.n() {
            for (v, w) in g.neighbors(u) {
                b.push_arc(v as u32, w + h[u] - h[v]);
            }
            b.end_row();
        }
        Reweighted { g: b.finish(), h }
    }

    /// Dijkstra from `s`, distances in the original weights. With `h` from potentials that
    /// have no `negative_cycle`, rounding cannot make a reweighted arc negative: that check
    /// compares the same rounded sum `h[u] + w` with `h[v]`. So a finished node keeps its
    /// predecessor and predecessors never form a cycle. (An arc can be NaN: never taken.)
    pub fn row(&self, s: usize) -> Row {
        let n = self.g.n();
        let mut dist = vec![f64::INFINITY; n];
        let mut pred = vec![NONE; n];
        let mut done = vec![false; n];
        let mut heap = BinaryHeap::new();
        let mut counter = 0;
        dist[s] = 0.0;
        heap.push(Entry {
            d: 0.0,
            counter,
            node: s as u32,
        });
        while let Some(Entry { d, node, .. }) = heap.pop() {
            let u = node as usize;
            if std::mem::replace(&mut done[u], true) {
                continue;
            }
            for (v, w) in self.g.neighbors(u) {
                let new = d + w;
                if new < dist[v] {
                    dist[v] = new;
                    pred[v] = node;
                    counter += 1;
                    heap.push(Entry {
                        d: new,
                        counter,
                        node: v as u32,
                    });
                }
            }
        }
        for (d, h) in dist.iter_mut().zip(&self.h) {
            if *d != f64::INFINITY {
                *d = *d - self.h[s] + h;
            }
        }
        Row { dist, pred }
    }

    /// `row` for every source of the range, in order; in parallel when there is enough work.
    pub fn rows(&self, sources: std::ops::Range<usize>) -> Vec<Row> {
        if sources.len() * (self.g.n() + self.g.arcs()) < PARALLEL_WORK {
            sources.map(|s| self.row(s)).collect()
        } else {
            sources.into_par_iter().map(|s| self.row(s)).collect()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn potentials(g: &CsrGraph) -> Potentials {
        let mut p = Potentials::new(g.n());
        for _ in 1..g.n() {
            if !p.pass(g) {
                break;
            }
        }
        p
    }

    #[test]
    fn negative_arcs() {
        // 0 -> 1 (4), 0 -> 2 (2), 1 -> 2 (-3), 2 -> 3 (1); node 4 unreachable
        let g = CsrGraph::from_arcs(5, &[(0, 1, 4.0), (0, 2, 2.0), (1, 2, -3.0), (2, 3, 1.0)]);
        let p = potentials(&g);
        assert!(p.negative_cycle(&g).is_none());
        assert_eq!(p.h, [0.0, 0.0, -3.0, -2.0, 0.0]);
        let r = Reweighted::new(&g, p.h).row(0);
        assert_eq!(r.dist, [0.0, 4.0, 1.0, 2.0, f64::INFINITY]);
        assert_eq!(r.pred, [NONE, 0, 1, 2, NONE]);
    }

    #[test]
    fn negative_cycles() {
        let g = CsrGraph::from_arcs(4, &[(0, 1, 1.0), (1, 2, 1.0), (2, 3, -3.0), (3, 1, 1.0)]);
        let (_, cycle) = potentials(&g).negative_cycle(&g).unwrap();
        assert_eq!(cycle.len(), 4);
        assert_eq!(cycle.first(), cycle.last());
        // one node makes no pass at all, so there is nothing to walk back
        let g = CsrGraph::from_arcs(1, &[(0, 0, -1.0)]);
        assert_eq!(potentials(&g).negative_cycle(&g), Some((0, vec![])));
        let g = CsrGraph::from_arcs(2, &[(0, 0, -1.0)]);
        assert_eq!(potentials(&g).negative_cycle(&g), Some((0, vec![0, 0])));
    }

    #[test]
    fn parallel_rows_equal_single_rows() {
        let n = 200u32;
        let arcs: Vec<_> = (0..n)
            .flat_map(|u| (1..5).map(move |k| (u, (u * k + 7 * k) % n, f64::from((u ^ k) % 9))))
            .collect();
        let g = CsrGraph::from_arcs(n as usize, &arcs);
        let r = Reweighted::new(&g, vec![0.0; n as usize]);
        let rows = r.rows(0..n as usize);
        assert_eq!(rows.len(), n as usize);
        for (s, row) in rows.iter().enumerate() {
            let one = r.row(s);
            assert_eq!((&row.dist, &row.pred), (&one.dist, &one.pred));
        }
    }
}
