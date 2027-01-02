//! Duan, Mao, Mao, Shu, Yin (2025), "Breaking the Sorting Barrier for Directed Single-Source
//! Shortest Paths", arXiv:2504.17033v2, behind `lg.breaking_barrier_sssp`. Plain Rust, no PyO3.
//!
//! Algorithms 1-3 line by line with k = floor(log^{1/3} n), t = floor(log^{2/3} n),
//! l = ceil(log n / t), log base 2, on the constant-degree graph of section 2. Assumption
//! 2.1 holds everywhere: every comparison, value in D and bound is a `Key` (length, hops,
//! node), and Remark 3.4's u == Pred[v] counts as valid. Castro et al.'s correction to
//! Remark 3.8 (arXiv:2511.03007) is in: nodes a sub-call completes are deleted from D.
//!
//! Not the paper: D (Lemma 3.3) is `PullHeap`, a binary heap with lazy deletion behind the
//! lemma's interface, without its block structure or amortized bounds, and `base_case` has
//! no DecreaseKey. The paper's time bound is therefore not met.

use std::cmp::{Ordering, Reverse};
use std::collections::BinaryHeap;

use crate::graph::CsrGraph;
use crate::sssp::NONE;

// ---------------------------------------------------------------------------
// Constant-degree transform (section 2)
// ---------------------------------------------------------------------------

/// Every node becomes a cycle of zero-weight arcs with one slot per neighbour (in or out;
/// a node without neighbours gets one slot); the arc u -> v runs from u's slot for v to v's
/// slot for u. In- and out-degree are at most 2, distances stay the same.
struct Slots {
    /// Slots of node `v`: `first[v]..first[v + 1]`.
    first: Vec<u32>,
    /// Out-arcs of a slot: the next slot of its cycle, then its arc of the input graph.
    /// Unused entries have the head `NONE`.
    arcs: Vec<[(u32, f64); 2]>,
}

impl Slots {
    /// None if the slots do not fit u32 ids.
    fn new(g: &CsrGraph) -> Option<Slots> {
        let n = g.n();
        // arcs into every node, as (tail, number of the arc)
        let mut start = vec![0usize; n + 1];
        for u in 0..n {
            for (v, _) in g.neighbors(u) {
                start[v + 1] += 1;
            }
        }
        for v in 0..n {
            start[v + 1] += start[v];
        }
        let mut free = start.clone();
        let mut into = vec![(0u32, 0usize); g.arcs()];
        let mut arc = 0;
        for u in 0..n {
            for (v, _) in g.neighbors(u) {
                into[free[v]] = (u as u32, arc);
                free[v] += 1;
                arc += 1;
            }
        }

        let mut first = Vec::with_capacity(n + 1);
        first.push(0u32);
        let mut slots = 0usize;
        // (slot at the tail, slot at the head, weight) of every arc
        let mut ends = vec![(0u32, 0u32, 0f64); g.arcs()];
        let mut slot_for = vec![NONE; n]; // valid if at or past the current node's first slot
        let mut out_arc = 0;
        for v in 0..n {
            let base = slots;
            let mut slot = |w: usize| {
                if slot_for[w] == NONE || (slot_for[w] as usize) < base {
                    slot_for[w] = slots as u32;
                    slots += 1;
                }
                slot_for[w]
            };
            for (w, weight) in g.neighbors(v) {
                ends[out_arc].0 = slot(w);
                ends[out_arc].2 = weight;
                out_arc += 1;
            }
            for &(u, arc) in &into[start[v]..start[v + 1]] {
                ends[arc].1 = slot(u as usize);
            }
            slots = slots.max(base + 1);
            if slots >= NONE as usize {
                return None;
            }
            first.push(slots as u32);
        }

        let mut arcs = vec![[(NONE, 0.0); 2]; slots];
        for cycle in first.windows(2) {
            if cycle[1] - cycle[0] > 1 {
                for x in cycle[0]..cycle[1] {
                    let next = if x + 1 == cycle[1] { cycle[0] } else { x + 1 };
                    arcs[x as usize][0] = (next, 0.0);
                }
            }
        }
        for (tail, head, w) in ends {
            arcs[tail as usize][1] = (head, w);
        }
        Some(Slots { first, arcs })
    }

