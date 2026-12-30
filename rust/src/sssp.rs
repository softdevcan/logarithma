//! Dijkstra family on a `CsrGraph`. Plain Rust (no PyO3).
//!
//! The kernels mirror NetworkX step for step so that, given the same adjacency
//! order, they settle nodes in the same order and pick the same path among
//! equal-length paths:
//! * `dijkstra_in`      <-> `networkx.algorithms.shortest_paths.weighted._dijkstra_multisource`
//! * `bidirectional_in` <-> `networkx.algorithms.shortest_paths.weighted._bidirectional_dijkstra`
//!
//! Per-node state lives in a reusable [`Scratch`] whose entries are valid only
//! when stamped with the current epoch, so a run costs O(nodes it reaches), not
//! O(n): a nearby point-to-point query on a large graph stays cheap.
//!
//! Heap entries are `(distance bits, counter << 32 | node)`: for non-negative
//! f64 (`+0.0 ..= +inf`) the IEEE bit pattern orders like the value, and the
//! push counter breaks ties first-in-first-out like NetworkX's `next(c)`.
//! One run pushes at most `arcs + sources` entries (`bidirectional`: `2 * arcs + 2`),
//! so the counter fits in 32 bits for every graph the Python layer accepts
//! (`nodes + 2 * arcs + 2 < 2^32`).
//! Callers must reject negative weights first (the Python layer does); with
//! negative weights results are unspecified, but the code neither panics nor
//! loops forever (a NaN tentative distance, `inf + -inf`, is skipped).

use std::cmp::Reverse;
use std::collections::BinaryHeap;

use rayon::prelude::*;

use crate::graph::CsrGraph;

/// Marker for "no parent".
pub const NONE: u32 = u32::MAX;

pub(crate) type Heap = BinaryHeap<Reverse<(u64, u64)>>;

#[inline]
pub(crate) fn push(heap: &mut Heap, dist: f64, counter: &mut u64, node: usize) {
    heap.push(Reverse((dist.to_bits(), (*counter << 32) | node as u64)));
    *counter += 1;
}

#[inline]
pub(crate) fn pop(heap: &mut Heap) -> Option<(f64, usize)> {
    heap.pop()
        .map(|Reverse((bits, key))| (f64::from_bits(bits), (key & 0xFFFF_FFFF) as usize))
}

/// Reusable per-node search state. An entry is valid only while
/// `stamp[v] == epoch`; starting a run bumps the epoch instead of clearing.
#[derive(Debug, Clone)]
pub struct Scratch {
    stamp: Vec<u32>,
    epoch: u32,
    pub(crate) dist: Vec<f64>,
    pub(crate) seen: Vec<f64>,
    pub(crate) parent: Vec<u32>,
}

impl Scratch {
    pub fn new(n: usize) -> Self {
        // All-zero buffers come from the allocator's zeroed pages (no O(n) write):
        // entries are reset by `touch` before use and read only while current.
        Scratch {
            stamp: vec![0; n],
            epoch: 0,
            dist: vec![0.0; n],
            seen: vec![0.0; n],
            parent: vec![0; n],
        }
    }

    pub fn n(&self) -> usize {
        self.stamp.len()
    }

    pub(crate) fn begin(&mut self, n: usize) {
        if self.n() != n {
            *self = Scratch::new(n);
        }
        self.epoch = self.epoch.wrapping_add(1);
        if self.epoch == 0 {
            self.stamp.fill(0);
            self.epoch = 1;
        }
    }

    #[inline]
    pub(crate) fn touch(&mut self, v: usize) {
        if self.stamp[v] != self.epoch {
            self.stamp[v] = self.epoch;
            self.dist[v] = f64::NAN;
            self.seen[v] = f64::NAN;
            self.parent[v] = NONE;
        }
    }

    #[inline]
    pub(crate) fn current(&self, v: usize) -> bool {
        self.stamp[v] == self.epoch
    }

    /// Settled distance of `v` in the last run (NaN if `v` was not settled).
    #[inline]
    pub fn dist(&self, v: usize) -> f64 {
        if self.current(v) {
            self.dist[v]
        } else {
            f64::NAN
        }
    }

    /// Whether `v` was settled in the last run.
    #[inline]
    pub fn settled(&self, v: usize) -> bool {
        !self.dist(v).is_nan()
    }

    /// Parent of `v` on its chosen path in the last run (`NONE` for sources / unreached).
    #[inline]
    pub fn parent(&self, v: usize) -> u32 {
        if self.current(v) {
            self.parent[v]
        } else {
            NONE
        }
    }

