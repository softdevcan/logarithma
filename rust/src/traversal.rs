//! Traversals behind `lg.bfs*`, `lg.dfs*`, `lg.detect_cycle`, `lg.tarjan_scc` and
//! `lg.topological_sort`. Plain Rust, no PyO3.
//!
//! Nothing is converted up front: a node's neighbours are read through `Rows` when the
//! walk first needs them, once, so a search that ends early reads only what it visits.
//! No function recurses.

use crate::sssp::NONE;

/// Where a walk reads the graph. Ids are given out from 0 as nodes are met.
pub trait Rows {
    type Error;
    /// Append the neighbours of `u` to `out` in adjacency order.
    fn row(&mut self, u: u32, out: &mut Vec<u32>) -> Result<(), Self::Error>;
    /// The graph's nodes one after the other, in node order; None after the last.
    fn next_root(&mut self) -> Result<Option<u32>, Self::Error>;
}

/// A value per node id, `default` where none was set. Ids appear during the walk.
struct PerNode<T> {
    values: Vec<T>,
    default: T,
}

impl<T: Copy> PerNode<T> {
    fn new(default: T) -> Self {
        PerNode {
            values: Vec::new(),
            default,
        }
    }

    fn get(&self, v: u32) -> T {
        self.values.get(v as usize).copied().unwrap_or(self.default)
    }

    fn set(&mut self, v: u32, x: T) {
        let i = v as usize;
        if i >= self.values.len() {
            self.values.resize(i + 1, self.default);
        }
        self.values[i] = x;
    }
}

/// The current path of a depth-first walk with the unread rest of every row on it.
#[derive(Default)]
struct Path {
    /// Rows of the nodes on the path, one after the other.
    arcs: Vec<u32>,
    frames: Vec<Frame>,
}

struct Frame {
    node: u32,
    start: usize,
    next: usize,
}

impl Path {
    fn push<R: Rows>(&mut self, rows: &mut R, node: u32) -> Result<(), R::Error> {
        let start = self.arcs.len();
        rows.row(node, &mut self.arcs)?;
        self.frames.push(Frame {
            node,
            start,
            next: start,
        });
        Ok(())
    }

    /// The last node and its next neighbour (None: its row is used up); None: empty path.
    fn step(&mut self) -> Option<(u32, Option<u32>)> {
        let f = self.frames.last_mut()?;
        // only the last row grows or shrinks, so it ends where `arcs` ends
        let v = self.arcs.get(f.next).copied();
        f.next += 1;
        Some((f.node, v))
    }

    fn pop(&mut self) {
        if let Some(f) = self.frames.pop() {
            self.arcs.truncate(f.start);
        }
    }

    fn last(&self) -> Option<u32> {
        self.frames.last().map(|f| f.node)
    }

    /// Nodes of the path, the last one followed by `end`.
    fn nodes_to(&self, end: u32) -> Vec<u32> {
        self.frames.iter().map(|f| f.node).chain([end]).collect()
    }

    /// The closed walk `v, ..., last node, v` for a node `v` on the path.
    fn cycle_at(&self, v: u32) -> Vec<u32> {
        let from = self.frames.iter().rposition(|f| f.node == v).unwrap_or(0);
        self.frames[from..]
            .iter()
            .map(|f| f.node)
            .chain([v])
            .collect()
    }
}

/// What a breadth-first search discovered, in discovery order.
#[derive(Debug, Default, PartialEq)]
pub struct Levels {
    pub order: Vec<u32>,
    /// Edges from the source, by position in `order`.
    pub dist: Vec<u32>,
    /// Position in `order` of the node that discovered it (`NONE`: the source).
    pub parent: Vec<u32>,
    /// Position of `target`, if it was given and discovered.
    pub target: Option<u32>,
}

