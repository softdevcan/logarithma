//! A* step by step like NetworkX's `astar_path` (`shortest_paths/astar.py`, the same loop
//! in 3.4-3.7): same expansions, same heuristic calls in the same order, same path.
//!
//! Plain Rust, no PyO3: the heuristic is a closure, which may give up. The queue orders by
//! `(cost + h, push counter)`, a total order as long as no priority is NaN, so any
//! heap pops like Python's `heapq`. Weights must be non-negative.

use std::cmp::Ordering;
use std::collections::BinaryHeap;

use crate::graph::CsrGraph;
use crate::sssp::{Scratch, NONE};

/// `parent` of the source once explored (NetworkX's `explored[source] = None`); `NONE`
/// is "not explored". No node has this id: the Python layer rejects graphs that large.
const ROOT: u32 = u32::MAX - 1;
/// Integers below this are exact in f64, and no other integer rounds to one of them.
pub const EXACT: f64 = 9007199254740992.0;

#[derive(Debug, PartialEq)]
pub enum Outcome {
    Path(Vec<u32>),
    NoPath,
    /// NetworkX must decide: the closure gave up or f64 would not order like Python.
    Unsupported,
}

struct Item {
    priority: f64,
    counter: u64,
    cost: f64,
    node: u32,
    parent: u32,
}

impl Ord for Item {
    /// Reversed: `BinaryHeap` pops the greatest. Priorities are never NaN.
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .priority
            .partial_cmp(&self.priority)
            .unwrap_or(Ordering::Equal)
            .then(other.counter.cmp(&self.counter))
    }
}

impl PartialOrd for Item {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl PartialEq for Item {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other) == Ordering::Equal
    }
}

impl Eq for Item {}

/// `h(v)`: the heuristic from `v` to `t`, None if its value cannot be reproduced. Called
/// when `v` is first enqueued (again for a node `cutoff` keeps out, as in NetworkX).
/// `int_costs`: NetworkX's costs are Python ints, so priorities must be exact.
///
/// In `sc`, `seen` holds the enqueued cost, `dist` the heuristic, `parent` the explored parent.
#[allow(clippy::too_many_arguments)]
pub fn astar_in<E>(
    g: &CsrGraph,
    sc: &mut Scratch,
    s: usize,
    t: usize,
    cutoff: Option<f64>,
    int_costs: bool,
    mut h: impl FnMut(usize) -> Result<Option<f64>, E>,
) -> Result<Outcome, E> {
    sc.begin(g.n());
    let mut heap = BinaryHeap::new();
    let mut counter = 0u64;
    heap.push(Item {
        priority: 0.0,
        counter,
        cost: 0.0,
        node: s as u32,
        parent: ROOT,
    });
    while let Some(item) = heap.pop() {
        let u = item.node as usize;
        if u == t {
            let mut path = vec![item.node];
            let mut node = item.parent;
            while node != ROOT {
                if path.len() > g.n() {
                    return Ok(Outcome::Unsupported);
                }
                path.push(node);
                node = sc.parent[node as usize];
            }
            path.reverse();
            return Ok(Outcome::Path(path));
        }
        sc.touch(u);
        if sc.parent[u] != NONE && (sc.parent[u] == ROOT || sc.seen[u] < item.cost) {
            continue;
        }
        sc.parent[u] = item.parent;
        for (v, w) in g.neighbors(u) {
            let cost = item.cost + w;
            sc.touch(v);
            let hv = if sc.seen[v].is_nan() {
                match h(v)? {
                    Some(x) => x,
                    None => return Ok(Outcome::Unsupported),
                }
            } else if sc.seen[v] <= cost {
                continue;
            } else {
                sc.dist[v]
            };
            let priority = cost + hv;
            if priority.is_nan()
                || (int_costs && priority.is_finite() && priority.abs() >= EXACT)
                || (priority.is_infinite() && cost.is_finite() && hv.is_finite())
            {
                return Ok(Outcome::Unsupported);
            }
            if cutoff.is_some_and(|c| priority > c) {
                continue;
            }
            sc.seen[v] = cost;
            sc.dist[v] = hv;
            counter += 1;
            heap.push(Item {
                priority,
                counter,
                cost,
                node: v as u32,
                parent: u as u32,
            });
        }
    }
    Ok(Outcome::NoPath)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(g: &CsrGraph, t: usize, cutoff: Option<f64>, h: &[f64]) -> (Outcome, Vec<usize>) {
        let mut calls = Vec::new();
        let mut sc = Scratch::new(g.n());
        let out = astar_in(g, &mut sc, 0, t, cutoff, false, |v| {
            calls.push(v);
            Ok::<_, ()>((h[v] != -1.0).then_some(h[v]))
        });
        (out.unwrap(), calls)
    }

    fn sample() -> CsrGraph {
        CsrGraph::from_arcs(
            5,
            &[
                (0, 1, 1.0),
                (0, 2, 4.0),
                (1, 2, 1.0),
                (2, 3, 1.0),
                (1, 0, 0.0),
            ],
        )
    }

    #[test]
    fn path_and_one_heuristic_call_per_enqueued_node() {
        let (out, calls) = run(&sample(), 3, None, &[2.0, 2.0, 1.0, 0.0, 0.0]);
        assert_eq!(out, Outcome::Path(vec![0, 1, 2, 3]));
        assert_eq!(calls, [1, 2, 0, 3]); // the source too, when an arc leads back to it
    }

    #[test]
    fn inadmissible_heuristic_reopens_like_networkx() {
        // node 1 looks bad: 2 is explored through 0 first, then again through 1
        let (out, _) = run(&sample(), 3, None, &[0.0, 4.5, 0.0, 9.0, 0.0]);
        assert_eq!(out, Outcome::Path(vec![0, 1, 2, 3]));
    }

    #[test]
    fn cutoff_no_path_and_source_is_target() {
        let h = [0.0; 5];
        assert_eq!(run(&sample(), 3, Some(2.5), &h).0, Outcome::NoPath);
        assert_eq!(run(&sample(), 4, None, &h).0, Outcome::NoPath);
        assert_eq!(
            run(&sample(), 0, None, &h),
            (Outcome::Path(vec![0]), vec![])
        );
    }

    #[test]
    fn gives_up() {
        for bad in [f64::NAN, -1.0] {
            let (out, calls) = run(&sample(), 3, None, &[0.0, 0.0, bad, 0.0, 0.0]);
            assert_eq!((out, calls), (Outcome::Unsupported, vec![1, 2]));
        }
    }
}
