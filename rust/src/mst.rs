//! Minimum spanning forests behind `lg.kruskal_mst` and `lg.prim_mst`. Plain Rust, no PyO3.
//!
//! Both return positions in the edge or arc list they were given, so the caller can hand
//! back its own weight objects. Keys order the edges and are never NaN: the weights
//! themselves, or their ranks where f64 cannot tell two weights apart.

use std::cmp::{Ordering, Reverse};
use std::collections::BinaryHeap;

/// Edges of a minimum spanning forest in the order Kruskal's algorithm takes them: by key,
/// equal keys in list order.
pub fn kruskal(n: usize, edges: &[(u32, u32)], keys: &[f64]) -> Vec<u32> {
    let mut by_key: Vec<u32> = (0..edges.len() as u32).collect();
    by_key.sort_by(|&a, &b| order(keys[a as usize], keys[b as usize]));
    let mut sets = Sets::new(n);
    let mut taken = Vec::new();
    for e in by_key {
        if taken.len() + 1 >= n {
            break;
        }
        let (u, v) = edges[e as usize];
        if sets.union(u, v) {
            taken.push(e);
        }
    }
    taken
}

fn order(a: f64, b: f64) -> Ordering {
    a.partial_cmp(&b).unwrap_or(Ordering::Equal)
}

/// Union-find with path halving and union by size.
struct Sets {
    parent: Vec<u32>,
    size: Vec<u32>,
}

impl Sets {
    fn new(n: usize) -> Self {
        Sets {
            parent: (0..n as u32).collect(),
            size: vec![1; n],
        }
    }

    fn find(&mut self, mut x: u32) -> u32 {
        while self.parent[x as usize] != x {
            let up = self.parent[self.parent[x as usize] as usize];
            self.parent[x as usize] = up;
            x = up;
        }
        x
    }

    /// False if both are in one set already.
    fn union(&mut self, a: u32, b: u32) -> bool {
        let (mut a, mut b) = (self.find(a), self.find(b));
        if a == b {
            return false;
        }
        if self.size[a as usize] < self.size[b as usize] {
            std::mem::swap(&mut a, &mut b);
        }
        self.parent[b as usize] = a;
        self.size[a as usize] += self.size[b as usize];
        true
    }
}

/// Smallest key first, then the arc pushed first.
#[derive(PartialEq)]
struct Entry {
    key: f64,
    pushed: u64,
    arc: u32,
}

impl Eq for Entry {}

impl Ord for Entry {
    fn cmp(&self, other: &Self) -> Ordering {
        order(self.key, other.key).then(self.pushed.cmp(&other.pushed))
    }
}

impl PartialOrd for Entry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// Arcs of a minimum spanning forest in the order Prim's algorithm takes them, from `start`
/// and then from every node not yet in a tree, in node order. The arcs of node `u` are
/// `heads[ends[u - 1]..ends[u]]` (an undirected edge is there in both directions).
pub fn prim(ends: &[usize], heads: &[u32], keys: &[f64], start: u32) -> Vec<u32> {
    let n = ends.len();
    let mut in_tree = vec![false; n];
    let mut taken = Vec::new();
    let mut heap = BinaryHeap::new();
    let mut pushed = 0u64;
    for root in std::iter::once(start).chain(0..n as u32) {
        if in_tree[root as usize] {
            continue;
        }
        let mut next = Some(root);
        while let Some(u) = next {
            let u = u as usize;
            in_tree[u] = true;
            let from = if u == 0 { 0 } else { ends[u - 1] };
            for arc in from..ends[u] {
                if !in_tree[heads[arc] as usize] {
                    heap.push(Reverse(Entry {
                        key: keys[arc],
                        pushed,
                        arc: arc as u32,
                    }));
                    pushed += 1;
                }
            }
            next = None;
            while let Some(Reverse(e)) = heap.pop() {
                let v = heads[e.arc as usize];
                if !in_tree[v as usize] {
                    taken.push(e.arc);
                    next = Some(v);
                    break;
                }
            }
        }
    }
    taken
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn kruskal_takes_ties_in_list_order() {
        let edges = [(0, 1), (1, 2), (0, 2), (3, 3), (3, 4)];
        assert_eq!(kruskal(5, &edges, &[2.0, 1.0, 2.0, 0.0, 9.0]), [1, 0, 4]);
        assert_eq!(kruskal(1, &[(0, 0)], &[1.0]), [0u32; 0]);
        assert_eq!(kruskal(3, &edges[..3], &[-0.0, 0.0, -0.0]), [0, 1]);
    }

    #[test]
    fn prim_grows_every_component() {
        // 0-1 (4), 0-2 (1), 1-2 (1); 3-4 (7)
        let (ends, heads) = ([2, 4, 6, 7, 8], [1, 2, 0, 2, 0, 1, 4, 3]);
        let keys = [4.0, 1.0, 4.0, 1.0, 1.0, 1.0, 7.0, 7.0];
        assert_eq!(prim(&ends, &heads, &keys, 0), [1, 5, 6]);
        assert_eq!(prim(&ends, &heads, &keys, 4), [7, 1, 5]);
    }
}
