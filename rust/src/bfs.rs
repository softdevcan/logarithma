//! Unweighted shortest paths (breadth-first search) on a `CsrGraph`. Plain Rust (no PyO3).
//!
//! The kernels mirror `networkx.algorithms.shortest_paths.unweighted` step for step,
//! so with the same adjacency order they discover nodes in the same order and keep
//! the same parent (the first discoverer):
//! * `bfs_in`           <-> `_single_shortest_path_length` / `_single_shortest_path`
//! * `predecessor_in`   <-> `predecessor`
//! * `bidirectional_in` <-> `_bidirectional_pred_succ`
//!
//! Arc weights are ignored. State lives in a reusable [`Scratch`]: `dist` holds the
//! level, `parent` the first discoverer, so a run costs O(nodes it reaches).

use rayon::prelude::*;

use crate::graph::CsrGraph;
use crate::sssp::{Reached, Scratch, NONE};

/// BFS from `sources` into `sc`; returns the reached nodes in discovery order
/// (sources first). A level `l` is expanded only while `l < cutoff`, like
/// NetworkX's `while nextlevel and cutoff > level` (a NaN cutoff expands nothing).
/// Out-of-range and repeated sources are ignored.
pub fn bfs_in(g: &CsrGraph, sc: &mut Scratch, sources: &[usize], cutoff: Option<f64>) -> Vec<u32> {
    let n = g.n();
    sc.begin(n);
    let mut order: Vec<u32> = Vec::new();
    for &s in sources.iter().filter(|&&s| s < n) {
        if !sc.current(s) {
            sc.touch(s);
            sc.dist[s] = 0.0;
            order.push(s as u32);
        }
    }
    let mut head = 0;
    while head < order.len() {
        let v = order[head] as usize;
        head += 1;
        let level = sc.dist[v];
        if let Some(c) = cutoff {
            // levels are non-decreasing along `order`: nothing later is expanded either
            #[allow(clippy::neg_cmp_op_on_partial_ord)]
            if !(level < c) {
                break;
            }
        }
        for (w, _) in g.neighbors(v) {
            if !sc.current(w) {
                sc.touch(w);
                sc.dist[w] = level + 1.0;
                sc.parent[w] = v as u32;
                order.push(w as u32);
            }
        }
    }
    order
}

/// Levels of every reached node, for many single-source runs in parallel (rayon;
/// one scratch per worker). `dist` holds levels, in discovery order.
pub fn bfs_many(g: &CsrGraph, sources: &[usize], cutoff: Option<f64>) -> Vec<Reached> {
    sources
        .par_iter()
        .map_init(
            || Scratch::new(g.n()),
            |sc, &s| {
                let order = bfs_in(g, sc, &[s], cutoff);
                let dist = order.iter().map(|&v| sc.dist[v as usize]).collect();
                Reached { order, dist }
            },
        )
        .collect()
}

/// Result of [`predecessor_in`]: discovered nodes with their levels, and every
/// predecessor on a shortest path as `(position of the node in order, predecessor)`
/// pairs in the order NetworkX appends them.
#[derive(Debug, Clone, PartialEq)]
pub struct Preds {
    pub order: Vec<u32>,
    pub level: Vec<u32>,
    pub pairs: Vec<(u32, u32)>,
}

/// NetworkX `predecessor(G, source, cutoff=...)`: level `l` is expanded when
/// `l == 0` or not `cutoff <= l` (NetworkX breaks after a level when
/// `cutoff and cutoff <= level`; pass `None` for a falsy cutoff).
pub fn predecessor_in(g: &CsrGraph, sc: &mut Scratch, source: usize, cutoff: Option<f64>) -> Preds {
    let n = g.n();
    sc.begin(n);
    let mut out = Preds {
        order: Vec::new(),
        level: Vec::new(),
        pairs: Vec::new(),
    };
    if source >= n {
        return out;
    }
    sc.touch(source);
    sc.dist[source] = 0.0;
    sc.seen[source] = 0.0; // position in `order`
    out.order.push(source as u32);
    out.level.push(0);
    let mut head = 0;
    while head < out.order.len() {
        let v = out.order[head] as usize;
        head += 1;
        let level = sc.dist[v];
        if level > 0.0 && cutoff.is_some_and(|c| c <= level) {
            break;
        }
        let next = level + 1.0;
        for (w, _) in g.neighbors(v) {
            if !sc.current(w) {
                sc.touch(w);
                sc.dist[w] = next;
                sc.seen[w] = out.order.len() as f64;
                out.pairs.push((out.order.len() as u32, v as u32));
                out.order.push(w as u32);
                out.level.push(next as u32);
            } else if sc.dist[w] == next {
                out.pairs.push((sc.seen[w] as u32, v as u32));
            }
        }
    }
    out
}

