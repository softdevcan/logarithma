//! Bellman-Ford family on a `CsrGraph`. Plain Rust (no PyO3).
//!
//! Mirrors `networkx.algorithms.shortest_paths.weighted` step for step:
//! * `inner_bellman_ford` <-> `_inner_bellman_ford` (FIFO queue with the
//!   "skip a node whose predecessor is still queued" rule, the `recent_update`
//!   negative-cycle heuristic, the `count == n` fallback, predecessor lists
//!   that collect every equal-length predecessor);
//! * `first_path`         <-> the first path `_build_paths_from_predecessors` yields;
//! * `johnson_weights`    <-> the reweighting inside `johnson`.
//!
//! Distances are f64; the Python layer only sends graphs whose sums are exact
//! (all-int weights with sums below 2^53, or all-float weights).

use std::collections::VecDeque;

use crate::graph::{CsrBuilder, CsrGraph};

const NONE: u32 = u32::MAX;

/// State after a run: what NetworkX holds in `dist` and `pred`.
#[derive(Debug, Clone)]
pub struct BfState {
    /// Keys of NetworkX's `dist` dict, in insertion order (sources first).
    pub order: Vec<u32>,
    pub dist: Vec<f64>,
    /// `pred[v]`; meaningful for nodes in `order`.
    pub preds: Vec<Vec<u32>>,
    /// Node at which a negative cycle was detected (NetworkX's return value).
    pub cycle: Option<u32>,
}

/// NetworkX `_inner_bellman_ford(G, sources, weight, pred, dist, heuristic)` with
/// `pred = {s: []}` and `dist = {s: 0}` for every source (duplicates ignored).
pub fn inner_bellman_ford(g: &CsrGraph, sources: &[usize], heuristic: bool) -> BfState {
    let n = g.n();
    let mut st = BfState {
        order: Vec::new(),
        dist: vec![f64::INFINITY; n],
        preds: vec![Vec::new(); n],
        cycle: None,
    };
    let mut has_dist = vec![false; n];
    let mut in_q = vec![false; n];
    let mut count = vec![0usize; n];
    // pred_edge: NONE = absent, NONE - 1 = present with value None (sources)
    let mut pred_edge = vec![NONE; n];
    // recent_update[v] = (a, b); (NONE, NONE) is NetworkX's (None, None)
    let mut recent = vec![(NONE, NONE); n];
    let mut q = VecDeque::new();
    for &s in sources.iter().filter(|&&s| s < n) {
        if has_dist[s] {
            continue;
        }
        has_dist[s] = true;
        st.dist[s] = 0.0;
        st.order.push(s as u32);
        pred_edge[s] = NONE - 1;
        q.push_back(s);
        in_q[s] = true;
    }
    while let Some(u) = q.pop_front() {
        in_q[u] = false;
        if st.preds[u].iter().any(|&p| in_q[p as usize]) {
            continue;
        }
        let dist_u = st.dist[u];
        for (v, w) in g.neighbors(u) {
            let dist_v = dist_u + w;
            if dist_v < st.dist[v] {
                if heuristic {
                    let (a, b) = recent[u];
                    if v as u32 == a || v as u32 == b {
                        st.preds[v].push(u as u32);
                        st.cycle = Some(v as u32);
                        return st;
                    }
                    recent[v] = if pred_edge[v] == u as u32 {
                        recent[u]
                    } else {
                        (u as u32, v as u32)
                    };
                }
                if !in_q[v] {
                    q.push_back(v);
                    in_q[v] = true;
                    count[v] += 1;
                    if count[v] == n {
                        st.cycle = Some(v as u32);
                        return st;
                    }
                }
                if !has_dist[v] {
                    has_dist[v] = true;
                    st.order.push(v as u32);
                }
                st.dist[v] = dist_v;
                st.preds[v].clear();
                st.preds[v].push(u as u32);
                pred_edge[v] = u as u32;
            } else if has_dist[v] && dist_v == st.dist[v] {
                st.preds[v].push(u as u32);
            }
        }
    }
    st
}

