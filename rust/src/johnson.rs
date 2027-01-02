//! Johnson's all-pairs shortest paths behind `lg.johnson`. Plain Rust, no PyO3.
//!
//! Step for step the Python loops it replaces: Bellman-Ford passes over the arcs in node
//! order from a virtual source with an arc of weight 0 to every node, then one binary-heap
//! Dijkstra per source on the arcs `w + h[u] - h[v]`. Same sums in the same order, same
//! predecessor among equal-length paths, same node and cycle for a negative cycle.
//!
//! If the weights are so large that a sum could leave the range of f64 (`may_overflow`),
//! the same steps run with `Wide` distances: infinite sums would hide cycles and paths.
//!
//! The NetworkX backend's `johnson` does not use this module: NetworkX runs another
//! Bellman-Ford and returns paths (`bf.rs`).

use std::cmp::Ordering;
use std::collections::BinaryHeap;

use rayon::prelude::*;

use crate::distance::{Distance, Wide};
use crate::graph::CsrGraph;

/// "No predecessor".
pub const NONE: u32 = u32::MAX;
/// Nodes plus arcs over all sources of a batch: below this `rows` runs on one thread.
const PARALLEL_WORK: usize = 1 << 16;

/// Whether a sum of finite weights could leave the range of f64 in any of the steps below.
/// A distance or potential is the weight of a walk of at most n * arcs arcs (one per
/// improvement), and without negative cycle a potential has at most n arcs, a reweighted
/// arc 2n + 1, a distance in reweighted arcs n of those.
pub fn may_overflow(g: &CsrGraph) -> bool {
    let finite = |w: f64| if w.is_finite() { w.abs() } else { 0.0 };
    let largest = (0..g.n())
        .flat_map(|u| g.neighbors(u))
        .fold(0.0, |m: f64, (_, w)| m.max(finite(w)));
    let n = g.n() as f64 + 1.0;
    (largest * 4.0 * n * (n + g.arcs() as f64)).is_infinite()
}

/// Bellman-Ford from the virtual source, which has id `n`. Starts after the pass that
/// gives every node distance 0; at most `n - 1` further passes are needed.
pub struct Potentials<D = f64> {
    pub h: Vec<D>,
    pred: Vec<u32>,
}

impl<D: Distance> Potentials<D> {
    pub fn new(n: usize) -> Self {
        let mut pred = vec![n as u32; n + 1];
        pred[n] = NONE;
        Potentials {
            h: vec![D::from(0.0); n],
            pred,
        }
    }