    fn out(&self, x: u32) -> impl Iterator<Item = (u32, f64)> {
        self.arcs[x as usize].into_iter().filter(|a| a.0 != NONE)
    }
}

// ---------------------------------------------------------------------------
// Parameters (section 3)
// ---------------------------------------------------------------------------

/// floor(x^{1/3}) for x >= 0, exact at perfect cubes.
fn icbrt(x: f64) -> u32 {
    let mut r = x.cbrt().round();
    while r * r * r > x {
        r -= 1.0;
    }
    while (r + 1.0) * (r + 1.0) * (r + 1.0) <= x {
        r += 1.0;
    }
    r as u32
}

/// (k, t, l) for `n` nodes; `forced` replaces (k, t).
pub fn params(n: usize, forced: Option<(u32, u32)>) -> (u32, u32, u32) {
    let lg = (n.max(1) as f64).log2();
    let (k, t) = forced.unwrap_or((icbrt(lg), icbrt(lg * lg)));
    let (k, t) = (k.max(1), t.max(1));
    (k, t, ((lg / f64::from(t)).ceil() as u32).max(1))
}

// ---------------------------------------------------------------------------
// Keys and D
// ---------------------------------------------------------------------------

/// Path length, then hops, then node: distinct for distinct nodes (Assumption 2.1).
#[derive(Debug, Clone, Copy, PartialEq)]
struct Key {
    d: f64,
    hops: u32,
    node: u32,
}

/// B at the top level: above every node's key.
const TOP: Key = Key {
    d: f64::INFINITY,
    hops: u32::MAX,
    node: NONE,
};

impl Eq for Key {}

impl Ord for Key {
    fn cmp(&self, o: &Self) -> Ordering {
        let d = self.d.partial_cmp(&o.d).unwrap_or(Ordering::Equal);
        d.then(self.hops.cmp(&o.hops)).then(self.node.cmp(&o.node))
    }
}

impl PartialOrd for Key {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}

/// A set of nodes that is emptied in O(1).
struct Marks {
    at: Vec<u32>,
    round: u32,
}

impl Marks {
    fn new(n: usize) -> Self {
        Marks {
            at: vec![0; n],
            round: 1,
        }
    }

    fn clear(&mut self) {
        if self.round == u32::MAX {
            self.at.fill(0);
            self.round = 0;
        }
        self.round += 1;
    }

    fn has(&self, v: u32) -> bool {
        self.at[v as usize] == self.round
    }

    /// False if `v` was there already.
    fn add(&mut self, v: u32) -> bool {
        let new = !self.has(v);
        self.at[v as usize] = self.round;
        new
    }

    fn remove(&mut self, v: u32) {
        self.at[v as usize] = 0;
    }
}

/// D of Lemma 3.3 by its interface: Insert, BatchPrepend (as inserts), Delete and Pull. A
/// node's value is its key when inserted; deleted and replaced entries stay in the heap
/// until they reach its top.
struct PullHeap {
    held: Marks,
    value: Vec<Key>,
    len: usize,
    heap: BinaryHeap<Reverse<Key>>,
}

impl PullHeap {
    fn new(n: usize) -> Self {
        PullHeap {
            held: Marks::new(n),
            value: vec![TOP; n],
            len: 0,
            heap: BinaryHeap::new(),
        }
    }

    fn clear(&mut self) {
        self.held.clear();
        self.len = 0;
        self.heap.clear();
    }

    /// Keep the smaller value per node.
    fn insert(&mut self, key: Key) {
        if self.held.add(key.node) {
            self.len += 1;
        } else if key >= self.value[key.node as usize] {
            return;
        }
        self.value[key.node as usize] = key;
        self.heap.push(Reverse(key));
    }