/// First path NetworkX's `_build_paths_from_predecessors(sources, target, pred)`
/// yields: depth-first over predecessor lists from `target`, never revisiting a
/// node on the current stack. `None` when the search ends without one.
///
/// `seen` is scratch of length n, all `false` on entry and again on return (only
/// the nodes on the stack are marked), so one buffer serves every target and
/// building all paths costs their total length, not targets x n.
pub fn first_path(
    st: &BfState,
    is_source: &[bool],
    target: usize,
    seen: &mut [bool],
) -> Option<Vec<u32>> {
    seen[target] = true;
    let mut stack: Vec<(usize, usize)> = vec![(target, 0)];
    loop {
        let top = stack.len() - 1;
        let (node, i) = stack[top];
        if is_source[node] {
            for &(p, _) in &stack {
                seen[p] = false;
            }
            return Some(stack.iter().rev().map(|&(p, _)| p as u32).collect());
        }
        if st.preds[node].len() > i {
            stack[top].1 = i + 1;
            let next = st.preds[node][i] as usize;
            if seen[next] {
                continue;
            }
            seen[next] = true;
            stack.push((next, 0));
        } else {
            seen[node] = false;
            stack.pop();
            if stack.is_empty() {
                return None;
            }
        }
    }
}

/// `G` plus NetworkX's helper node from `negative_edge_cycle`: a new last node
/// with an arc of weight 1 (the default) to every node, in node order. In an
/// undirected graph that edge is also an arc back, last in each node's row
/// (where NetworkX's adjacency puts the new neighbour).
pub fn with_super_source(g: &CsrGraph, undirected: bool) -> CsrGraph {
    let n = g.n();
    let extra = if undirected { 2 * n } else { n };
    let mut b = CsrBuilder::with_capacity(n + 1, g.arcs() + extra);
    for u in 0..n {
        for (v, w) in g.neighbors(u) {
            b.push_arc(v as u32, w);
        }
        if undirected {
            b.push_arc(n as u32, 1.0);
        }
        b.end_row();
    }
    for v in 0..n {
        b.push_arc(v as u32, 1.0);
    }
    b.end_row();
    b.finish()
}

/// Johnson's reweighted arcs `w + h[u] - h[v]` (NetworkX's `new_weight`, same
/// evaluation order), or `None` if one is negative (NetworkX's Dijkstra could
/// then raise; the caller lets NetworkX run it).
pub fn johnson_weights(g: &CsrGraph, h: &[f64]) -> Option<CsrGraph> {
    let n = g.n();
    let mut b = CsrBuilder::with_capacity(n, g.arcs());
    for u in 0..n {
        for (v, w) in g.neighbors(u) {
            let nw = (w + h[u]) - h[v];
            if nw < 0.0 || nw.is_nan() {
                return None;
            }
            b.push_arc(v as u32, nw);
        }
        b.end_row();
    }
    Some(b.finish())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn distances_and_all_equal_predecessors() {
        // 0 -> 1 (1), 0 -> 2 (1), 1 -> 3 (1), 2 -> 3 (1), 3 -> 4 (-2)
        let g = CsrGraph::from_arcs(
            5,
            &[
                (0, 1, 1.0),
                (0, 2, 1.0),
                (1, 3, 1.0),
                (2, 3, 1.0),
                (3, 4, -2.0),
            ],
        );
        let st = inner_bellman_ford(&g, &[0], true);
        assert!(st.cycle.is_none());
        assert_eq!(st.order, vec![0, 1, 2, 3, 4]);
        assert_eq!(st.dist[4], 0.0);
        assert_eq!(st.preds[3], vec![1, 2]);
        let src = [true, false, false, false, false];
        assert_eq!(
            first_path(&st, &src, 4, &mut vec![false; st.preds.len()]),
            Some(vec![0, 1, 3, 4])
        );
    }

    #[test]
    fn negative_cycle_detected() {
        let g = CsrGraph::from_arcs(3, &[(0, 1, 1.0), (1, 2, -3.0), (2, 1, 1.0)]);
        assert!(inner_bellman_ford(&g, &[0], true).cycle.is_some());
        assert!(inner_bellman_ford(&g, &[0], false).cycle.is_some());
        let aug = with_super_source(&g, false);
        assert!(inner_bellman_ford(&aug, &[3], true).cycle.is_some());
        let ok = CsrGraph::from_arcs(2, &[(0, 1, -1.0)]);
        assert!(
            inner_bellman_ford(&with_super_source(&ok, false), &[2], true)
                .cycle
                .is_none()
        );
    }

    #[test]
    fn johnson_reweighting_is_non_negative() {
        let g = CsrGraph::from_arcs(3, &[(0, 1, -1.0), (1, 2, 2.0), (0, 2, 0.0)]);
        let st = inner_bellman_ford(&g, &[0, 1, 2], true);
        let h: Vec<f64> = (0..3).map(|v| st.dist[v]).collect();
        let r = johnson_weights(&g, &h).unwrap();
        assert!(r.arc_list().iter().all(|&(_, _, w)| w >= 0.0));
    }
}
