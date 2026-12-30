//! Floyd-Warshall, step by step like NetworkX's
//! `floyd_warshall_predecessor_and_distance` (`shortest_paths/dense.py`): same sums in
//! the same order, same predecessor among equal-length paths, same dict key order.
//!
//! Plain Rust, no PyO3. Within one step `w` the rows are updated in parallel. That is
//! NetworkX's sequential loop as long as row `w` does not change during its own step,
//! i.e. while `dist[w][w] == 0`; `run` therefore stops after the first step that makes
//! a diagonal entry negative (it never rises again, so the graph has a negative cycle).
//! `lg.floyd_warshall` starts from `from_arcs` and names the node its Python loop named:
//! `sequential_step` finishes that loop once `run` has stopped.

use rayon::prelude::*;

use crate::graph::CsrGraph;

/// "No predecessor".
pub const NONE: u32 = u32::MAX;
/// Matrix cells per parallel task: below this a step runs on one thread.
const TASK_CELLS: usize = 1 << 15;

/// Dense all-pairs state, row-major `n * n`.
pub struct Fw {
    n: usize,
    dist: Vec<f64>,
    /// Empty when predecessors are not wanted.
    pred: Vec<u32>,
    /// Row `u`: nodes in the order NetworkX inserts them in `pred[u]`. The first
    /// `initial[u]` are the arcs of `u`; without predecessors there are only those.
    keys: Vec<Vec<u32>>,
    initial: Vec<usize>,
    /// Whether `run` records new keys of `pred`.
    track_keys: bool,
    /// Nodes with an entry in `pred`, in NetworkX's insertion order.
    outer: Vec<u32>,
    negative: bool,
    /// First step `run` has not done, set when it stops on a negative diagonal.
    stopped: usize,
}

fn filled<T: Clone>(len: usize, value: T) -> Option<Vec<T>> {
    let mut v = Vec::new();
    v.try_reserve_exact(len).ok()?;
    v.resize(len, value);
    Some(v)
}

/// Whether every arc has a reverse arc of the same weight. An undirected NetworkX graph
/// can lack this: `D.to_undirected(as_view=True)` where `u -> v` and `v -> u` differ.
pub fn symmetric(g: &CsrGraph) -> bool {
    let mut arcs: Vec<(usize, usize, u64)> = Vec::with_capacity(g.arcs());
    for u in 0..g.n() {
        arcs.extend(g.neighbors(u).map(|(v, w)| (u, v, w.to_bits())));
    }
    let mut reversed: Vec<_> = arcs.iter().map(|&(u, v, w)| (v, u, w)).collect();
    arcs.sort_unstable();
    reversed.sort_unstable();
    arcs == reversed
}

impl Fw {
    /// Distances initialised to the arcs of `g`; None if the matrices do not fit in
    /// memory. `edge_order`: keys of an undirected graph in the order NetworkX < 3.7
    /// inserts them, walking `G.edges` and writing both directions of each edge
    /// (`g` must be `symmetric`).
    pub fn new(g: &CsrGraph, want_pred: bool, edge_order: bool) -> Option<Fw> {
        let n = g.n();
        let cells = n.checked_mul(n)?;
        let mut dist = filled(cells, f64::INFINITY)?;
        let mut pred = filled(if want_pred { cells } else { 0 }, NONE)?;
        let mut keys: Vec<Vec<u32>> = vec![Vec::new(); n];
        if want_pred {
            // a row holds each node once: reserved here, `run` never allocates for it
            // (a failed allocation there would abort the process)
            for row in &mut keys {
                row.try_reserve_exact(n).ok()?;
            }
        }
        let mut outer = Vec::new();
        let mut negative = false;
        for u in 0..n {
            let mut diagonal = 0.0;
            for (v, w) in g.neighbors(u) {
                dist[u * n + v] = w;
                if want_pred {
                    pred[u * n + v] = u as u32;
                }
                if v == u && w < 0.0 {
                    diagonal = w;
                    negative = true;
                }
                if edge_order && v < u {
                    continue; // written when the edge was met from v
                }
                if keys[u].is_empty() {
                    outer.push(u as u32);
                }
                keys[u].push(v as u32);
                if edge_order && v != u {
                    if keys[v].is_empty() {
                        outer.push(v as u32);
                    }
                    keys[v].push(u as u32);
                }
            }
            dist[u * n + u] = diagonal;
        }
        let initial = keys.iter().map(Vec::len).collect();
        Some(Fw {
            n,
            dist,
            pred,
            keys,
            initial,
            track_keys: want_pred,
            outer,
            negative,
            stopped: 0,
        })
    }