    fn delete(&mut self, v: u32) {
        if self.held.has(v) {
            self.held.remove(v);
            self.len -= 1;
        }
    }

    fn min(&mut self) -> Option<Key> {
        while let Some(&Reverse(key)) = self.heap.peek() {
            if self.held.has(key.node) && self.value[key.node as usize] == key {
                return Some(key);
            }
            self.heap.pop();
        }
        None
    }

    /// Move the nodes with the `m` smallest values to `out`; the separator: the smallest
    /// value left, or `b` if none is.
    fn pull(&mut self, m: u64, b: Key, out: &mut Vec<u32>) -> Key {
        out.clear();
        while (out.len() as u64) < m {
            let Some(key) = self.min() else { break };
            self.heap.pop();
            self.delete(key.node);
            out.push(key.node);
        }
        self.min().unwrap_or(b)
    }
}

// ---------------------------------------------------------------------------
// Algorithms 1-3
// ---------------------------------------------------------------------------

/// Counts of one run. All but `relax` and `pseudocode_diverged` are 0 when the run keeps
/// the paper's invariants.
#[derive(Debug, Default, Clone, Copy, PartialEq)]
pub struct Stats {
    /// Nodes of the constant-degree graph.
    pub nodes: u64,
    pub k: u32,
    pub t: u32,
    pub l: u32,
    /// Edge relaxation tests.
    pub relax: u64,
    /// A pulled node was already complete.
    pub repull: u64,
    /// U_i met U: Remark 3.8's disjointness broken.
    pub overlap: u64,
    /// |P| > |W| / k, against Lemma 3.2.
    pub pivots_over: u64,
    /// |U| > 4k 2^{lt}, against Lemma 3.9.
    pub lemma39: u64,
    /// A BatchPrepend value not below min(D), Lemma 3.3's precondition.
    pub prepend_violation: u64,
    /// D emptied with B'_i < B, where line 22's min() would differ (not an invariant).
    pub pseudocode_diverged: u64,
}

/// State one recursion level keeps between its calls (a level never runs inside itself).
struct Level {
    d: PullHeap,
    done: Marks,
}

struct Run<'a, F> {
    g: &'a Slots,
    k: usize,
    t: u32,
    d: Vec<f64>,
    hops: Vec<u32>,
    pred: Vec<u32>,
    /// Of levels 1, 2, ...; None while the level runs.
    levels: Vec<Option<Level>>,
    // FindPivots
    in_w: Marks,
    in_round: Marks,
    has_parent: Marks,
    /// The forest F as linked lists, set for the nodes of W.
    child: Vec<u32>,
    sibling: Vec<u32>,
    stats: Stats,
    tick: F,
    next_tick: u64,
}

