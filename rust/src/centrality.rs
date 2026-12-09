//! Shortest-path centralities on a `CsrGraph`. Plain Rust (no PyO3).
//!
//! Results equal NetworkX's bit for bit, so the floating-point operations are
//! done in NetworkX's order:
//! * per source, `single_source_basic` mirrors `_single_source_shortest_path_basic`
//!   (BFS) and `_single_source_dijkstra_path_basic` (Dijkstra, including its sigma
//!   quirks: the source's count is doubled when it is popped, and an equal-length
//!   arc into an already settled node still counts) and `dependency` mirrors the
//!   back-propagation of `_accumulate_basic`;
//! * sources run in parallel, but their dependencies are added into the totals
//!   sequentially in source order (`betweenness`), as NetworkX's loop does;
//! * closeness sums distances in settle order with CPython's `sum()` algorithm
//!   (Neumaier compensated summation, Python >= 3.12) or exact integer sums.

use std::cmp::Reverse;
use std::collections::BinaryHeap;

use rayon::prelude::*;

use crate::graph::CsrGraph;
use crate::sssp::{self, Scratch};

const NIL: u32 = u32::MAX;

/// Reusable per-source state. All per-node buffers start zeroed (no O(n) write
/// on creation) and an entry is reset by `touch` before its first use in a run,
/// so a run costs O(nodes and arcs it reaches).
pub struct Work {
    stamp: Vec<u32>,
    epoch: u32,
    dist: Vec<f64>,
    seen: Vec<f64>,
    settled: Vec<bool>,
    sigma: Vec<f64>,
    delta: Vec<f64>,
    /// Predecessor lists (NetworkX's `P`) as linked lists in one arena, in
    /// append order: `pred_head[v]` / `pred_tail[v]` index `arena`.
    pred_head: Vec<u32>,
    pred_tail: Vec<u32>,
    /// `(predecessor, next entry)`.
    arena: Vec<(u32, u32)>,
    /// Settle order (NetworkX's `S`).
    order: Vec<u32>,
    /// What NetworkX adds to the total for `order[i]`: its dependency at the
    /// moment it is popped, which later pops can still change through
    /// zero-weight cycles.
    credit: Vec<f64>,
    heap: BinaryHeap<Reverse<(u64, u64)>>,
    /// `pred` of each heap entry, indexed by its push counter.
    push_pred: Vec<u32>,
}

impl Work {
    pub fn new(n: usize) -> Self {
        Work {
            stamp: vec![0; n],
            epoch: 0,
            dist: vec![0.0; n],
            seen: vec![0.0; n],
            settled: vec![false; n],
            sigma: vec![0.0; n],
            delta: vec![0.0; n],
            pred_head: vec![0; n],
            pred_tail: vec![0; n],
            arena: Vec::new(),
            order: Vec::new(),
            credit: Vec::new(),
            heap: BinaryHeap::new(),
            push_pred: Vec::new(),
        }
    }

    fn begin(&mut self) {
        self.epoch = self.epoch.wrapping_add(1);
        if self.epoch == 0 {
            self.stamp.fill(0);
            self.epoch = 1;
        }
        self.order.clear();
        self.heap.clear();
        self.push_pred.clear();
        self.arena.clear();
    }

    #[inline]
    fn known(&self, v: usize) -> bool {
        self.stamp[v] == self.epoch
    }

    #[inline]
    fn touch(&mut self, v: usize) {
        if self.stamp[v] != self.epoch {
            self.stamp[v] = self.epoch;
            self.settled[v] = false;
            self.sigma[v] = 0.0;
            self.delta[v] = 0.0;
            self.pred_head[v] = NIL;
        }
    }

    /// `P[v].append(p)`.
    #[inline]
    fn add_pred(&mut self, v: usize, p: usize) {
        let e = self.arena.len() as u32;
        self.arena.push((p as u32, NIL));
        if self.pred_head[v] == NIL {
            self.pred_head[v] = e;
        } else {
            self.arena[self.pred_tail[v] as usize].1 = e;
        }
        self.pred_tail[v] = e;
    }