    /// Distances initialised as `lg.floyd_warshall` does: 0 on the diagonal, then every
    /// arc that is shorter than what is there (the first of equal parallel arcs; an
    /// infinite or NaN weight is no arc). There is no key order: `keys`, `arcs` and `outer` stay empty.
    /// None if the matrices do not fit in memory. Arc ends must be below `n`.
    pub fn from_arcs(n: usize, arcs: &[(u32, u32, f64)]) -> Option<Fw> {
        let cells = n.checked_mul(n)?;
        let mut fw = Fw {
            n,
            dist: filled(cells, f64::INFINITY)?,
            pred: filled(cells, NONE)?,
            keys: vec![Vec::new(); n],
            initial: vec![0; n],
            track_keys: false,
            outer: Vec::new(),
            negative: false,
            stopped: 0,
        };
        for u in 0..n {
            fw.dist[u * n + u] = 0.0;
        }
        for &(u, v, w) in arcs {
            let cell = u as usize * n + v as usize;
            if w < fw.dist[cell] {
                fw.dist[cell] = w;
                fw.pred[cell] = u;
                fw.negative |= u == v;
            }
        }
        Some(fw)
    }

    /// Steps `from..to` (intermediate nodes). Returns false once a negative cycle is
    /// known; the state is then that of the sequential loop before step `stopped()`.
    pub fn run(&mut self, from: usize, to: usize) -> bool {
        let n = self.n;
        if n == 0 || self.negative {
            return !self.negative;
        }
        let min_rows = TASK_CELLS.div_ceil(n);
        let parallel = n >= 2 * min_rows;
        for w in from..to.min(n) {
            let dist_w = self.dist[w * n..(w + 1) * n].to_vec();
            if self.pred.is_empty() {
                let step = |(u, row): (usize, &mut [f64])| {
                    if u != w {
                        relax(row, &dist_w, w);
                    }
                };
                if parallel {
                    self.dist
                        .par_chunks_mut(n)
                        .with_min_len(min_rows)
                        .enumerate()
                        .for_each(step);
                } else {
                    self.dist.chunks_mut(n).enumerate().for_each(step);
                }
            } else {
                let pred_w = self.pred[w * n..(w + 1) * n].to_vec();
                let track = self.track_keys;
                type Row<'a> = (usize, ((&'a mut [f64], &'a mut [u32]), &'a mut Vec<u32>));
                let step = |(u, ((row, pred), keys)): Row<'_>| {
                    if u != w {
                        relax_pred(row, pred, track.then_some(keys), &dist_w, &pred_w, w);
                    }
                };
                if parallel {
                    self.dist
                        .par_chunks_mut(n)
                        .zip(self.pred.par_chunks_mut(n))
                        .zip(self.keys.par_iter_mut())
                        .with_min_len(min_rows)
                        .enumerate()
                        .for_each(step);
                } else {
                    self.dist
                        .chunks_mut(n)
                        .zip(self.pred.chunks_mut(n))
                        .zip(self.keys.iter_mut())
                        .enumerate()
                        .for_each(step);
                }
            }
            if (0..n).any(|u| self.dist[u * n + u] < 0.0) {
                self.negative = true;
                self.stopped = w + 1;
                return false;
            }
        }
        true
    }

    /// The step to continue from with `sequential_step` after `run` returned false.
    pub fn stopped(&self) -> usize {
        self.stopped
    }

    /// Step `w` of the textbook triple loop on distances only, one thread, in place:
    /// with `dist[w][w] < 0` row `w` and `dist[u][w]` change while they are being read.
    pub fn sequential_step(&mut self, w: usize) {
        let n = self.n;
        let d = &mut self.dist;
        for u in 0..n {
            if d[u * n + w] == f64::INFINITY {
                continue;
            }
            for v in 0..n {
                let candidate = d[u * n + w] + d[w * n + v];
                if candidate < d[u * n + v] {
                    d[u * n + v] = candidate;
                }
            }
        }
    }

    /// The first node with a negative distance to itself.
    pub fn first_negative(&self) -> Option<usize> {
        (0..self.n).find(|&u| self.dist[u * self.n + u] < 0.0)
    }

    /// Distances from `u` (infinity: unreachable).
    pub fn dist(&self, u: usize) -> &[f64] {
        &self.dist[u * self.n..(u + 1) * self.n]
    }

    /// Predecessors on the paths from `u` (`NONE`: no entry).
    pub fn pred(&self, u: usize) -> &[u32] {
        &self.pred[u * self.n..(u + 1) * self.n]
    }

    /// Keys of `pred[u]` in insertion order.
    pub fn keys(&self, u: usize) -> &[u32] {
        &self.keys[u]
    }

    /// Out-neighbours of `u` in the order NetworkX first writes them.
    pub fn arcs(&self, u: usize) -> &[u32] {
        &self.keys[u][..self.initial[u]]
    }

    /// Keys of `pred` in insertion order.
    pub fn outer(&self) -> &[u32] {
        &self.outer
    }
}