/// BFS from `s`; with a `target`, it stops when the target's row would be read.
pub fn bfs<R: Rows>(rows: &mut R, s: u32, target: Option<u32>) -> Result<Levels, R::Error> {
    let mut seen = PerNode::new(false);
    seen.set(s, true);
    let mut out = Levels {
        order: vec![s],
        dist: vec![0],
        parent: vec![NONE],
        target: None,
    };
    let mut row = Vec::new();
    let mut at = 0;
    while at < out.order.len() {
        let u = out.order[at];
        if target == Some(u) {
            out.target = Some(at as u32);
            break;
        }
        row.clear();
        rows.row(u, &mut row)?;
        for &v in &row {
            if !seen.get(v) {
                seen.set(v, true);
                out.order.push(v);
                out.dist.push(out.dist[at] + 1);
                out.parent.push(at as u32);
            }
        }
        at += 1;
    }
    Ok(out)
}

/// Depth-first preorder from `s`, as a recursive DFS visits.
pub fn dfs<R: Rows>(rows: &mut R, s: u32) -> Result<Vec<u32>, R::Error> {
    let mut seen = PerNode::new(false);
    seen.set(s, true);
    let mut order = vec![s];
    let mut path = Path::default();
    path.push(rows, s)?;
    while let Some((_, next)) = path.step() {
        match next {
            Some(v) if !seen.get(v) => {
                seen.set(v, true);
                order.push(v);
                path.push(rows, v)?;
            }
            Some(_) => {}
            None => path.pop(),
        }
    }
    Ok(order)
}

/// The path on which a depth-first search from `s` first meets `t`.
pub fn dfs_path<R: Rows>(rows: &mut R, s: u32, t: u32) -> Result<Option<Vec<u32>>, R::Error> {
    if s == t {
        return Ok(Some(vec![s]));
    }
    let mut seen = PerNode::new(false);
    seen.set(s, true);
    let mut path = Path::default();
    path.push(rows, s)?;
    while let Some((_, next)) = path.step() {
        match next {
            Some(v) if v == t => return Ok(Some(path.nodes_to(t))),
            Some(v) if !seen.get(v) => {
                seen.set(v, true);
                path.push(rows, v)?;
            }
            Some(_) => {}
            None => path.pop(),
        }
    }
    Ok(None)
}

const NEW: u8 = 0;
const ON_PATH: u8 = 1;
const DONE: u8 = 2;

/// The first cycle a depth-first search of the whole graph closes, as `v, ..., v`.
///
/// Undirected (`directed` false): a row names a neighbour twice when two or more parallel
/// edges lead to it. One mention of the parent is the edge the walk came by, a second one
/// closes a cycle.
pub fn find_cycle<R: Rows>(rows: &mut R, directed: bool) -> Result<Option<Vec<u32>>, R::Error> {
    let mut state = PerNode::new(NEW);
    // per node on the path: its parent until the row names it once, then NONE
    let mut came_from = PerNode::new(NONE);
    let mut path = Path::default();
    while let Some(root) = rows.next_root()? {
        if state.get(root) != NEW {
            continue;
        }
        state.set(root, ON_PATH);
        path.push(rows, root)?;
        while let Some((u, next)) = path.step() {
            let Some(v) = next else {
                state.set(u, DONE);
                path.pop();
                continue;
            };
            match state.get(v) {
                NEW => {
                    state.set(v, ON_PATH);
                    came_from.set(v, u);
                    path.push(rows, v)?;
                }
                // v == u is a self-loop, also at a node whose parent is still unnamed
                ON_PATH if !directed && came_from.get(u) == v => came_from.set(u, NONE),
                ON_PATH => return Ok(Some(path.cycle_at(v))),
                // undirected: every edge at a finished node has been walked from there
                _ => {}
            }
        }
    }
    Ok(None)
}

/// Strongly connected components (Tarjan), sinks of the condensation first. Component `i`
/// is `nodes[ends[i - 1]..ends[i]]`, in the order Tarjan's stack gives it up.
#[derive(Debug, Default, PartialEq)]
pub struct Components {
    pub nodes: Vec<u32>,
    pub ends: Vec<usize>,
}