    /// Settle order of the last run.
    pub fn order(&self) -> &[u32] {
        &self.order
    }

    /// Distance of a node settled in the last run.
    pub fn dist(&self, v: usize) -> f64 {
        self.dist[v]
    }

    /// Dependency of a node settled in the last run (after [`dependency`]).
    pub fn delta(&self, v: usize) -> f64 {
        self.delta[v]
    }
}

/// Shortest paths from `s` counting paths: BFS when `weighted` is false
/// (arc weights ignored), Dijkstra otherwise (non-negative weights; the caller
/// checks). Fills settle order, distances, path counts and predecessor lists.
pub fn single_source_basic(g: &CsrGraph, w: &mut Work, s: usize, weighted: bool) {
    w.begin();
    if s >= g.n() {
        return;
    }
    if weighted {
        dijkstra_basic(g, w, s)
    } else {
        bfs_basic(g, w, s)
    }
}

fn bfs_basic(g: &CsrGraph, w: &mut Work, s: usize) {
    w.touch(s);
    w.sigma[s] = 1.0;
    w.dist[s] = 0.0;
    w.settled[s] = true; // "in D"
    w.order.push(s as u32);
    let mut head = 0;
    while head < w.order.len() {
        let v = w.order[head] as usize;
        head += 1;
        let (dv, sigmav) = (w.dist[v], w.sigma[v]);
        for (x, _) in g.neighbors(v) {
            if !w.known(x) || !w.settled[x] {
                w.touch(x);
                w.settled[x] = true;
                w.dist[x] = dv + 1.0;
                w.order.push(x as u32);
            }
            if w.dist[x] == dv + 1.0 {
                w.sigma[x] += sigmav;
                w.add_pred(x, v);
            }
        }
    }
}

fn dijkstra_basic(g: &CsrGraph, w: &mut Work, s: usize) {
    let push = |w: &mut Work, d: f64, pred: usize, v: usize| {
        let c = w.push_pred.len() as u64;
        w.push_pred.push(pred as u32);
        w.heap.push(Reverse((d.to_bits(), (c << 32) | v as u64)));
    };
    w.touch(s);
    w.sigma[s] = 1.0;
    w.seen[s] = 0.0;
    push(w, 0.0, s, s);
    while let Some(Reverse((bits, key))) = w.heap.pop() {
        let (d, v) = (f64::from_bits(bits), (key & 0xFFFF_FFFF) as usize);
        if w.settled[v] {
            continue;
        }
        let pred = w.push_pred[(key >> 32) as usize] as usize;
        w.sigma[v] += w.sigma[pred]; // for the source: sigma doubles, as in NetworkX
        w.order.push(v as u32);
        w.dist[v] = d;
        w.settled[v] = true;
        for (x, cost) in g.neighbors(v) {
            let vx = d + cost;
            let unseen = !w.known(x);
            if unseen {
                w.touch(x);
            }
            // `w not in D and (w not in seen or vw_dist < seen[w])`
            if !w.settled[x] && (unseen || vx < w.seen[x]) {
                w.seen[x] = vx;
                push(w, vx, v, x);
                w.sigma[x] = 0.0;
                w.pred_head[x] = NIL; // `P[w] = [v]`
                w.add_pred(x, v);
            } else if vx == w.seen[x] {
                // equal path (also into a settled node through a zero-weight arc)
                w.sigma[x] += w.sigma[v];
                w.add_pred(x, v);
            }
        }
    }
}

/// NetworkX `_accumulate_basic` back-propagation for the last run: fills each
/// settled node's dependency (read with [`Work::delta`]) and records, per settle
/// position, the value NetworkX adds to the total when it pops that node.
pub fn dependency(w: &mut Work) {
    w.credit.clear();
    w.credit.resize(w.order.len(), 0.0);
    for i in (0..w.order.len()).rev() {
        let x = w.order[i] as usize;
        let coeff = (1.0 + w.delta[x]) / w.sigma[x];
        let mut e = w.pred_head[x];
        while e != NIL {
            let (v, next) = w.arena[e as usize];
            let v = v as usize;
            w.delta[v] += w.sigma[v] * coeff;
            e = next;
        }
        w.credit[i] = w.delta[x]; // `betweenness[w] += delta[w]` right after the loop
    }
}