    /// One pass over all arcs; false if nothing changed.
    pub fn pass(&mut self, g: &CsrGraph) -> bool {
        let mut updated = false;
        for u in 0..g.n() {
            for (v, w) in g.neighbors(u) {
                // h[u] is read again for every arc: a self-loop changes it
                let d = self.h[u] + w.into();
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
    /// the cycle found by walking back from it (first node repeated at the end). Only
    /// rounding can make the walk reach the virtual source instead; the cycle is then empty.
    pub fn negative_cycle(&mut self, g: &CsrGraph) -> Option<(usize, Vec<u32>)> {
        let (u, v) = (0..g.n()).find_map(|u| {
            g.neighbors(u)
                .find(|&(v, w)| self.h[u] + w.into() < self.h[v])
                .map(|(v, _)| (u, v))
        })?;
        let mut cycle = self.trace(v);
        if cycle.is_empty() {
            // Walk over the arc itself. The passes have covered every simple path, and this
            // walk is shorter than what they found for v: it must repeat a node.
            self.pred[v] = u as u32;
            cycle = self.trace(v);
        }
        Some((v, cycle))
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
    /// Infinity: unreachable, or beyond the range of f64 (then `pred` is set).
    pub dist: Vec<f64>,
    /// `NONE`: the source, or unreachable.
    pub pred: Vec<u32>,
}

/// The graph with reweighted arcs, ready for one Dijkstra per source.
pub struct Reweighted<D = f64> {
    g: CsrGraph<D>,
    h: Vec<D>,
}

struct Entry<D> {
    d: D,
    counter: usize,
    node: u32,
}

impl<D: Distance> Ord for Entry<D> {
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

impl<D: Distance> PartialOrd for Entry<D> {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl<D: Distance> PartialEq for Entry<D> {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other) == Ordering::Equal
    }
}

impl<D: Distance> Eq for Entry<D> {}

impl<D: Distance> Reweighted<D> {
    pub fn new(g: &CsrGraph, h: Vec<D>) -> Self {
        let g = g.map_weights(|u, v, w| D::from(w) + h[u] - h[v]);
        Reweighted { g, h }
    }

    /// Dijkstra from `s`, distances in the original weights. With `h` from potentials that
    /// have no `negative_cycle`, rounding cannot make a reweighted arc negative: that check
    /// compares the same rounded sum `h[u] + w` with `h[v]`. So a finished node keeps its
    /// predecessor and predecessors never form a cycle. (An arc can be NaN: never taken.)
    pub fn row(&self, s: usize) -> Row {
        let n = self.g.n();
        let unreached = D::from(f64::INFINITY);
        let mut dist = vec![unreached; n];
        let mut pred = vec![NONE; n];
        let mut done = vec![false; n];
        let mut heap = BinaryHeap::new();
        let mut counter = 0;
        dist[s] = D::from(0.0);
        heap.push(Entry {
            d: dist[s],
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
        let original = |(d, &h): (D, &D)| {
            if d == unreached {
                f64::INFINITY
            } else {
                (d - self.h[s] + h).value()
            }
        };
        let dist = dist.into_iter().zip(&self.h).map(original).collect();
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

/// `Reweighted` in the type the weights need.
pub enum Solved {
    Plain(Reweighted),
    Wide(Reweighted<Wide>),
}

impl From<Reweighted> for Solved {
    fn from(r: Reweighted) -> Self {
        Solved::Plain(r)
    }
}

impl From<Reweighted<Wide>> for Solved {
    fn from(r: Reweighted<Wide>) -> Self {
        Solved::Wide(r)
    }
}

impl Solved {
    pub fn row(&self, s: usize) -> Row {
        match self {
            Solved::Plain(r) => r.row(s),
            Solved::Wide(r) => r.row(s),
        }
    }

    pub fn rows(&self, sources: std::ops::Range<usize>) -> Vec<Row> {
        match self {
            Solved::Plain(r) => r.rows(sources),
            Solved::Wide(r) => r.rows(sources),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn potentials(g: &CsrGraph) -> Potentials {
        passes(g)
    }

    fn passes<D: Distance>(g: &CsrGraph) -> Potentials<D> {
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
        let mut p = potentials(&g);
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
        let g = CsrGraph::from_arcs(1, &[(0, 0, -1.0)]);
        assert_eq!(potentials(&g).negative_cycle(&g), Some((0, vec![0, 0])));
        let g = CsrGraph::from_arcs(2, &[(0, 0, -1.0)]);
        assert_eq!(potentials(&g).negative_cycle(&g), Some((0, vec![0, 0])));
    }

    #[test]
    fn overflow() {
        const B: f64 = 1e308;
        const INF: f64 = f64::INFINITY;
        let g = CsrGraph::from_arcs(3, &[(0, 1, 1.0), (1, 2, -B), (2, 1, -B)]);
        assert!(may_overflow(&g));
        let (_, cycle) = passes::<Wide>(&g).negative_cycle(&g).unwrap();
        assert_eq!(cycle.len(), 3);
        // a cycle of weight zero is none; node 3 is behind distances beyond the range
        let g = CsrGraph::from_arcs(4, &[(0, 1, -B), (1, 2, -B), (2, 1, B), (2, 3, B)]);
        let mut p = passes::<Wide>(&g);
        assert_eq!(p.negative_cycle(&g), None);
        let r = Reweighted::new(&g, p.h).row(0);
        assert_eq!(r.dist, [0.0, -B, -INF, -B]);
        assert_eq!(r.pred, [NONE, 0, 1, 2]);
        // infinite weights are not large ones
        let g = CsrGraph::from_arcs(2, &[(0, 1, INF), (1, 0, 1e300), (1, 1, f64::NAN)]);
        assert!(!may_overflow(&g));
    }

    #[test]
    fn wide_rows_equal_plain_rows_in_range() {
        let arcs: Vec<_> = (0..60u32)
            .flat_map(|u| (1..4).map(move |k| (u, (u * k + 7) % 60, f64::from(u ^ k) * 0.1)))
            .collect();
        let g = CsrGraph::from_arcs(60, &arcs);
        let h: Vec<f64> = (0..60).map(|v| f64::from(v) * -0.01).collect();
        let wide = Reweighted::new(&g, h.iter().map(|&x| Wide::from(x)).collect());
        let plain = Reweighted::new(&g, h);
        for s in 0..60 {
            let (a, b) = (plain.row(s), wide.row(s));
            assert_eq!((a.dist, a.pred), (b.dist, b.pred));
        }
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