pub fn scc<R: Rows>(rows: &mut R) -> Result<Components, R::Error> {
    const CLOSED: u32 = NONE - 1; // in a finished component
    let mut index = PerNode::new(NONE);
    let mut low = PerNode::new(NONE);
    let (mut count, mut stack) = (0u32, Vec::new());
    let mut path = Path::default();
    let mut out = Components::default();
    while let Some(root) = rows.next_root()? {
        if index.get(root) != NONE {
            continue;
        }
        let mut enter = Some(root);
        loop {
            if let Some(v) = enter.take() {
                index.set(v, count);
                low.set(v, count);
                count += 1;
                stack.push(v);
                path.push(rows, v)?;
            }
            let Some((u, next)) = path.step() else { break };
            if let Some(v) = next {
                match index.get(v) {
                    NONE => enter = Some(v),
                    CLOSED => {}
                    i => low.set(u, low.get(u).min(i)),
                }
                continue;
            }
            path.pop();
            if let Some(parent) = path.last() {
                low.set(parent, low.get(parent).min(low.get(u)));
            }
            if low.get(u) == index.get(u) {
                while let Some(w) = stack.pop() {
                    index.set(w, CLOSED);
                    out.nodes.push(w);
                    if w == u {
                        break;
                    }
                }
                out.ends.push(out.nodes.len());
            }
        }
    }
    Ok(out)
}

/// A topological order, or a cycle `v, ..., v` that rules one out.
#[derive(Debug, PartialEq)]
pub enum Order {
    Sorted(Vec<u32>),
    Cycle(Vec<u32>),
}

/// Reversed depth-first postorder.
pub fn topological_dfs<R: Rows>(rows: &mut R) -> Result<Order, R::Error> {
    let mut state = PerNode::new(NEW);
    let mut path = Path::default();
    let mut done = Vec::new();
    while let Some(root) = rows.next_root()? {
        if state.get(root) != NEW {
            continue;
        }
        state.set(root, ON_PATH);
        path.push(rows, root)?;
        while let Some((u, next)) = path.step() {
            let Some(v) = next else {
                state.set(u, DONE);
                done.push(u);
                path.pop();
                continue;
            };
            match state.get(v) {
                NEW => {
                    state.set(v, ON_PATH);
                    path.push(rows, v)?;
                }
                ON_PATH => return Ok(Order::Cycle(path.cycle_at(v))),
                _ => {}
            }
        }
    }
    done.reverse();
    Ok(Order::Sorted(done))
}