impl<E, F: FnMut() -> Result<(), E>> Run<'_, F> {
    fn key(&self, v: u32) -> Key {
        Key {
            d: self.d[v as usize],
            hops: self.hops[v as usize],
            node: v,
        }
    }

    /// The key `v` would get through the arc `u -> v` of weight `w`, if d[u] + w <= d[v] in
    /// Assumption 2.1's order (Remark 3.4: also if `u` is already `v`'s predecessor).
    fn better(&mut self, u: u32, v: u32, w: f64) -> Option<Key> {
        self.stats.relax += 1;
        let (d, hops) = (self.d[u as usize] + w, self.hops[u as usize] + 1);
        let old = (self.d[v as usize], self.hops[v as usize]);
        let pred = self.pred[v as usize];
        let valid = if d != old.0 {
            d < old.0
        } else if hops != old.1 {
            hops < old.1
        } else {
            pred == NONE || u <= pred
        };
        valid.then_some(Key { d, hops, node: v })
    }

    fn relax(&mut self, u: u32, key: Key) {
        let v = key.node as usize;
        self.d[v] = key.d;
        self.hops[v] = key.hops;
        self.pred[v] = u;
    }

    /// Algorithm 1: k relaxation rounds from S. Returns (P, W); the pivots P are the nodes
    /// of S that are roots of trees with at least k nodes.
    fn find_pivots(&mut self, b: Key, s: &[u32]) -> (Vec<u32>, Vec<u32>) {
        let g = self.g;
        self.in_w.clear();
        let mut w_set = s.to_vec();
        for &u in s {
            self.in_w.add(u);
        }
        let mut frontier = s.to_vec();
        for _ in 0..self.k {
            self.in_round.clear();
            let mut reached = Vec::new();
            for &u in &frontier {
                for (v, w) in g.out(u) {
                    if let Some(key) = self.better(u, v, w) {
                        self.relax(u, key);
                        if key < b && self.in_round.add(v) {
                            reached.push(v);
                        }
                    }
                }
            }
            for &v in &reached {
                if self.in_w.add(v) {
                    w_set.push(v);
                }
            }
            if w_set.len() > self.k * s.len() {
                return (s.to_vec(), w_set);
            }
            frontier = reached;
        }

        // the forest F: tight arcs from predecessors, inside W
        self.has_parent.clear();
        for &v in &w_set {
            self.child[v as usize] = NONE;
        }
        for &v in &w_set {
            let p = self.pred[v as usize];
            if p == NONE || p == v || !self.in_w.has(p) {
                continue;
            }
            let Some((_, w)) = g.out(p).find(|a| a.0 == v) else {
                continue;
            };
            let (from, to) = (self.key(p), self.key(v));
            if to.d == from.d + w && to.hops == from.hops + 1 {
                self.sibling[v as usize] = self.child[p as usize];
                self.child[p as usize] = v;
                self.has_parent.add(v);
            }
        }
        let mut pivots = Vec::new();
        let mut stack = Vec::new();
        for &u in s {
            if self.has_parent.has(u) {
                continue;
            }
            let mut size = 0;
            stack.clear();
            stack.push(u);
            while size < self.k {
                let Some(x) = stack.pop() else { break };
                size += 1;
                let mut c = self.child[x as usize];
                while c != NONE {
                    stack.push(c);
                    c = self.sibling[c as usize];
                }
            }
            if size >= self.k {
                pivots.push(u);
            }
        }
        self.stats.pivots_over += u64::from(pivots.len() * self.k > w_set.len());
        (pivots, w_set)
    }

    /// Algorithm 2: Dijkstra from the single node `x` until k + 1 nodes are complete.
    fn base_case(&mut self, b: Key, x: u32) -> (Key, Vec<u32>) {
        let g = self.g;
        let mut done: Vec<u32> = Vec::with_capacity(self.k + 1);
        let mut heap = BinaryHeap::from([Reverse(self.key(x))]);
        while done.len() < self.k + 1 {
            let Some(Reverse(key)) = heap.pop() else {
                break;
            };
            let u = key.node;
            if done.contains(&u) || key != self.key(u) {
                continue;
            }
            done.push(u);
            for (v, w) in g.out(u) {
                if let Some(key) = self.better(u, v, w).filter(|&key| key < b) {
                    self.relax(u, key);
                    heap.push(Reverse(key));
                }
            }
        }
        if done.len() <= self.k {
            return (b, done);
        }
        let bound = done.iter().map(|&v| self.key(v)).max().unwrap_or(b);
        done.retain(|&v| self.key(v) < bound);
        (bound, done)
    }

    /// Algorithm 3: (B', U).
    fn bmssp(&mut self, level: u32, b: Key, s: &[u32]) -> Result<(Key, Vec<u32>), E> {
        if level == 0 {
            return Ok(self.base_case(b, s[0])); // Pull at level 1 takes M = 1 node
        }
        let at = level as usize - 1;
        let mut state = self.levels[at].take().unwrap_or_else(|| Level {
            d: PullHeap::new(self.d.len()),
            done: Marks::new(self.d.len()),
        });
        let result = self.bmssp_in(&mut state, level, b, s);
        self.levels[at] = Some(state);
        result
    }

    fn bmssp_in(
        &mut self,
        state: &mut Level,
        level: u32,
        b: Key,
        s: &[u32],
    ) -> Result<(Key, Vec<u32>), E> {
        let g = self.g;
        let Level { d, done } = state;
        let power = |e: u32| 1u64.checked_shl(e).unwrap_or(u64::MAX);
        let m = power((level - 1) * self.t);
        let limit = power(level * self.t).saturating_mul(self.k as u64);

        let (pivots, w_set) = self.find_pivots(b, s);
        d.clear();
        done.clear();
        for &x in &pivots {
            d.insert(self.key(x));
        }
        let mut bound_i = d.min().unwrap_or(b);
        let mut u_set: Vec<u32> = Vec::new();
        let (mut pulled, mut prepend) = (Vec::new(), Vec::new());
        while (u_set.len() as u64) < limit && d.len > 0 {
            if self.stats.relax >= self.next_tick {
                self.next_tick = self.stats.relax + (1 << 22);
                (self.tick)()?;
            }
            let b_i = d.pull(m, b, &mut pulled);
            self.stats.repull += u64::from(pulled.iter().any(|&x| done.has(x)));
            let (reached, u_i) = self.bmssp(level - 1, b_i, &pulled)?;
            bound_i = reached;
            let before = u_set.len();
            for &u in &u_i {
                if done.add(u) {
                    u_set.push(u);
                }
                d.delete(u); // Castro et al.: completed nodes leave D
            }
            self.stats.overlap += u64::from(u_set.len() - before < u_i.len());
            prepend.clear();
            for &u in &u_i {
                for (v, w) in g.out(u) {
                    if let Some(key) = self.better(u, v, w) {
                        self.relax(u, key);
                        if b_i <= key && key < b {
                            d.insert(key);
                        } else if bound_i <= key && key < b_i {
                            prepend.push(key);
                        }
                    }
                }
            }
            // line 21, with each node's current key
            let current = pulled.iter().map(|&x| self.key(x));
            prepend.extend(current.filter(|&key| bound_i <= key && key < b_i));
            if let (Some(&high), Some(low)) = (prepend.iter().max(), d.min()) {
                self.stats.prepend_violation += u64::from(high >= low);
            }
            for &key in &prepend {
                d.insert(key);
            }
        }
        // Line 22: B' = min(B'_i, B). When D emptied the execution is successful and B' = B
        // (section 3.1 step 5; Lemma 3.9's proof, p. 13), which min() misses when the last
        // sub-call was partial. Sound: with D empty, Lemma 3.7 (a), (b) at i = q + 1 leave
        // no incomplete node of T(P) below B.
        let bound = if d.len == 0 {
            self.stats.pseudocode_diverged += u64::from(bound_i < b);
            b
        } else {
            bound_i.min(b)
        };
        for x in w_set {
            if self.key(x) < bound && done.add(x) {
                u_set.push(x);
            }
        }
        let most = power(level * self.t).saturating_mul(4 * self.k as u64);
        self.stats.lemma39 += u64::from(u_set.len() as u64 > most);
        Ok((bound, u_set))
    }
}