/// Bidirectional BFS from `s` to `t` (NetworkX `_bidirectional_pred_succ` +
/// `bidirectional_shortest_path`): `sc[0]` holds `pred`, `sc[1]` holds `succ`.
/// `bwd` is the reverse graph (the same graph for undirected input).
/// Returns the path, or `None` when `t` is unreachable.
pub fn bidirectional_in(
    fwd: &CsrGraph,
    bwd: &CsrGraph,
    sc: &mut [Scratch; 2],
    s: usize,
    t: usize,
) -> Option<Vec<u32>> {
    let n = fwd.n();
    if s >= n || t >= n || bwd.n() != n {
        return None;
    }
    if s == t {
        return Some(vec![s as u32]);
    }
    sc[0].begin(n);
    sc[1].begin(n);
    sc[0].touch(s);
    sc[1].touch(t);
    let mut fringe: [Vec<usize>; 2] = [vec![s], vec![t]];
    while !fringe[0].is_empty() && !fringe[1].is_empty() {
        let dir = if fringe[0].len() <= fringe[1].len() {
            0
        } else {
            1
        };
        let g = if dir == 0 { fwd } else { bwd };
        let this_level = std::mem::take(&mut fringe[dir]);
        for v in this_level {
            for (w, _) in g.neighbors(v) {
                if !sc[dir].current(w) {
                    sc[dir].touch(w);
                    sc[dir].parent[w] = v as u32;
                    fringe[dir].push(w);
                }
                if sc[1 - dir].current(w) {
                    return Some(join(sc, w));
                }
            }
        }
    }
    None
}

/// Path source..w via `pred` (`sc[0]`), then w..target via `succ` (`sc[1]`).
fn join(sc: &[Scratch; 2], w: usize) -> Vec<u32> {
    let mut path = Vec::new();
    let mut cur = w as u32;
    while cur != NONE {
        path.push(cur);
        cur = sc[0].parent(cur as usize);
    }
    path.reverse();
    let mut cur = sc[1].parent(w);
    while cur != NONE {
        path.push(cur);
        cur = sc[1].parent(cur as usize);
    }
    path
}

#[cfg(test)]
mod tests {
    use super::*;

    // 0 -> 1, 0 -> 2, 1 -> 3, 2 -> 3, 3 -> 4; 5 isolated
    fn g() -> CsrGraph {
        CsrGraph::from_arcs(
            6,
            &[
                (0, 1, 1.0),
                (0, 2, 1.0),
                (1, 3, 1.0),
                (2, 3, 1.0),
                (3, 4, 1.0),
            ],
        )
    }

    fn rev(f: &CsrGraph) -> CsrGraph {
        CsrGraph::from_arcs(
            f.n(),
            &f.arc_list()
                .iter()
                .map(|&(u, v, w)| (v as u32, u as u32, w))
                .collect::<Vec<_>>(),
        )
    }

    #[test]
    fn levels_order_and_first_discoverer() {
        let f = g();
        let mut sc = Scratch::new(f.n());
        let order = bfs_in(&f, &mut sc, &[0], None);
        assert_eq!(order, vec![0, 1, 2, 3, 4]);
        assert_eq!(
            order
                .iter()
                .map(|&v| sc.dist[v as usize])
                .collect::<Vec<_>>(),
            vec![0.0, 1.0, 1.0, 2.0, 3.0]
        );
        assert_eq!(sc.path_to(4), vec![0, 1, 3, 4]); // 1 discovers 3 before 2 does
        assert!(!sc.current(5));
    }

    #[test]
    fn cutoff_like_networkx() {
        let f = g();
        let mut sc = Scratch::new(f.n());
        assert_eq!(bfs_in(&f, &mut sc, &[0], Some(1.0)), vec![0, 1, 2]);
        assert_eq!(bfs_in(&f, &mut sc, &[0], Some(1.5)), vec![0, 1, 2, 3]);
        assert_eq!(bfs_in(&f, &mut sc, &[0], Some(0.0)), vec![0]);
        assert_eq!(bfs_in(&f, &mut sc, &[0], Some(f64::NAN)), vec![0]);
        assert_eq!(bfs_in(&f, &mut sc, &[0], Some(f64::INFINITY)).len(), 5);
    }

    #[test]
    fn many_equals_single_runs() {
        let f = g();
        let many = bfs_many(&f, &[0, 3, 5], None);
        let mut sc = Scratch::new(f.n());
        for (i, s) in [0, 3, 5].into_iter().enumerate() {
            let order = bfs_in(&f, &mut sc, &[s], None);
            assert_eq!(many[i].order, order);
        }
    }

    #[test]
    fn predecessor_lists_and_cutoff() {
        let f = g();
        let mut sc = Scratch::new(f.n());
        let p = predecessor_in(&f, &mut sc, 0, None);
        assert_eq!(p.order, vec![0, 1, 2, 3, 4]);
        assert_eq!(p.level, vec![0, 1, 1, 2, 3]);
        // node 3 (position 3) gets predecessors 1 then 2
        assert_eq!(p.pairs, vec![(1, 0), (2, 0), (3, 1), (3, 2), (4, 3)]);
        // cutoff 1: break after discovering level 1; negative cutoff still expands level 0
        assert_eq!(
            predecessor_in(&f, &mut sc, 0, Some(1.0)).order,
            vec![0, 1, 2]
        );
        assert_eq!(
            predecessor_in(&f, &mut sc, 0, Some(-1.0)).order,
            vec![0, 1, 2]
        );
    }

    #[test]
    fn bidirectional_paths() {
        let f = g();
        let b = rev(&f);
        let mut sc = [Scratch::new(f.n()), Scratch::new(f.n())];
        assert_eq!(
            bidirectional_in(&f, &b, &mut sc, 0, 4),
            Some(vec![0, 1, 3, 4])
        );
        assert_eq!(bidirectional_in(&f, &b, &mut sc, 0, 0), Some(vec![0]));
        assert_eq!(bidirectional_in(&f, &b, &mut sc, 4, 0), None);
        assert_eq!(bidirectional_in(&f, &b, &mut sc, 0, 5), None);
        assert_eq!(bidirectional_in(&f, &b, &mut sc, 0, 99), None);
    }
}