    #[inline]
    fn seen(&self, v: usize) -> f64 {
        if self.current(v) {
            self.seen[v]
        } else {
            f64::NAN
        }
    }

    /// Nodes of the chosen path from a source to `v` (empty if `v` was not settled).
    pub fn path_to(&self, v: usize) -> Vec<u32> {
        if v >= self.n() || !self.settled(v) {
            return Vec::new();
        }
        let mut path = vec![v as u32];
        let mut cur = self.parent(v);
        while cur != NONE {
            path.push(cur);
            cur = self.parent(cur as usize);
        }
        path.reverse();
        path
    }
}

/// Visit order of a run; distances and parents are read from its [`Scratch`].
#[derive(Debug, Clone, PartialEq)]
pub struct Run {
    /// Settled nodes in settle order (what NetworkX's `dist` dict iterates in).
    pub order: Vec<u32>,
    /// Nodes in order of first discovery: sources, then each node the first time
    /// it is pushed (what NetworkX's `paths` dict iterates in). Includes nodes
    /// pushed but never settled when the run stopped at `target`.
    pub discovered: Vec<u32>,
}

/// Multi-source Dijkstra into `sc`. Stops right after settling `target` (if
/// given) and ignores arcs that would exceed `cutoff` (if given), like NetworkX.
/// Out-of-range source / target ids are ignored (the Python layer validates).
pub fn dijkstra_in(
    g: &CsrGraph,
    sc: &mut Scratch,
    sources: &[usize],
    target: Option<usize>,
    cutoff: Option<f64>,
) -> Run {
    let n = g.n();
    sc.begin(n);
    let mut order = Vec::new();
    let mut discovered = Vec::new();
    let mut heap = Heap::new();
    let mut counter: u64 = 0;
    for &s in sources.iter().filter(|&&s| s < n) {
        sc.touch(s);
        if sc.seen[s].is_nan() {
            discovered.push(s as u32);
        }
        sc.seen[s] = 0.0;
        push(&mut heap, 0.0, &mut counter, s);
    }
    while let Some((d, v)) = pop(&mut heap) {
        if !sc.dist[v].is_nan() {
            continue; // already settled (v is current: it was pushed this run)
        }
        sc.dist[v] = d;
        order.push(v as u32);
        if target == Some(v) {
            break;
        }
        for (u, w) in g.neighbors(v) {
            let vu = d + w;
            if vu.is_nan() || cutoff.is_some_and(|c| vu > c) {
                continue;
            }
            sc.touch(u);
            if !sc.dist[u].is_nan() {
                continue;
            }
            // true when `seen[u]` is NaN (unseen) or `vu < seen[u]`
            #[allow(clippy::neg_cmp_op_on_partial_ord)]
            if !(vu >= sc.seen[u]) {
                if sc.seen[u].is_nan() {
                    discovered.push(u as u32);
                }
                sc.seen[u] = vu;
                push(&mut heap, vu, &mut counter, u);
                sc.parent[u] = v as u32;
            }
        }
    }
    Run { order, discovered }
}

/// Owned result of one run (convenience API and tests).
#[derive(Debug, Clone, PartialEq)]
pub struct Sssp {
    /// Distance of each node (`+inf` if not settled).
    pub dist: Vec<f64>,
    pub order: Vec<u32>,
    pub discovered: Vec<u32>,
    /// Parent on the chosen path (`NONE` for sources / unreached).
    pub parent: Vec<u32>,
}

impl Sssp {
    /// Nodes of the chosen path from a source to `v` (empty if `v` was not settled).
    pub fn path_to(&self, v: usize) -> Vec<u32> {
        if v >= self.dist.len() || self.dist[v].is_infinite() && !self.order.contains(&(v as u32)) {
            return Vec::new();
        }
        let mut path = vec![v as u32];
        let mut cur = self.parent[v];
        while cur != NONE {
            path.push(cur);
            cur = self.parent[cur as usize];
        }
        path.reverse();
        path
    }
}

/// One run with a fresh scratch, materialized as full vectors.
pub fn dijkstra(
    g: &CsrGraph,
    sources: &[usize],
    target: Option<usize>,
    cutoff: Option<f64>,
) -> Sssp {
    let mut sc = Scratch::new(g.n());
    let run = dijkstra_in(g, &mut sc, sources, target, cutoff);
    Sssp {
        dist: (0..g.n())
            .map(|v| {
                if sc.settled(v) {
                    sc.dist(v)
                } else {
                    f64::INFINITY
                }
            })
            .collect(),
        parent: (0..g.n()).map(|v| sc.parent(v)).collect(),
        order: run.order,
        discovered: run.discovered,
    }
}