/// One source's contribution: `(settle order, dependency of each)`.
pub type Contribution = (Vec<u32>, Vec<f64>);

/// Contributions of `sources`, computed in parallel, returned in source order.
pub fn contributions(g: &CsrGraph, sources: &[usize], weighted: bool) -> Vec<Contribution> {
    sources
        .par_iter()
        .map_init(
            || Work::new(g.n()),
            |w, &s| {
                single_source_basic(g, w, s, weighted);
                dependency(w);
                (w.order.clone(), w.credit.clone())
            },
        )
        .collect()
}

/// Add contributions into `bc` in source order, like NetworkX's loop:
/// `bc[w] += delta[w]` for `w != s` (plain), or `bc[s] += len(S) - 1` then
/// `bc[w] += delta[w] + 1` (endpoints).
pub fn accumulate(bc: &mut [f64], sources: &[usize], parts: &[Contribution], endpoints: bool) {
    for (&s, (order, delta)) in sources.iter().zip(parts) {
        if endpoints {
            // `order` holds at least the source for every valid source id
            bc[s] += order.len().saturating_sub(1) as f64;
        }
        // each node is credited once per source, so the order inside one
        // source does not change any total (the credited values are pop-time ones)
        for (&v, &d) in order.iter().zip(delta) {
            let v = v as usize;
            if v != s {
                bc[v] += if endpoints { d + 1.0 } else { d };
            }
        }
    }
}

/// Unnormalized betweenness of every node (NetworkX's value before `_rescale`),
/// processing sources in chunks so memory stays bounded.
pub fn betweenness(
    g: &CsrGraph,
    sources: &[usize],
    weighted: bool,
    endpoints: bool,
    chunk: usize,
) -> Vec<f64> {
    let mut bc = vec![0.0; g.n()];
    for part in sources.chunks(chunk.max(1)) {
        let parts = contributions(g, part, weighted);
        accumulate(&mut bc, part, &parts, endpoints);
    }
    bc
}

/// CPython's `sum()` of floats (Python >= 3.12): Neumaier compensated summation,
/// compensation added at the end only when non-zero and finite. Only for runs of
/// floats: CPython 3.12 adds an int met mid-stream without compensation (3.14
/// with it), which is one reason graphs mixing int and float weights go to NetworkX.
pub fn py_fsum_like(values: impl IntoIterator<Item = f64>) -> f64 {
    let (mut hi, mut lo) = (0.0f64, 0.0f64);
    for x in values {
        let t = hi + x;
        if hi.abs() >= x.abs() {
            lo += (hi - t) + x;
        } else {
            lo += (x - t) + hi;
        }
        hi = t;
    }
    if lo != 0.0 && lo.is_finite() {
        hi + lo
    } else {
        hi
    }
}

