//! Edmonds-Karp maximum flow behind `lg.max_flow`. Plain Rust, no PyO3.
//!
//! Capacities are `i128` when every one is an integer below 2**96 or unlimited, so large ones
//! stay exact, else `f64`.

use std::collections::HashMap;

use crate::sssp::NONE;

pub trait Amount: Copy + PartialOrd {
    const ZERO: Self;
    /// Stays what it is when a finite amount is added or taken away.
    const UNLIMITED: Self;
    fn add(self, other: Self) -> Self;
    fn sub(self, other: Self) -> Self;
    fn unlimited(self) -> bool {
        self == Self::UNLIMITED
    }
    fn as_f64(self) -> f64;
}

impl Amount for f64 {
    const ZERO: f64 = 0.0;
    const UNLIMITED: f64 = f64::INFINITY;
    fn add(self, other: f64) -> f64 {
        self + other
    }
    fn sub(self, other: f64) -> f64 {
        self - other
    }
    fn as_f64(self) -> f64 {
        self
    }
}

/// Callers keep capacities below 2**96, so sums over all arcs fit.
impl Amount for i128 {
    const ZERO: i128 = 0;
    const UNLIMITED: i128 = i128::MAX;
    fn add(self, other: i128) -> i128 {
        if self.unlimited() || other.unlimited() {
            return Self::UNLIMITED;
        }
        self + other
    }
    fn sub(self, other: i128) -> i128 {
        if self.unlimited() {
            return self;
        }
        self - other
    }
    fn as_f64(self) -> f64 {
        if self.unlimited() {
            return f64::INFINITY;
        }
        self as f64
    }
}

/// An arc of the residual network.
#[derive(Debug, Clone, Copy)]
pub struct Arc<A> {
    pub from: u32,
    pub to: u32,
    /// Residual capacity.
    pub left: A,
    /// Total pushed along this arc (never decreased by pushes back).
    pub pushed: A,
    /// Python would hold `left` as an int.
    pub int: bool,
    /// The input edge whose capacity `left` still is, unchanged; `NONE` once computed.
    pub edge: u32,
    /// The arc the other way.
    back: u32,
}

pub struct Network<A> {
    /// In the order they were added.
    pub arcs: Vec<Arc<A>>,
    ids: HashMap<(u32, u32), u32>,
    n: usize,
}

impl<A: Amount> Network<A> {
    pub fn new(n: usize) -> Self {
        Network {
            arcs: Vec::new(),
            ids: HashMap::new(),
            n,
        }
    }

    /// Add an input edge; `both_ways` if it is undirected.
    pub fn add_edge(&mut self, edge: u32, (u, v): (u32, u32), cap: A, int: bool, both_ways: bool) {
        self.raise(u, v, cap, int, edge);
        if both_ways {
            self.raise(v, u, cap, int, edge);
        } else if !self.ids.contains_key(&(v, u)) {
            self.raise(v, u, A::ZERO, false, NONE);
        }
    }

    fn raise(&mut self, u: u32, v: u32, cap: A, int: bool, edge: u32) {
        if let Some(&id) = self.ids.get(&(u, v)) {
            let arc = &mut self.arcs[id as usize];
            arc.left = arc.left.add(cap);
            arc.int &= int;
            arc.edge = NONE;
            return;
        }
        let id = self.arcs.len() as u32;
        let back = self.ids.get(&(v, u)).copied().unwrap_or(NONE);
        if back != NONE {
            self.arcs[back as usize].back = id;
        }
        self.ids.insert((u, v), id);
        self.arcs.push(Arc {
            from: u,
            to: v,
            left: cap,
            pushed: A::ZERO,
            int,
            edge,
            back,
        });
    }

    /// Flow on the input edge `u -> v` of capacity `cap` (zero if the net flow goes the
    /// other way), and whether Python would hold it as an int.
    pub fn flow(&self, u: u32, v: u32, cap: A) -> (A, bool) {
        let Some(&id) = self.ids.get(&(u, v)) else {
            return (A::ZERO, false);
        };
        let arc = &self.arcs[id as usize];
        if arc.back == NONE || arc.pushed == A::ZERO {
            return (A::ZERO, false);
        }
        // From what was pushed, not `cap - left`: a small flow vanishes in a huge or
        // infinite capacity. A full arc carries exactly its capacity.
        let net = if arc.left == A::ZERO {
            cap
        } else {
            arc.pushed.sub(self.arcs[arc.back as usize].pushed)
        };
        if net > A::ZERO {
            (net, arc.int)
        } else {
            (A::ZERO, false)
        }
    }