/// Settled nodes of one run with their distances (parallel vectors, settle order).
#[derive(Debug, Clone, PartialEq)]
pub struct Reached {
    pub order: Vec<u32>,
    pub dist: Vec<f64>,
}

/// Independent single-source runs for many sources, in parallel (rayon; one
/// scratch per worker). Each result holds only the nodes it reached.
pub fn dijkstra_many(g: &CsrGraph, sources: &[usize], cutoff: Option<f64>) -> Vec<Reached> {
    sources
        .par_iter()
        .map_init(
            || Scratch::new(g.n()),
            |sc, &s| {
                let run = dijkstra_in(g, sc, &[s], None, cutoff);
                let dist = run.order.iter().map(|&v| sc.dist(v as usize)).collect();
                Reached {
                    order: run.order,
                    dist,
                }
            },
        )
        .collect()
}

/// Bidirectional Dijkstra from `s` to `t` using scratches `sc[0]` (forward) and
/// `sc[1]` (backward). `bwd` is the reverse graph (the same graph for undirected
/// input). Returns `(distance, path)` or `None` if `t` is unreachable.
/// `live`: build the path from the meeting node's parents at return time
/// (NetworkX >= 3.6) instead of those frozen when it was recorded (<= 3.5).
pub fn bidirectional_in(
    fwd: &CsrGraph,
    bwd: &CsrGraph,
    sc: &mut [Scratch; 2],
    s: usize,
    t: usize,
    live: bool,
) -> Option<(f64, Vec<u32>)> {
    let n = fwd.n();
    if s >= n || t >= n || bwd.n() != n {
        return None;
    }
    if s == t {
        return Some((0.0, vec![s as u32]));
    }
    sc[0].begin(n);
    sc[1].begin(n);
    let mut fringe = [Heap::new(), Heap::new()];
    let mut counter: u64 = 0;
    for (dir, start) in [(0, s), (1, t)] {
        sc[dir].touch(start);
        sc[dir].seen[start] = 0.0;
        push(&mut fringe[dir], 0.0, &mut counter, start);
    }
    // Best meeting so far, frozen like NetworkX's `finalpath` list:
    // (total, meeting node, its forward parent, its backward parent).
    let mut best: Option<(f64, usize, u32, u32)> = None;
    let mut dir = 1;
    while !fringe[0].is_empty() && !fringe[1].is_empty() {
        dir = 1 - dir;
        let Some((d, v)) = pop(&mut fringe[dir]) else {
            break;
        };
        if sc[dir].settled(v) {
            continue;
        }
        sc[dir].dist[v] = d;
        if sc[1 - dir].settled(v) {
            return best.map(|(total, w, p0, p1)| {
                let (p0, p1) = if live {
                    (sc[0].parent(w), sc[1].parent(w))
                } else {
                    (p0, p1)
                };
                (total, join_path(sc, w, p0, p1))
            });
        }
        let g = if dir == 0 { fwd } else { bwd };
        for (w, cost) in g.neighbors(v) {
            let vw = d + cost;
            if vw.is_nan() {
                continue;
            }
            sc[dir].touch(w);
            if sc[dir].settled(w) {
                continue;
            }
            #[allow(clippy::neg_cmp_op_on_partial_ord)]
            if !(vw >= sc[dir].seen[w]) {
                sc[dir].seen[w] = vw;
                push(&mut fringe[dir], vw, &mut counter, w);
                sc[dir].parent[w] = v as u32;
                let (a, b) = (sc[0].seen(w), sc[1].seen(w));
                if !a.is_nan() && !b.is_nan() {
                    let total = a + b;
                    if best.is_none_or(|(fd, ..)| fd > total) {
                        best = Some((total, w, sc[0].parent(w), sc[1].parent(w)));
                    }
                }
            }
        }
    }
    None
}

/// `bidirectional_in` with fresh scratches.
pub fn bidirectional(
    fwd: &CsrGraph,
    bwd: &CsrGraph,
    s: usize,
    t: usize,
) -> Option<(f64, Vec<u32>)> {
    let mut sc = [Scratch::new(fwd.n()), Scratch::new(fwd.n())];
    bidirectional_in(fwd, bwd, &mut sc, s, t, false)
}

/// Forward chain to `w` (via frozen parent `p0`) + backward chain from `w` (via `p1`).
/// Above `p0` / `p1` every node is settled in its direction, so its parent no longer changes.
fn join_path(sc: &[Scratch; 2], w: usize, p0: u32, p1: u32) -> Vec<u32> {
    let mut path = vec![w as u32];
    let mut cur = p0;
    while cur != NONE {
        path.push(cur);
        cur = sc[0].parent(cur as usize);
    }
    path.reverse();
    let mut cur = p1;
    while cur != NONE {
        path.push(cur);
        cur = sc[1].parent(cur as usize);
    }
    path
}