/// NetworkX `closeness_centrality` for each node in `nodes`, searching `g`
/// (pass the reverse graph for directed input, as NetworkX uses `G.reverse()`;
/// the order of equal distances never changes a sum, so any reverse order works).
/// Distances come from the plain BFS / Dijkstra kernels, in NetworkX's dict order.
/// `exact_int`: distances are exact integers (unweighted, or int weights whose
/// sums stay below 2^53), summed exactly like Python ints.
pub fn closeness(
    g: &CsrGraph,
    nodes: &[usize],
    weighted: bool,
    exact_int: bool,
    wf_improved: bool,
) -> Vec<f64> {
    let n_total = g.n();
    nodes
        .par_iter()
        .map_init(
            || Scratch::new(g.n()),
            |sc, &s| {
                let order = if weighted {
                    sssp::dijkstra_in(g, sc, &[s], None, None).order
                } else {
                    crate::bfs::bfs_in(g, sc, &[s], None)
                };
                let reached = order.len();
                let tot = if exact_int {
                    // Python int sum, then `float / int` (int rounded to nearest double)
                    let sum: u128 = order.iter().map(|&v| sc.dist(v as usize) as u128).sum();
                    sum as f64
                } else {
                    py_fsum_like(order.iter().map(|&v| sc.dist(v as usize)))
                };
                let mut c = 0.0;
                if tot > 0.0 && n_total > 1 {
                    c = (reached as f64 - 1.0) / tot;
                    if wf_improved {
                        c *= (reached as f64 - 1.0) / (n_total - 1) as f64;
                    }
                }
                c
            },
        )
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    // diamond 0 -> {1, 2} -> 3 -> 4
    fn diamond() -> CsrGraph {
        CsrGraph::from_arcs(
            5,
            &[
                (0, 1, 1.0),
                (0, 2, 1.0),
                (1, 3, 1.0),
                (2, 3, 1.0),
                (3, 4, 1.0),
            ],
        )
    }

    #[test]
    fn bfs_counts_paths_and_dependency() {
        let g = diamond();
        let mut w = Work::new(g.n());
        single_source_basic(&g, &mut w, 0, false);
        assert_eq!(w.order(), &[0, 1, 2, 3, 4]);
        assert_eq!(w.sigma[3], 2.0);
        dependency(&mut w);
        // through 1: half of the paths to 3 and 4
        assert_eq!(w.delta(1), 1.0);
        assert_eq!(w.delta(3), 1.0);
    }

    #[test]
    fn dijkstra_doubles_source_sigma_like_networkx() {
        let g = diamond();
        let mut w = Work::new(g.n());
        single_source_basic(&g, &mut w, 0, true);
        assert_eq!(w.sigma[0], 2.0);
        assert_eq!(w.sigma[3], 4.0);
        dependency(&mut w);
        assert_eq!(w.delta(1), 1.0); // ratios equal the BFS run
    }

    #[test]
    fn betweenness_of_a_path() {
        // 0 -> 1 -> 2: only 1 lies between (0, 2)
        let g = CsrGraph::from_arcs(3, &[(0, 1, 1.0), (1, 2, 1.0)]);
        assert_eq!(
            betweenness(&g, &[0, 1, 2], false, false, 2),
            vec![0.0, 1.0, 0.0]
        );
        assert_eq!(
            betweenness(&g, &[0, 1, 2], true, true, 1),
            vec![2.0, 3.0, 2.0]
        );
    }

    #[test]
    fn zero_weight_cycle_credits_pop_time_dependency() {
        // 0 <-> 1 with weight 0: NetworkX credits 0.0 to both (later pops raise delta)
        let g = CsrGraph::from_arcs(2, &[(0, 1, 0.0), (1, 0, 0.0)]);
        assert_eq!(betweenness(&g, &[0, 1], true, false, 2), vec![0.0, 0.0]);
    }

    #[test]
    fn neumaier_matches_cpython() {
        // CPython 3.12+: sum([0.1] * 10) == 1.0 and sum([1e100, 1.0, -1e100, 1.0]) == 2.0
        assert_eq!(py_fsum_like([0.1; 10]), 1.0);
        assert_eq!(py_fsum_like([1e100, 1.0, -1e100, 1.0]), 2.0);
        assert_eq!(py_fsum_like([]), 0.0);
    }

    #[test]
    fn closeness_of_a_star() {
        // undirected star: centre 0 with leaves 1, 2, 3
        let arcs: Vec<(u32, u32, f64)> = (1..4).flat_map(|i| [(0, i, 1.0), (i, 0, 1.0)]).collect();
        let g = CsrGraph::from_arcs(4, &arcs);
        let c = closeness(&g, &[0, 1], false, true, true);
        assert_eq!(c[0], 1.0);
        assert_eq!(c[1], 3.0 / 5.0);
    }
}
