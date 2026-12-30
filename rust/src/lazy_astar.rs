//! A* behind `lg.astar`: reads a node's row only when the search expands it, so a query costs
//! what it explores and never a conversion of the whole graph (`astar.rs` needs a `CsrGraph`).
//!
//! Plain Rust, no PyO3: the graph, its weights and the heuristic sit behind `Space`. An
//! expanded node is expanded again when a cheaper way to it turns up, which only an
//! inconsistent heuristic causes.

/// Nodes are ids that the implementation hands out as it meets them.
pub trait Space {
    type Error;
    /// Load the row of `u`: its neighbours' ids into `out`.
    fn row(&mut self, u: u32, out: &mut Vec<u32>) -> Result<(), Self::Error>;
    /// `g` plus the weight of entry `i` of the loaded row; fails on a negative weight.
    fn extend(&mut self, i: usize, g: f64) -> Result<f64, Self::Error>;
    /// Queue priority of entry `i`, reached at cost `g`: `g` plus its heuristic.
    fn priority(&mut self, i: usize, g: f64) -> Result<f64, Self::Error>;
}

#[derive(Debug, PartialEq)]
pub struct Found {
    /// Cost and path to the target, None if it is unreachable.
    pub path: Option<(f64, Vec<u32>)>,
    pub expanded: usize,
    pub generated: usize,
}

/// `(priority, record)`; records are numbered in push order.
type Entry = (f64, usize);

/// Python's tuple comparison: earlier pushes win ties.
fn less(a: &Entry, b: &Entry) -> bool {
    if a.0 == b.0 {
        a.1 < b.1
    } else {
        a.0 < b.0
    }
}

/// CPython's `heapq`, sift for sift: a NaN priority has no place in any order, and this way
/// it still pops exactly where it does in Python.
#[derive(Default)]
struct Heap(Vec<Entry>);

impl Heap {
    fn push(&mut self, e: Entry) {
        self.0.push(e);
        self.sift_down(self.0.len() - 1);
    }

    fn pop(&mut self) -> Option<Entry> {
        let last = self.0.pop()?;
        let Some(top) = self.0.first().copied() else {
            return Some(last);
        };
        let n = self.0.len();
        let mut pos = 0;
        while pos < n / 2 {
            let mut child = 2 * pos + 1;
            if child + 1 < n && !less(&self.0[child], &self.0[child + 1]) {
                child += 1;
            }
            self.0[pos] = self.0[child];
            pos = child;
        }
        self.0[pos] = last;
        self.sift_down(pos);
        Some(top)
    }

    /// Move the entry at `pos` towards the root.
    fn sift_down(&mut self, mut pos: usize) {
        let e = self.0[pos];
        while pos > 0 {
            let parent = (pos - 1) / 2;
            if !less(&e, &self.0[parent]) {
                break;
            }
            self.0[pos] = self.0[parent];
            pos = parent;
        }
        self.0[pos] = e;
    }
}

/// One queue entry: `node` reached at cost `g` from the record `from`. Each keeps its own way
/// back, so the path returned always has the cost returned, even if a node on it was
/// improved later (possible when the heuristic overestimates).
struct Record {
    g: f64,
    from: usize,
    node: u32,
}

#[derive(Clone, Copy)]
struct Node {
    g: f64,
    expanded: bool,
}

const NEW: Node = Node {
    g: f64::INFINITY,
    expanded: false,
};

