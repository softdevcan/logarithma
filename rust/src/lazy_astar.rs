//! A* behind `lg.astar`: reads a node's row only when the search expands it, so a query costs
//! what it explores and never a conversion of the whole graph (`astar.rs` needs a `CsrGraph`).
//!
//! Plain Rust, no PyO3: the graph, its weights and the heuristic sit behind `Space`. Every
//! expanded node is closed for good, also when the heuristic is inconsistent.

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

/// `(priority, push counter, node)`
type Entry = (f64, u64, u32);

/// Python's tuple comparison; the counter is unique, so nodes are never compared.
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

#[derive(Clone, Copy)]
struct Node {
    g: f64,
    parent: u32,
    closed: bool,
}

const NEW: Node = Node {
    g: f64::INFINITY,
    parent: u32::MAX,
    closed: false,
};

/// Cheapest path from `s` to `t` (optimal if the heuristic is consistent).
pub fn search<S: Space>(space: &mut S, s: u32, t: u32) -> Result<Found, S::Error> {
    let mut nodes = vec![NEW; s.max(t) as usize + 1];
    nodes[s as usize].g = 0.0;
    let mut heap = Heap::default();
    heap.push((0.0, 0, s)); // alone in the queue: its priority does not matter
    let (mut expanded, mut generated) = (0, 1);
    let mut row = Vec::new();
    while let Some((_, _, u)) = heap.pop() {
        let Node { g, closed, .. } = nodes[u as usize];
        if u == t {
            let mut path = vec![t];
            let mut node = t;
            while node != s {
                // parents are closed before their children, so this ends at `s`
                node = nodes[node as usize].parent;
                path.push(node);
            }
            path.reverse();
            return Ok(Found {
                path: Some((g, path)),
                expanded,
                generated,
            });
        }
        if closed {
            continue;
        }
        nodes[u as usize].closed = true;
        expanded += 1;
        space.row(u, &mut row)?;
        for (i, &v) in row.iter().enumerate() {
            let v = v as usize;
            if v >= nodes.len() {
                nodes.resize(v + 1, NEW);
            }
            if nodes[v].closed {
                continue;
            }
            let new_g = space.extend(i, g)?;
            if new_g < nodes[v].g {
                nodes[v].g = new_g;
                nodes[v].parent = u;
                let priority = space.priority(i, new_g)?;
                heap.push((priority, generated as u64, v as u32));
                generated += 1;
            }
        }
    }
    Ok(Found {
        path: None,
        expanded,
        generated,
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
    fn closed_nodes_stay_closed() {
        // inconsistent: 2 is expanded at cost 4 before 1 offers it at cost 2
        let arcs = [(0, 1, 1.0), (0, 2, 4.0), (1, 2, 1.0), (2, 3, 9.0)];
        let mut g = lists(4, &arcs);
        g.h[1] = 5.0;
        assert_eq!(
            search(&mut g, 0, 3).unwrap().path,
            Some((13.0, vec![0, 2, 3]))
        );
    }

    #[test]
    fn heap_pops_in_order_and_ties_by_counter() {
        let mut heap = Heap::default();
        for (i, p) in [3.0, 1.0, 2.0, 1.0, 0.0, 3.0].into_iter().enumerate() {
            heap.push((p, i as u64, 0));
        }
        let order: Vec<u64> = std::iter::from_fn(|| heap.pop()).map(|e| e.1).collect();
        assert_eq!(order, [4, 1, 3, 2, 0, 5]);
    }
}