/// Distances from `source` (infinity: not reached) with the counts of the run; weights must
/// not be negative or NaN. `forced` sets (k, t). `tick` runs now and then and ends the run
/// with its error. None: the constant-degree graph has too many nodes.
pub fn sssp<E>(
    g: &CsrGraph,
    source: usize,
    forced: Option<(u32, u32)>,
    tick: impl FnMut() -> Result<(), E>,
) -> Result<Option<(Vec<f64>, Stats)>, E> {
    let Some(slots) = Slots::new(g) else {
        return Ok(None);
    };
    let n = slots.arcs.len();
    let (k, t, l) = params(n, forced);
    let mut run = Run {
        g: &slots,
        k: k as usize,
        t,
        d: vec![f64::INFINITY; n],
        hops: vec![0; n],
        pred: vec![NONE; n],
        levels: (0..l).map(|_| None).collect(),
        in_w: Marks::new(n),
        in_round: Marks::new(n),
        has_parent: Marks::new(n),
        child: vec![NONE; n],
        sibling: vec![NONE; n],
        stats: Stats {
            nodes: n as u64,
            k,
            t,
            l,
            ..Stats::default()
        },
        tick,
        next_tick: 1 << 22,
    };
    let s = slots.first[source];
    run.d[s as usize] = 0.0;
    run.bmssp(l, TOP, &[s])?;
    let nearest = |v: &[u32]| {
        let slots = &run.d[v[0] as usize..v[1] as usize];
        slots.iter().copied().fold(f64::INFINITY, f64::min)
    };
    let dist = slots.first.windows(2).map(nearest).collect();
    Ok(Some((dist, run.stats)))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn random(n: usize, m: usize, seed: u64, weight: impl Fn(u64) -> f64) -> CsrGraph {
        let mut x = seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1;
        let mut next = || {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            x >> 8
        };
        let mut arcs = std::collections::BTreeMap::new();
        for _ in 0..m {
            let (u, v) = (next() % n as u64, next() % n as u64);
            arcs.insert((u as u32, v as u32), weight(next()));
        }
        let arcs: Vec<_> = arcs.into_iter().map(|((u, v), w)| (u, v, w)).collect();
        CsrGraph::from_arcs(n, &arcs)
    }

    #[test]
    fn slots_keep_degrees_at_two() {
        let g = random(60, 400, 3, |x| (x % 5) as f64);
        let s = Slots::new(&g).unwrap();
        let mut into = vec![0; s.arcs.len()];
        let mut weights = 0.0;
        for x in 0..s.arcs.len() as u32 {
            for (y, w) in s.out(x) {
                into[y as usize] += 1;
                weights += w;
            }
        }
        assert!(into.iter().all(|&d| d <= 2));
        let arcs = s.arcs.iter().filter(|a| a[1].0 != NONE).count();
        assert_eq!(arcs, g.arcs());
        assert_eq!(weights, g.arc_list().iter().map(|a| a.2).sum::<f64>());
        // a node without neighbours has one slot and no arc
        let lone = Slots::new(&CsrGraph::from_arcs(3, &[(0, 2, 1.0)])).unwrap();
        assert_eq!(lone.first, [0, 1, 2, 3]);
        assert_eq!(lone.arcs[1], [(NONE, 0.0); 2]);
    }

    #[test]
    fn parameters() {
        assert_eq!(params(1, None), (1, 1, 1));
        assert_eq!(params(256, None), (2, 4, 2)); // log2 = 8, a perfect cube
        assert_eq!(params(255, None).0, 1);
        assert_eq!(params(256, Some((4, 3))), (4, 3, 3));
    }

    #[test]
    fn matches_dijkstra_and_keeps_the_invariants() {
        let weights: [fn(u64) -> f64; 3] =
            [|x| (x % 1000) as f64 / 7.0, |x| (x % 3) as f64, |_| 0.0];
        let forced = [None, Some((1, 1)), Some((2, 1)), Some((2, 2)), Some((4, 3))];
        for seed in 1..40u64 {
            let n = 2 + (seed as usize * 13) % 150;
            let g = random(n, n * 3, seed, weights[seed as usize % 3]);
            let best = crate::sssp::dijkstra(&g, &[0], None, None);
            for kt in forced {
                let (dist, st) = sssp(&g, 0, kt, || Ok::<(), ()>(())).unwrap().unwrap();
                for (v, &d) in dist.iter().enumerate() {
                    assert_eq!(d, best.dist[v], "seed {seed} {kt:?} node {v}");
                }
                let broken = [
                    st.repull,
                    st.overlap,
                    st.pivots_over,
                    st.lemma39,
                    st.prepend_violation,
                ];
                assert_eq!(broken, [0; 5], "seed {seed} {kt:?}");
            }
        }
    }
}
