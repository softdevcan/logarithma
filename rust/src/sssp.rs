//! Dijkstra family on a `CsrGraph`. Plain Rust (no PyO3).
//!
//! The kernels mirror NetworkX step for step so that, given the same adjacency
//! order, they settle nodes in the same order and pick the same path among
//! equal-length paths:
//! * `dijkstra`      <-> `networkx.algorithms.shortest_paths.weighted._dijkstra_multisource`
//! * `bidirectional` <-> `networkx.algorithms.shortest_paths.weighted._bidirectional_dijkstra`
//!
//! Heap entries are `(distance bits, counter << 32 | node)`: for non-negative
//! f64 (`+0.0 ..= +inf`) the IEEE bit pattern orders like the value, and the
//! push counter breaks ties first-in-first-out like NetworkX's `next(c)`.
//! One run pushes at most `arcs + sources` entries, so the counter fits in 32
//! bits for every graph the Python layer accepts (`nodes + arcs < 2^32`).
//! Callers must reject negative weights first (the Python layer does); with
//! negative weights the result is unspecified but the code cannot panic.

use std::cmp::Reverse;
use std::collections::BinaryHeap;

use rayon::prelude::*;

use crate::graph::CsrGraph;

/// Marker for "no parent".
pub const NONE: u32 = u32::MAX;

type Heap = BinaryHeap<Reverse<(u64, u64)>>;

#[inline]
fn push(heap: &mut Heap, dist: f64, counter: &mut u64, node: usize) {
    heap.push(Reverse((dist.to_bits(), (*counter << 32) | node as u64)));
    *counter += 1;
}

#[inline]
fn pop(heap: &mut Heap) -> Option<(f64, usize)> {
    heap.pop()
        .map(|Reverse((bits, key))| (f64::from_bits(bits), (key & 0xFFFF_FFFF) as usize))
}

/// Result of a (multi-source) Dijkstra run.
#[derive(Debug, Clone, PartialEq)]
pub struct Sssp {
    /// Distance of each settled node (`+inf` for nodes never settled).
    pub dist: Vec<f64>,
    /// Settled nodes in settle order (what NetworkX's `dist` dict iterates in).
    pub order: Vec<u32>,
    /// Predecessor on the chosen shortest path (`NONE` for sources / unreached).
    /// A node's parent is always settled before the node itself.
    pub parent: Vec<u32>,
}

impl Sssp {
    /// Nodes of the chosen path from a source to `v` (empty if `v` was not settled).
    pub fn path_to(&self, v: usize) -> Vec<u32> {
        if v >= self.dist.len() || !self.order.contains(&(v as u32)) {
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

/// Multi-source Dijkstra. Stops right after settling `target` (if given) and
/// ignores arcs that would exceed `cutoff` (if given), like NetworkX.
/// Out-of-range source / target ids are ignored (the Python layer validates).
pub fn dijkstra(
    g: &CsrGraph,
    sources: &[usize],
    target: Option<usize>,
    cutoff: Option<f64>,
) -> Sssp {
    let n = g.n();
    // NaN = not settled / not seen (real distances are never NaN: weights are checked).
    let mut dist = vec![f64::NAN; n];
    let mut seen = vec![f64::NAN; n];
    let mut parent = vec![NONE; n];
    let mut order = Vec::new();
    let mut heap = Heap::new();
    let mut counter: u64 = 0;
    for &s in sources.iter().filter(|&&s| s < n) {
        seen[s] = 0.0;
        push(&mut heap, 0.0, &mut counter, s);
    }
    while let Some((d, v)) = pop(&mut heap) {
        if !dist[v].is_nan() {
            continue;
        }
        dist[v] = d;
        order.push(v as u32);
        if target == Some(v) {
            break;
        }
        for (u, w) in g.neighbors(v) {
            let vu = d + w;
            if cutoff.is_some_and(|c| vu > c) || !dist[u].is_nan() {
                continue;
            }
            // true when `seen[u]` is NaN (unseen) or `vu < seen[u]`
            #[allow(clippy::neg_cmp_op_on_partial_ord)]
            if !(vu >= seen[u]) {
                seen[u] = vu;
                push(&mut heap, vu, &mut counter, u);
                parent[u] = v as u32;
            }
        }
    }
    for x in dist.iter_mut().filter(|x| x.is_nan()) {
        *x = f64::INFINITY;
    }
    Sssp {
        dist,
        order,
        parent,
    }
}

/// Independent single-source runs for many sources, in parallel (rayon).
/// Memory is O(len(sources) * n): callers chunk large batches.
pub fn dijkstra_many(g: &CsrGraph, sources: &[usize], cutoff: Option<f64>) -> Vec<Sssp> {
    sources
        .par_iter()
        .map(|&s| dijkstra(g, &[s], None, cutoff))
        .collect()
}

/// Bidirectional Dijkstra from `s` to `t`. `bwd` is the reverse graph (the same
/// graph for undirected input). Returns `(distance, path)` or `None` if `t` is
/// unreachable.
pub fn bidirectional(
    fwd: &CsrGraph,
    bwd: &CsrGraph,
    s: usize,
    t: usize,
) -> Option<(f64, Vec<u32>)> {
    let n = fwd.n();
    if s >= n || t >= n || bwd.n() != n {
        return None;
    }
    if s == t {
        return Some((0.0, vec![s as u32]));
    }
    let mut dists: [Vec<Option<f64>>; 2] = [vec![None; n], vec![None; n]];
    let mut seen: [Vec<Option<f64>>; 2] = [vec![None; n], vec![None; n]];
    let mut parent = [vec![NONE; n], vec![NONE; n]];
    let mut fringe = [Heap::new(), Heap::new()];
    let mut counter: u64 = 0;
    for (dir, start) in [(0, s), (1, t)] {
        seen[dir][start] = Some(0.0);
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
        if dists[dir][v].is_some() {
            continue;
        }
        dists[dir][v] = Some(d);
        if dists[1 - dir][v].is_some() {
            return best.map(|(total, w, p0, p1)| (total, join_path(&parent, w, p0, p1)));
        }
        let g = if dir == 0 { fwd } else { bwd };
        for (w, cost) in g.neighbors(v) {
            let vw = d + cost;
            if dists[dir][w].is_some() {
                continue;
            }
            if seen[dir][w].is_none_or(|x| vw < x) {
                seen[dir][w] = Some(vw);
                push(&mut fringe[dir], vw, &mut counter, w);
                parent[dir][w] = v as u32;
                if let (Some(a), Some(b)) = (seen[0][w], seen[1][w]) {
                    let total = a + b;
                    if best.is_none_or(|(fd, ..)| fd > total) {
                        best = Some((total, w, parent[0][w], parent[1][w]));
                    }
                }
            }
        }
    }
    None
}

/// Forward chain to `w` (via frozen parent `p0`) + backward chain from `w` (via `p1`).
/// Above `p0` / `p1` every node is settled in its direction, so its parent no longer changes.
fn join_path(parent: &[Vec<u32>; 2], w: usize, p0: u32, p1: u32) -> Vec<u32> {
    let mut path = vec![w as u32];
    let mut cur = p0;
    while cur != NONE {
        path.push(cur);
        cur = parent[0][cur as usize];
    }
    path.reverse();
    let mut cur = p1;
    while cur != NONE {
        path.push(cur);
        cur = parent[1][cur as usize];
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
            assert_eq!(many[i], dijkstra(&f, &[s], None, None));
        }
    }
}