fn relax(row: &mut [f64], dist_w: &[f64], w: usize) {
    let through = row[w];
    if through == f64::INFINITY {
        return; // inf + x is never smaller (inf, or NaN for x = -inf)
    }
    for (d, &x) in row.iter_mut().zip(dist_w) {
        let candidate = through + x;
        if candidate < *d {
            *d = candidate;
        }
    }
}

fn relax_pred(
    row: &mut [f64],
    pred: &mut [u32],
    mut keys: Option<&mut Vec<u32>>,
    dist_w: &[f64],
    pred_w: &[u32],
    w: usize,
) {
    let through = row[w];
    if through == f64::INFINITY {
        return;
    }
    for (v, (((d, p), &x), &q)) in row
        .iter_mut()
        .zip(pred.iter_mut())
        .zip(dist_w)
        .zip(pred_w)
        .enumerate()
    {
        let candidate = through + x;
        if candidate < *d {
            *d = candidate;
            if *p == NONE {
                if let Some(keys) = keys.as_deref_mut() {
                    keys.push(v as u32);
                }
            }
            *p = q;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn solve(g: &CsrGraph, want_pred: bool) -> Option<Fw> {
        let mut f = Fw::new(g, want_pred, false).unwrap();
        f.run(0, g.n()).then_some(f)
    }

    /// NetworkX's triple loop, one thread, no skipping.
    fn reference(g: &CsrGraph) -> (Vec<f64>, Vec<u32>, Vec<Vec<u32>>) {
        let n = g.n();
        let mut d = vec![f64::INFINITY; n * n];
        let mut p = vec![NONE; n * n];
        let mut keys = vec![Vec::new(); n];
        for u in 0..n {
            for (v, w) in g.neighbors(u) {
                d[u * n + v] = w;
                p[u * n + v] = u as u32;
                keys[u].push(v as u32);
            }
            d[u * n + u] = 0.0;
        }
        for w in 0..n {
            for u in 0..n {
                for v in 0..n {
                    let c = d[u * n + w] + d[w * n + v];
                    if d[u * n + v] > c {
                        d[u * n + v] = c;
                        if p[u * n + v] == NONE {
                            keys[u].push(v as u32);
                        }
                        p[u * n + v] = p[w * n + v];
                    }
                }
            }
        }
        (d, p, keys)
    }

    fn random(n: usize, arcs: usize, seed: u64, ties: bool) -> CsrGraph {
        let mut x = seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1;
        let mut next = || {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            x >> 11
        };
        let mut seen = std::collections::HashSet::new();
        let mut list = Vec::new();
        for _ in 0..arcs {
            let (u, v) = ((next() % n as u64) as u32, (next() % n as u64) as u32);
            if seen.insert((u, v)) {
                let r = next() % 1000;
                let w = if ties { (r % 3) as f64 } else { r as f64 * 0.1 };
                list.push((u, v, w));
            }
        }
        CsrGraph::from_arcs(n, &list)
    }

    #[test]
    fn equals_the_sequential_loop_serial_and_parallel() {
        // 300 nodes: several parallel tasks per step; 30: the one-thread path
        for (n, arcs) in [(1, 1), (30, 90), (300, 1200)] {
            for ties in [false, true] {
                let g = random(n, arcs, n as u64 + 7, ties);
                let (d, p, keys) = reference(&g);
                let f = solve(&g, true).unwrap();
                let only = solve(&g, false).unwrap();
                for u in 0..n {
                    assert_eq!(f.dist(u), &d[u * n..(u + 1) * n]);
                    assert_eq!(only.dist(u), f.dist(u));
                    assert_eq!(f.pred(u), &p[u * n..(u + 1) * n]);
                    assert_eq!(f.keys(u), &keys[u][..]);
                }
            }
        }
    }

    #[test]
    fn negative_arcs_and_cycles() {
        let ok = CsrGraph::from_arcs(3, &[(0, 1, 2.0), (1, 2, -1.0), (0, 2, 5.0)]);
        assert_eq!(solve(&ok, true).unwrap().dist(0), &[0.0, 2.0, 1.0]);
        let cycle = CsrGraph::from_arcs(3, &[(0, 1, 1.0), (1, 2, -3.0), (2, 0, 1.0)]);
        let selfloop = CsrGraph::from_arcs(1, &[(0, 0, -1.0)]);
        for g in [cycle, selfloop] {
            assert!(solve(&g, true).is_none() && solve(&g, false).is_none());
        }
    }

    #[test]
    fn from_arcs_keeps_the_first_shortest_arc() {
        let arcs = [
            (0, 1, 5.0),
            (0, 1, 2.0),
            (0, 1, 3.0),
            (0, 2, f64::INFINITY),
            (1, 2, f64::NAN),
            (1, 1, 4.0),
        ];
        let mut f = Fw::from_arcs(3, &arcs).unwrap();
        assert!(f.run(0, 3));
        assert_eq!(f.dist(0), &[0.0, 2.0, f64::INFINITY]);
        assert_eq!(f.pred(0), &[NONE, 0, NONE]);
        assert_eq!((f.dist(1)[1], f.pred(1)[1]), (0.0, NONE));
    }

    #[test]
    fn negative_cycle_continues_like_the_sequential_loop() {
        for seed in 1..60 {
            let n = 12;
            let g = random(n, 30, seed, false);
            let mut arcs = Vec::new();
            for u in 0..n {
                arcs.extend(g.neighbors(u).map(|(v, w)| (u as u32, v as u32, w - 30.0)));
            }
            let mut f = Fw::from_arcs(n, &arcs).unwrap();
            let mut plain = Fw::from_arcs(n, &arcs).unwrap();
            (0..n).for_each(|w| plain.sequential_step(w));
            if !f.run(0, n) {
                (f.stopped()..n).for_each(|w| f.sequential_step(w));
                assert!(f.first_negative().is_some());
            }
            assert_eq!(f.first_negative(), plain.first_negative());
            assert_eq!(f.dist, plain.dist);
        }
    }

    #[test]
    fn split_runs_and_empty_graph() {
        let g = random(40, 160, 3, true);
        let mut f = Fw::new(&g, true, false).unwrap();
        assert!(f.run(0, 13) && f.run(13, 40));
        let whole = solve(&g, true).unwrap();
        assert!((0..40).all(|u| f.dist(u) == whole.dist(u) && f.keys(u) == whole.keys(u)));
        assert!(solve(&CsrGraph::from_arcs(0, &[]), true).is_some());
    }

    #[test]
    fn symmetry() {
        let s = |arcs: &[(u32, u32, f64)]| symmetric(&CsrGraph::from_arcs(2, arcs));
        assert!(s(&[(0, 1, 1.0), (1, 0, 1.0), (1, 1, 3.0)]));
        assert!(!s(&[(0, 1, 1.0), (1, 0, 2.0)]) && !s(&[(0, 1, 1.0)]));
    }

    #[test]
    fn edge_order_keys() {
        // undirected 0-2, 1-2, 2-0 given as both arcs; row 2 lists 1 before 0
        let g = CsrGraph::from_arcs(3, &[(0, 2, 1.0), (1, 2, 1.0), (2, 1, 1.0), (2, 0, 1.0)]);
        let adjacency = Fw::new(&g, true, false).unwrap();
        assert_eq!(
            (adjacency.arcs(2), adjacency.outer()),
            (&[1, 0][..], &[0, 1, 2][..])
        );
        let edges = Fw::new(&g, true, true).unwrap();
        assert_eq!(
            (edges.arcs(2), edges.outer()),
            (&[0, 1][..], &[0, 2, 1][..])
        );
    }
}