/// Cheapest path from `s` to `t`; optimal if the heuristic never overestimates.
pub fn search<S: Space>(space: &mut S, s: u32, t: u32) -> Result<Found, S::Error> {
    let mut nodes = vec![NEW; s.max(t) as usize + 1];
    nodes[s as usize].g = 0.0;
    let mut records = vec![Record {
        g: 0.0,
        from: 0,
        node: s,
    }];
    let mut heap = Heap::default();
    heap.push((0.0, 0)); // alone in the queue: its priority does not matter
    let mut expanded = 0;
    let mut row = Vec::new();
    while let Some((_, id)) = heap.pop() {
        let Record { g, node: u, .. } = records[id];
        if g > nodes[u as usize].g {
            continue; // a cheaper way to `u` was queued since
        }
        if u == t {
            let mut path = vec![t];
            let mut at = id;
            while at != 0 {
                at = records[at].from; // always an earlier record
                path.push(records[at].node);
            }
            path.reverse();
            return Ok(Found {
                path: Some((g, path)),
                expanded,
                generated: records.len(),
            });
        }
        nodes[u as usize].expanded = true;
        expanded += 1;
        space.row(u, &mut row)?;
        for (i, &v) in row.iter().enumerate() {
            let seen = v as usize;
            if seen >= nodes.len() {
                nodes.resize(seen + 1, NEW);
            }
            if nodes[seen].expanded && nodes[seen].g <= g {
                continue; // no weight can improve it: do not read one
            }
            let mut new_g = space.extend(i, g)?;
            if new_g < g {
                new_g = g; // float32 weights round the sum, but no arc may shorten a path
            }
            if new_g < nodes[seen].g {
                nodes[seen].g = new_g;
                heap.push((space.priority(i, new_g)?, records.len()));
                records.push(Record {
                    g: new_g,
                    from: id,
                    node: v,
                });
            }
        }
    }
    Ok(Found {
        path: None,
        expanded,
        generated: records.len(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Lists {
        adj: Vec<Vec<(u32, f64)>>,
        h: Vec<f64>,
        row: usize,
        read: Vec<u32>,
    }

    impl Space for Lists {
        type Error = (u32, u32);
        fn row(&mut self, u: u32, out: &mut Vec<u32>) -> Result<(), Self::Error> {
            self.row = u as usize;
            self.read.push(u);
            out.clear();
            out.extend(self.adj[self.row].iter().map(|a| a.0));
            Ok(())
        }
        fn extend(&mut self, i: usize, g: f64) -> Result<f64, Self::Error> {
            let (v, w) = self.adj[self.row][i];
            if w < 0.0 {
                return Err((self.row as u32, v));
            }
            Ok(g + w)
        }
        fn priority(&mut self, i: usize, g: f64) -> Result<f64, Self::Error> {
            Ok(g + self.h[self.adj[self.row][i].0 as usize])
        }
    }

    fn lists(n: usize, arcs: &[(u32, u32, f64)]) -> Lists {
        let mut adj = vec![Vec::new(); n];
        for &(u, v, w) in arcs {
            adj[u as usize].push((v, w));
        }
        Lists {
            adj,
            h: vec![0.0; n],
            row: 0,
            read: Vec::new(),
        }
    }

    #[test]
    fn reads_only_expanded_rows() {
        // the negative arc 3 -> 4 lies behind the target and is never seen
        let arcs = [
            (0, 1, 1.0),
            (0, 2, 4.0),
            (1, 2, 1.0),
            (2, 3, 1.0),
            (3, 4, -1.0),
        ];
        let mut g = lists(5, &arcs);
        let found = search(&mut g, 0, 3).unwrap();
        assert_eq!(found.path, Some((3.0, vec![0, 1, 2, 3])));
        assert_eq!((found.expanded, found.generated), (3, 5));
        assert_eq!(g.read, [0, 1, 2]);
        assert_eq!(search(&mut g, 0, 4), Err((3, 4)));
    }

    #[test]
    fn source_is_target_and_unreachable() {
        let mut g = lists(3, &[(0, 1, 1.0)]);
        assert_eq!(search(&mut g, 0, 0).unwrap().path, Some((0.0, vec![0])));
        let found = search(&mut g, 0, 2).unwrap();
        assert_eq!((found.path, found.expanded, found.generated), (None, 2, 2));
    }

    #[test]
    fn inconsistent_heuristic_reopens_nodes() {
        // h never overestimates, but 2 is expanded at cost 4 before 1 offers it at cost 2
        let arcs = [(0, 1, 1.0), (0, 2, 4.0), (1, 2, 1.0), (2, 3, 9.0)];
        let mut g = lists(4, &arcs);
        g.h[1] = 5.0;
        assert_eq!(
            search(&mut g, 0, 3).unwrap().path,
            Some((11.0, vec![0, 1, 2, 3]))
        );
        assert_eq!(g.read, [0, 2, 1, 2]);
    }

    #[test]
    fn overestimating_heuristic_keeps_path_and_cost_together() {
        // 3 is popped through 2 at cost 4 while the cheaper way to 2 still waits in the queue
        let arcs = [(0, 1, 1.0), (0, 2, 4.0), (1, 2, 1.0), (2, 3, 9.0)];
        let mut g = lists(4, &arcs);
        g.h = vec![0.0, 12.0, 20.0, 0.0];
        let (cost, path) = search(&mut g, 0, 3).unwrap().path.unwrap();
        let arc = |p: &[u32]| arcs.iter().find(|a| (a.0, a.1) == (p[0], p[1])).unwrap().2;
        assert_eq!(path.windows(2).map(arc).sum::<f64>(), cost);
    }

    #[test]
    fn sums_rounded_down_do_not_loop() {
        struct Float32(Lists);
        impl Space for Float32 {
            type Error = (u32, u32);
            fn row(&mut self, u: u32, out: &mut Vec<u32>) -> Result<(), Self::Error> {
                self.0.row(u, out)
            }
            fn extend(&mut self, i: usize, g: f64) -> Result<f64, Self::Error> {
                self.0.extend(i, g).map(|x| f64::from(x as f32))
            }
            fn priority(&mut self, _: usize, g: f64) -> Result<f64, Self::Error> {
                Ok(g)
            }
        }
        let arcs = [(0, 1, 0.1), (1, 2, 0.0), (2, 1, 0.0), (2, 3, 0.0)];
        let found = search(&mut Float32(lists(4, &arcs)), 0, 3).unwrap();
        assert_eq!(found.path.unwrap().1, [0, 1, 2, 3]);
    }

    #[test]
    fn heap_pops_in_order_and_ties_by_counter() {
        let mut heap = Heap::default();
        for (i, p) in [3.0, 1.0, 2.0, 1.0, 0.0, 3.0].into_iter().enumerate() {
            heap.push((p, i));
        }
        let order: Vec<usize> = std::iter::from_fn(|| heap.pop()).map(|e| e.1).collect();
        assert_eq!(order, [4, 1, 3, 2, 0, 5]);
    }
}