    /// Augment along shortest paths from `s` to `t` until there is none. Returns the value;
    /// infinity as soon as a path has no finite capacity on it. `tick` runs before every
    /// path and ends the search with its error.
    pub fn run<E>(
        &mut self,
        s: u32,
        t: u32,
        mut tick: impl FnMut() -> Result<(), E>,
    ) -> Result<A, E> {
        // arcs of each node in the order they were added
        let mut start = vec![0usize; self.n + 1];
        for a in &self.arcs {
            start[a.from as usize + 1] += 1;
        }
        for i in 0..self.n {
            start[i + 1] += start[i];
        }
        let mut free = start.clone();
        let mut out = vec![0u32; self.arcs.len()];
        for (id, a) in self.arcs.iter().enumerate() {
            out[free[a.from as usize]] = id as u32;
            free[a.from as usize] += 1;
        }

        let mut value = A::ZERO;
        let (mut seen, mut round) = (vec![0u32; self.n], 0u32);
        let mut via = vec![NONE; self.n];
        let mut queue = Vec::new();
        loop {
            tick()?;
            if round == u32::MAX {
                seen.fill(0);
                round = 0;
            }
            round += 1;
            queue.clear();
            queue.push(s);
            seen[s as usize] = round;
            let mut at = 0;
            'search: while at < queue.len() {
                let u = queue[at] as usize;
                at += 1;
                for &id in &out[start[u]..start[u + 1]] {
                    let a = &self.arcs[id as usize];
                    if seen[a.to as usize] != round && a.left > A::ZERO {
                        seen[a.to as usize] = round;
                        via[a.to as usize] = id;
                        if a.to == t {
                            break 'search;
                        }
                        queue.push(a.to);
                    }
                }
            }
            if s == t || seen[t as usize] != round {
                return Ok(value);
            }
            // the first smallest arc from `s` decides the type, as Python's min() does
            let (mut least, mut int) = (None, false);
            let mut v = t;
            while v != s {
                let a = &self.arcs[via[v as usize] as usize];
                if least.is_none_or(|x| a.left <= x) {
                    (least, int) = (Some(a.left), a.int);
                }
                v = a.from;
            }
            let Some(least) = least else {
                return Ok(value);
            };
            value = value.add(least);
            let mut v = t;
            while v != s {
                let id = via[v as usize] as usize;
                let back = self.arcs[id].back as usize;
                let a = &mut self.arcs[id];
                if !least.unlimited() {
                    a.left = a.left.sub(least);
                }
                a.pushed = a.pushed.add(least);
                a.int &= int;
                a.edge = NONE;
                v = a.from;
                let b = &mut self.arcs[back];
                b.left = b.left.add(least);
                b.int &= int;
                b.edge = NONE;
            }
            if least.unlimited() {
                return Ok(value);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn solve<A: Amount>(edges: &[(u32, u32, A)], both: bool, s: u32, t: u32) -> (A, Network<A>) {
        let n = edges.iter().map(|e| e.0.max(e.1)).max().unwrap_or(0) as usize + 1;
        let mut net = Network::new(n);
        for (i, &(u, v, c)) in edges.iter().enumerate() {
            net.add_edge(i as u32, (u, v), c, true, both);
        }
        let value = net.run(s, t, || Ok::<(), ()>(())).unwrap_or(A::ZERO);
        (value, net)
    }

    #[test]
    fn pushes_back_along_used_arcs() {
        // the shortest first path 0-1-2-3 style trap needs the reverse of 1 -> 2
        let edges = [(0, 1, 1), (0, 2, 1), (1, 2, 1), (1, 3, 1), (2, 3, 1)];
        let (value, net) = solve(&edges, false, 0, 3);
        assert_eq!(value, 2);
        assert_eq!(net.flow(1, 2, 1), (0, false));
    }

    #[test]
    fn undirected_flow_has_one_direction() {
        // the edge is listed (0, 1) but carries flow 1 -> 0
        let (value, net) = solve(&[(0, 1, 5i128), (1, 2, 3)], true, 2, 0);
        assert_eq!(value, 3);
        assert_eq!(net.flow(0, 1, 5), (0, false));
        assert_eq!(net.flow(1, 0, 5), (3, true));
    }

    #[test]
    fn small_flows_survive_huge_and_infinite_capacities() {
        let big = 1i128 << 90;
        let (_, net) = solve(&[(0, 1, big), (1, 2, 3)], false, 0, 2);
        assert_eq!(net.flow(0, 1, big), (3, true));
        let inf = i128::UNLIMITED;
        let odd = (1i128 << 60) + 1; // not a float
        let (value, net) = solve(&[(0, 1, inf), (1, 2, odd)], true, 0, 2);
        assert_eq!((value, net.flow(0, 1, inf).0), (odd, odd));
        let (value, net) = solve(&[(0, 1, inf), (1, 2, inf)], false, 0, 2);
        assert_eq!((value, net.flow(0, 1, inf).0), (inf, inf));
        let inf = f64::INFINITY;
        let (value, net) = solve(&[(0, 1, inf), (1, 2, 3.0)], false, 0, 2);
        assert_eq!((value, net.flow(0, 1, inf).0), (3.0, 3.0));
        let (value, net) = solve(&[(0, 1, inf), (1, 2, inf)], false, 0, 2);
        assert_eq!((value, net.flow(0, 1, inf).0), (inf, inf));
    }
}