#[cfg(test)]
mod tests {
    use super::*;

    // 0 -> 1 (1), 0 -> 2 (4), 1 -> 2 (2), 2 -> 3 (1), 1 -> 3 (5); 4 isolated
    fn g() -> CsrGraph {
        CsrGraph::from_arcs(
            5,
            &[
                (0, 1, 1.0),
                (0, 2, 4.0),
                (1, 2, 2.0),
                (2, 3, 1.0),
                (1, 3, 5.0),
            ],
        )
    }

    #[test]
    fn single_source_distances_order_and_paths() {
        let r = dijkstra(&g(), &[0], None, None);
        assert_eq!(&r.dist[..4], &[0.0, 1.0, 3.0, 4.0]);
        assert!(r.dist[4].is_infinite());
        assert_eq!(r.order, vec![0, 1, 2, 3]);
        assert_eq!(r.path_to(3), vec![0, 1, 2, 3]);
        assert!(r.path_to(4).is_empty());
    }

    #[test]
    fn target_stops_early_and_cutoff_prunes() {
        let r = dijkstra(&g(), &[0], Some(1), None);
        assert_eq!(r.order, vec![0, 1]);
        let r = dijkstra(&g(), &[0], None, Some(3.0));
        assert_eq!(r.order, vec![0, 1, 2]);
    }

    #[test]
    fn multi_source_and_out_of_range_ignored() {
        let r = dijkstra(&g(), &[2, 0, 99], None, None);
        assert_eq!(r.dist[3], 1.0);
        assert_eq!(r.path_to(3), vec![2, 3]);
    }

    #[test]
    fn ties_keep_first_pushed_parent() {
        // 0 -> 1 (1), 0 -> 2 (1), 1 -> 3 (1), 2 -> 3 (1): NetworkX keeps 0-1-3
        let t = CsrGraph::from_arcs(4, &[(0, 1, 1.0), (0, 2, 1.0), (1, 3, 1.0), (2, 3, 1.0)]);
        assert_eq!(dijkstra(&t, &[0], None, None).path_to(3), vec![0, 1, 3]);
    }

    #[test]
    fn bidirectional_matches_dijkstra() {
        let f = g();
        let b = CsrGraph::from_arcs(
            5,
            &f.arc_list()
                .iter()
                .map(|&(u, v, w)| (v as u32, u as u32, w))
                .collect::<Vec<_>>(),
        );
        assert_eq!(bidirectional(&f, &b, 0, 3), Some((4.0, vec![0, 1, 2, 3])));
        assert_eq!(bidirectional(&f, &b, 0, 0), Some((0.0, vec![0])));
        assert_eq!(bidirectional(&f, &b, 0, 4), None);
        assert_eq!(bidirectional(&f, &b, 0, 77), None);
    }

    #[test]
    fn many_equals_single_runs() {
        let f = g();
        let many = dijkstra_many(&f, &[0, 1, 2], None);
        for (i, s) in [0, 1, 2].into_iter().enumerate() {
            let one = dijkstra(&f, &[s], None, None);
            assert_eq!(many[i].order, one.order);
            let d: Vec<f64> = one.order.iter().map(|&v| one.dist[v as usize]).collect();
            assert_eq!(many[i].dist, d);
        }
    }

    #[test]
    fn scratch_reuse_matches_fresh_runs() {
        let f = g();
        let mut sc = Scratch::new(f.n());
        for (src, tgt) in [(0, Some(3)), (2, None), (0, None), (1, Some(2))] {
            let run = dijkstra_in(&f, &mut sc, &[src], tgt, None);
            let fresh = dijkstra(&f, &[src], tgt, None);
            assert_eq!(run.order, fresh.order);
            for v in 0..f.n() {
                assert_eq!(sc.path_to(v), fresh.path_to(v));
            }
        }
        // stale entries from earlier runs must not leak into a run that stops early
        let run = dijkstra_in(&f, &mut sc, &[0], Some(0), None);
        assert_eq!(run.order, vec![0]);
        assert!(!sc.settled(3));
    }

    #[test]
    fn nan_tentative_distance_terminates() {
        // inf then -inf gives NaN: skipped instead of looping
        let f = CsrGraph::from_arcs(
            4,
            &[
                (0, 1, f64::INFINITY),
                (1, 2, f64::NEG_INFINITY),
                (2, 3, 0.0),
                (3, 2, 0.0),
            ],
        );
        let r = dijkstra(&f, &[0], None, None);
        assert!(r.order.len() <= 4);
    }
}
