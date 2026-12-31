//! Compressed sparse row (CSR) adjacency for weighted directed graphs.
//!
//! Plain Rust: no PyO3 here (see rust/CLAUDE.md). Undirected graphs are stored
//! with one arc per direction. Arc order inside a row is the insertion order,
//! which the Python side keeps equal to NetworkX's adjacency order so that
//! algorithms can reproduce NetworkX's choices among equal-length paths.

/// Out-arcs of node `u` are `indices[indptr[u]..indptr[u + 1]]` with the
/// matching `weights`. Node ids are `0..n` and fit in `u32`.
#[derive(Debug, Clone, PartialEq)]
pub struct CsrGraph<W = f64> {
    indptr: Vec<usize>,
    indices: Vec<u32>,
    weights: Vec<W>,
}

impl<W: Copy> CsrGraph<W> {
    /// Number of nodes.
    pub fn n(&self) -> usize {
        self.indptr.len() - 1
    }

    /// Number of stored arcs (an undirected edge counts twice, a self-loop once).
    pub fn arcs(&self) -> usize {
        self.indices.len()
    }

    /// Out-neighbours of `u` with arc weights, in insertion order.
    pub fn neighbors(&self, u: usize) -> impl Iterator<Item = (usize, W)> + '_ {
        let r = self.indptr[u]..self.indptr[u + 1];
        self.indices[r.clone()]
            .iter()
            .zip(&self.weights[r])
            .map(|(&v, &w)| (v as usize, w))
    }

    /// The same graph with weight `f(u, v, w)` on every arc `(u, v, w)`.
    pub fn map_weights<X>(&self, f: impl Fn(usize, usize, W) -> X) -> CsrGraph<X> {
        let arcs = (0..self.n()).flat_map(|u| self.neighbors(u).map(move |(v, w)| (u, v, w)));
        let mut weights = Vec::with_capacity(self.arcs());
        weights.extend(arcs.map(|(u, v, w)| f(u, v, w)));
        CsrGraph {
            indptr: self.indptr.clone(),
            indices: self.indices.clone(),
            weights,
        }
    }
}

impl CsrGraph {
    /// First arc `(u, v, w)` with `w < 0`, in node order.
    pub fn first_negative_arc(&self) -> Option<(usize, usize, f64)> {
        (0..self.n()).find_map(|u| {
            self.neighbors(u)
                .find(|&(_, w)| w < 0.0)
                .map(|(v, w)| (u, v, w))
        })
    }

    /// All arcs as `(u, v, w)` in storage order.
    pub fn arc_list(&self) -> Vec<(usize, usize, f64)> {
        (0..self.n())
            .flat_map(|u| self.neighbors(u).map(move |(v, w)| (u, v, w)))
            .collect()
    }

    /// Reverse graph: arc `(u, v, w)` becomes `(v, u, w)`; rows ordered by source node id.
    pub fn transpose(&self) -> CsrGraph {
        let arcs: Vec<(u32, u32, f64)> = self
            .arc_list()
            .into_iter()
            .map(|(u, v, w)| (v as u32, u as u32, w))
            .collect();
        CsrGraph::from_arcs(self.n(), &arcs)
    }

    /// Build from an edge list (stable: arcs keep their input order per source).
    /// Panics if a node id is `>= n`; intended for tests and Rust callers.
    pub fn from_arcs(n: usize, arcs: &[(u32, u32, f64)]) -> Self {
        let mut counts = vec![0usize; n + 1];
        for &(u, _, _) in arcs {
            counts[u as usize + 1] += 1;
        }
        for i in 0..n {
            counts[i + 1] += counts[i];
        }
        let indptr = counts.clone();
        let mut next = counts;
        let mut indices = vec![0u32; arcs.len()];
        let mut weights = vec![0f64; arcs.len()];
        for &(u, v, w) in arcs {
            assert!((v as usize) < n, "arc target {v} out of range for n={n}");
            let slot = &mut next[u as usize];
            indices[*slot] = v;
            weights[*slot] = w;
            *slot += 1;
        }
        CsrGraph {
            indptr,
            indices,
            weights,
        }
    }
}

/// Row-by-row builder: call `push_arc` for the arcs of node 0, then `end_row`,
/// then node 1, and so on; `finish` once all `n` rows are closed.
#[derive(Debug)]
pub struct CsrBuilder {
    indptr: Vec<usize>,
    indices: Vec<u32>,
    weights: Vec<f64>,
}

impl CsrBuilder {
    pub fn with_capacity(n: usize, arcs: usize) -> Self {
        let mut indptr = Vec::with_capacity(n + 1);
        indptr.push(0);
        CsrBuilder {
            indptr,
            indices: Vec::with_capacity(arcs),
            weights: Vec::with_capacity(arcs),
        }
    }

    pub fn push_arc(&mut self, v: u32, w: f64) {
        self.indices.push(v);
        self.weights.push(w);
    }

    pub fn end_row(&mut self) {
        self.indptr.push(self.indices.len());
    }

    /// Rows closed so far.
    pub fn rows(&self) -> usize {
        self.indptr.len() - 1
    }

    pub fn finish(self) -> CsrGraph {
        CsrGraph {
            indptr: self.indptr,
            indices: self.indices,
            weights: self.weights,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> CsrGraph {
        // 0 -> 1 (2.0), 0 -> 2 (-1.0), 2 -> 1 (0.5); node 3 isolated
        CsrGraph::from_arcs(4, &[(0, 1, 2.0), (2, 1, 0.5), (0, 2, -1.0)])
    }

    #[test]
    fn from_arcs_groups_by_source_and_keeps_order() {
        let g = sample();
        assert_eq!(g.n(), 4);
        assert_eq!(g.arcs(), 3);
        assert_eq!(
            g.neighbors(0).collect::<Vec<_>>(),
            vec![(1, 2.0), (2, -1.0)]
        );
        assert_eq!(g.neighbors(1).count(), 0);
        assert_eq!(g.neighbors(2).collect::<Vec<_>>(), vec![(1, 0.5)]);
        assert_eq!(g.neighbors(3).count(), 0);
    }

    #[test]
    fn builder_matches_from_arcs() {
        let mut b = CsrBuilder::with_capacity(4, 3);
        b.push_arc(1, 2.0);
        b.push_arc(2, -1.0);
        b.end_row();
        b.end_row();
        b.push_arc(1, 0.5);
        b.end_row();
        b.end_row();
        assert_eq!(b.rows(), 4);
        assert_eq!(b.finish(), sample());
    }

    #[test]
    fn first_negative_arc_and_arc_list() {
        let g = sample();
        assert_eq!(g.first_negative_arc(), Some((0, 2, -1.0)));
        assert_eq!(g.arc_list(), vec![(0, 1, 2.0), (0, 2, -1.0), (2, 1, 0.5)]);
        assert_eq!(
            CsrGraph::from_arcs(2, &[(0, 1, 0.0)]).first_negative_arc(),
            None
        );
    }

    #[test]
    fn map_weights_keeps_the_arcs() {
        let g = sample().map_weights(|u, v, w| (u, v, w));
        let arcs: Vec<_> = (0..4).flat_map(|u| g.neighbors(u)).collect();
        let want = sample().arc_list();
        assert_eq!(arcs, want.iter().map(|&a| (a.1, a)).collect::<Vec<_>>());
    }

    #[test]
    fn empty_graph() {
        let g = CsrGraph::from_arcs(0, &[]);
        assert_eq!((g.n(), g.arcs()), (0, 0));
        assert_eq!(g.first_negative_arc(), None);
    }
}