/// Kahn's algorithm: first in, first out, sources in node order. None: there is a cycle.
pub fn topological_kahn<R: Rows>(rows: &mut R) -> Result<Option<Vec<u32>>, R::Error> {
    let mut roots = Vec::new();
    while let Some(v) = rows.next_root()? {
        roots.push(v);
    }
    let mut arcs = Vec::new();
    let mut span = PerNode::new((0usize, 0usize));
    let mut missing = PerNode::new(0u32); // predecessors not yet in the order
    for &u in &roots {
        let start = arcs.len();
        rows.row(u, &mut arcs)?;
        span.set(u, (start, arcs.len()));
        for &v in &arcs[start..] {
            missing.set(v, missing.get(v) + 1);
        }
    }
    let n = roots.len();
    let mut order: Vec<u32> = roots.into_iter().filter(|&v| missing.get(v) == 0).collect();
    let mut at = 0;
    while at < order.len() {
        let (start, end) = span.get(order[at]);
        for &v in &arcs[start..end] {
            let left = missing.get(v) - 1;
            missing.set(v, left);
            if left == 0 {
                order.push(v);
            }
        }
        at += 1;
    }
    Ok((order.len() == n).then_some(order))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::convert::Infallible;

    struct Adj {
        rows: Vec<Vec<u32>>,
        next: u32,
        read: Vec<u32>,
    }

    fn adj(rows: &[&[u32]]) -> Adj {
        Adj {
            rows: rows.iter().map(|r| r.to_vec()).collect(),
            next: 0,
            read: Vec::new(),
        }
    }

    impl Rows for Adj {
        type Error = Infallible;
        fn row(&mut self, u: u32, out: &mut Vec<u32>) -> Result<(), Infallible> {
            assert!(!self.read.contains(&u), "row {u} read twice");
            self.read.push(u);
            out.extend(&self.rows[u as usize]);
            Ok(())
        }
        fn next_root(&mut self) -> Result<Option<u32>, Infallible> {
            let v = self.next;
            self.next += 1;
            Ok(((v as usize) < self.rows.len()).then_some(v))
        }
    }

    fn ok<T>(r: Result<T, Infallible>) -> T {
        match r {
            Ok(x) => x,
            Err(e) => match e {},
        }
    }

    #[test]
    fn bfs_levels_and_early_stop() {
        let mut g = adj(&[&[1, 2], &[3], &[3], &[4], &[]]);
        let all = ok(bfs(&mut g, 0, None));
        assert_eq!(all.order, [0, 1, 2, 3, 4]);
        assert_eq!(all.dist, [0, 1, 1, 2, 3]);
        assert_eq!(all.parent, [NONE, 0, 0, 1, 3]);
        let mut g = adj(&[&[1, 2], &[3], &[3], &[4], &[]]);
        let some = ok(bfs(&mut g, 0, Some(2)));
        assert_eq!(some.target, Some(2));
        assert_eq!(g.read, [0, 1]);
    }

    #[test]
    fn dfs_visits_like_recursion() {
        let g = || adj(&[&[1, 3], &[2], &[0, 3], &[], &[0]]);
        assert_eq!(ok(dfs(&mut g(), 0)), [0, 1, 2, 3]);
        assert_eq!(ok(dfs_path(&mut g(), 0, 3)), Some(vec![0, 1, 2, 3]));
        assert_eq!(ok(dfs_path(&mut g(), 0, 4)), None);
        assert_eq!(ok(dfs_path(&mut g(), 2, 2)), Some(vec![2]));
    }

    #[test]
    fn cycles() {
        let found = |rows: &[&[u32]], directed| ok(find_cycle(&mut adj(rows), directed));
        // directed: a diamond has none, a two-way edge is one
        assert_eq!(found(&[&[1, 2], &[3], &[3], &[]], true), None);
        assert_eq!(found(&[&[1], &[0]], true), Some(vec![0, 1, 0]));
        // undirected: one edge, two parallel edges, a triangle, self-loops
        assert_eq!(found(&[&[1], &[0]], false), None);
        assert_eq!(found(&[&[1, 1], &[0, 0]], false), Some(vec![0, 1, 0]));
        let triangle: &[&[u32]] = &[&[1, 2], &[0, 2], &[0, 1]];
        assert_eq!(found(triangle, false), Some(vec![0, 1, 2, 0]));
        assert_eq!(found(&[&[0]], false), Some(vec![0, 0]));
        assert_eq!(found(&[&[1], &[1, 0]], false), Some(vec![1, 1]));
        // the cycle does not start at the root
        let tail: &[&[u32]] = &[&[1], &[0, 2, 3], &[1, 3], &[1, 2]];
        assert_eq!(found(tail, false), Some(vec![1, 2, 3, 1]));
    }

    #[test]
    fn components() {
        let c = ok(scc(&mut adj(&[&[1], &[2], &[0, 3], &[4], &[3], &[]])));
        assert_eq!(c.nodes, [4, 3, 2, 1, 0, 5]);
        assert_eq!(c.ends, [2, 5, 6]);
    }

    #[test]
    fn topological_orders() {
        let dag: &[&[u32]] = &[&[3], &[0, 3], &[3], &[]];
        assert_eq!(
            ok(topological_dfs(&mut adj(dag))),
            Order::Sorted(vec![2, 1, 0, 3])
        );
        assert_eq!(ok(topological_kahn(&mut adj(dag))), Some(vec![1, 2, 0, 3]));
        let cyclic: &[&[u32]] = &[&[1], &[2], &[1]];
        assert_eq!(
            ok(topological_dfs(&mut adj(cyclic))),
            Order::Cycle(vec![1, 2, 1])
        );
        assert_eq!(ok(topological_kahn(&mut adj(cyclic))), None);
    }
}
