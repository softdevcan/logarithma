//! Bidirectional Dijkstra behind `lg.bidirectional_dijkstra` on a NetworkX graph. Plain
//! Rust, no PyO3.
//!
//! The loop of `sssp::bidirectional_in` (same settle order, same path among equal-length
//! ones), but rows come from `Rows` one at a time and nodes get ids as they are met: a
//! query costs what the two searches read, not the size of the graph.

use crate::sssp::{pop, push, Heap, NONE};

/// An arc as read from the graph.
#[derive(Clone, Copy)]
pub struct Arc {
    pub node: u32,
    /// Not negative, not NaN.
    pub weight: f64,
    /// The weight is a Python int.
    pub int: bool,
}

/// Where the search reads the graph. Ids are given out in order, from 0.
pub trait Rows {
    type Error;
    /// Arcs out of `u` (`dir` 0) or into `u` (`dir` 1), in adjacency order, into the empty `out`.
    fn row(&mut self, dir: usize, u: u32, out: &mut Vec<Arc>) -> Result<(), Self::Error>;
}

#[derive(Debug, PartialEq)]
pub struct Found {
    pub dist: f64,
    /// Every weight on the path is an int.
    pub int: bool,
    pub path: Vec<u32>,
}

#[derive(Clone, Copy)]
struct Node {
    /// NaN: not reached.
    seen: f64,
    parent: u32,
    settled: bool,
    int: bool,
}

const NEW: Node = Node {
    seen: f64::NAN,
    parent: NONE,
    settled: false,
    int: true,
};

struct Meeting {
    dist: f64,
    int: bool,
    node: u32,
    /// Its parents in both searches when the meeting was recorded.
    parents: [u32; 2],
}

/// Shortest path between two different nodes; None if there is none.
pub fn search<R: Rows>(rows: &mut R, s: u32, t: u32) -> Result<Option<Found>, R::Error> {
    let mut nodes: Vec<[Node; 2]> = vec![[NEW; 2]; s.max(t) as usize + 1];
    let mut fringe = [Heap::new(), Heap::new()];
    let mut counter = 0;
    for (dir, start) in [(0, s), (1, t)] {
        nodes[start as usize][dir].seen = 0.0;
        push(&mut fringe[dir], 0.0, &mut counter, start as usize);
    }
    let mut best: Option<Meeting> = None;
    let mut row = Vec::new();
    let mut dir = 1;
    while !fringe[0].is_empty() && !fringe[1].is_empty() {
        dir = 1 - dir;
        let Some((d, v)) = pop(&mut fringe[dir]) else {
            break;
        };
        if nodes[v][dir].settled {
            continue;
        }
        nodes[v][dir].settled = true;
        if nodes[v][1 - dir].settled {
            return Ok(best.map(|m| found(&nodes, &m)));
        }
        row.clear();
        rows.row(dir, v as u32, &mut row)?;
        for arc in &row {
            let w = arc.node as usize;
            if w >= nodes.len() {
                nodes.resize(w + 1, [NEW; 2]);
            }
            let int = nodes[v][dir].int && arc.int;
            let node = &mut nodes[w][dir];
            let dist = d + arc.weight;
            // `seen` NaN: not reached yet, take it even at infinity
            if node.settled || dist >= node.seen {
                continue;
            }
            *node = Node {
                seen: dist,
                parent: v as u32,
                settled: false,
                int,
            };
            push(&mut fringe[dir], dist, &mut counter, w);
            let [a, b] = nodes[w];
            let total = a.seen + b.seen; // NaN until both searches have reached w
            if !total.is_nan() && best.as_ref().is_none_or(|m| m.dist > total) {
                best = Some(Meeting {
                    dist: total,
                    int: a.int && b.int,
                    node: arc.node,
                    parents: [a.parent, b.parent],
                });
            }
        }
    }
    Ok(None)
}

fn found(nodes: &[[Node; 2]], m: &Meeting) -> Found {
    let chain = |dir: usize| {
        let next = move |&v: &u32| Some(nodes[v as usize][dir].parent).filter(|&p| p != NONE);
        std::iter::successors(Some(m.parents[dir]).filter(|&p| p != NONE), next)
    };
    let mut path: Vec<u32> = chain(0).collect();
    path.reverse();
    path.push(m.node);
    path.extend(chain(1));
    Found {
        dist: m.dist,
        int: m.int,
        path,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::graph::CsrGraph;
    use crate::sssp::bidirectional;

    struct Csr {
        g: [CsrGraph; 2],
        rows_read: usize,
    }

    impl Rows for Csr {
        type Error = ();
        fn row(&mut self, dir: usize, u: u32, out: &mut Vec<Arc>) -> Result<(), ()> {
            self.rows_read += 1;
            out.extend(self.g[dir].neighbors(u as usize).map(|(v, weight)| Arc {
                node: v as u32,
                weight,
                int: weight.fract() == 0.0,
            }));
            Ok(())
        }
    }

    #[test]
    fn equals_the_search_on_csr() {
        let mut x = 1u64;
        let mut next = move |m: u64| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            (x >> 11) % m
        };
        for i in 0..400 {
            let n = 2 + next(14);
            let arcs: Vec<_> = (0..n * (1 + next(4)))
                .map(|_| {
                    let w = [0.0, 1.0, 2.0, 0.1, 0.3, f64::INFINITY][next(6) as usize];
                    (next(n) as u32, next(n) as u32, w)
                })
                .collect();
            let fwd = CsrGraph::from_arcs(n as usize, &arcs);
            let bwd = fwd.transpose();
            let (s, t) = (0, 1 + next(n - 1) as u32);
            let want = bidirectional(&fwd, &bwd, s as usize, t as usize);
            let mut csr = Csr {
                g: [fwd, bwd],
                rows_read: 0,
            };
            let got = search(&mut csr, s, t).unwrap();
            assert_eq!(got.map(|f| (f.dist, f.path)), want, "graph {i}");
        }
    }

    #[test]
    fn int_is_about_the_path_and_far_rows_are_not_read() {
        // 0 - 1 - 2 with weights 1 and 1, then a chain of 100 nodes behind node 2; 0 -> 2 direct at 2.5
        let mut arcs = vec![(0, 1, 1.0), (1, 2, 1.0), (0, 2, 2.5)];
        arcs.extend((2..100).map(|v| (v, v + 1, 1.0)));
        let fwd = CsrGraph::from_arcs(101, &arcs);
        let bwd = fwd.transpose();
        let mut csr = Csr {
            g: [fwd, bwd],
            rows_read: 0,
        };
        let f = search(&mut csr, 0, 2).unwrap().unwrap();
        assert_eq!((f.dist, f.int, f.path), (2.0, true, vec![0, 1, 2]));
        assert!(csr.rows_read < 6);
    }
}
