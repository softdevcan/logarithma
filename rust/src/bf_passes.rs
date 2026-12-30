//! Textbook Bellman-Ford behind `lg.bellman_ford`: passes over a flat arc list. Plain
//! Rust, no PyO3.
//!
//! Step for step the Python loop it replaces: arcs in the order given, distances updated
//! in place, at most `n - 1` passes, then one check for an arc that still shortens a
//! distance. Same predecessor among equal-length paths, same negative cycle.
//!
//! `bf.rs` is another algorithm: NetworkX's queue-based version, used by the backend.

/// "No predecessor".
pub const NONE: u32 = u32::MAX;

pub type Arc = (u32, u32, f64);

/// Distances and predecessors from one source. Arc ends must be below `n`.
pub struct Passes {
    /// Infinity: not reached.
    pub dist: Vec<f64>,
    pub pred: Vec<u32>,
}

impl Passes {
    pub fn new(n: usize, source: usize) -> Self {
        let mut dist = vec![f64::INFINITY; n];
        dist[source] = 0.0;
        Passes {
            dist,
            pred: vec![NONE; n],
        }
    }

    /// The new distance of the arc's end if the arc shortens it. An arc of weight NaN or
    /// from a node not reached never does.
    fn shorter(&self, &(u, v, w): &Arc) -> Option<f64> {
        let from = self.dist[u as usize];
        let d = from + w;
        (from != f64::INFINITY && d < self.dist[v as usize]).then_some(d)
    }

    /// One pass over the arcs; false if nothing changed.
    pub fn pass(&mut self, arcs: &[Arc]) -> bool {
        let mut updated = false;
        for arc in arcs {
            if let Some(d) = self.shorter(arc) {
                self.dist[arc.1 as usize] = d;
                self.pred[arc.1 as usize] = arc.0;
                updated = true;
            }
        }
        updated
    }

    /// After the last pass: the cycle behind the first arc that still shortens a distance,
    /// first node repeated at the end. Empty if walking back from the arc reaches a node
    /// without predecessor.
    pub fn negative_cycle(&mut self, arcs: &[Arc]) -> Option<Vec<u32>> {
        let &(u, v, _) = arcs.iter().find(|arc| self.shorter(arc).is_some())?;
        self.pred[v as usize] = u;
        let mut start = v;
        for _ in 0..self.pred.len() {
            start = self.pred[start as usize];
            if start == NONE {
                return Some(Vec::new());
            }
        }
        // as many steps as nodes: `start` is on a cycle
        let mut cycle = vec![start];
        let mut current = self.pred[start as usize];
        while current != start {
            cycle.push(current);
            current = self.pred[current as usize];
        }
        cycle.push(start);
        cycle.reverse();
        Some(cycle)
    }

    /// Nodes from `source` to a reached `target`. None if the predecessors form a cycle
    /// instead: rounding of weights of very different size can close one
    /// (1 + 1e17 - 1e17 is 0, less than 1).
    pub fn path(&self, source: u32, target: u32) -> Option<Vec<u32>> {
        let mut path = vec![target];
        let mut current = target;
        while current != source {
            current = self.pred[current as usize];
            if current == NONE || path.len() == self.pred.len() {
                return None;
            }
            path.push(current);
        }
        path.reverse();
        Some(path)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn solve(n: usize, arcs: &[Arc]) -> (Passes, Option<Vec<u32>>) {
        let mut p = Passes::new(n, 0);
        for _ in 1..n {
            if !p.pass(arcs) {
                break;
            }
        }
        let cycle = p.negative_cycle(arcs);
        (p, cycle)
    }

    #[test]
    fn negative_arcs_nan_and_unreached() {
        let arcs = [
            (2, 3, 1.0),
            (0, 1, 4.0),
            (0, 2, 2.0),
            (1, 2, -3.0),
            (0, 3, f64::NAN),
            (4, 0, -9.0),
        ];
        let (p, cycle) = solve(5, &arcs);
        assert_eq!(cycle, None);
        assert_eq!(p.dist, [0.0, 4.0, 1.0, 2.0, f64::INFINITY]);
        assert_eq!(p.pred, [NONE, 0, 1, 2, NONE]);
        assert_eq!(p.path(0, 3), Some(vec![0, 1, 2, 3]));
        assert_eq!(p.path(0, 0), Some(vec![0]));
    }

    #[test]
    fn negative_cycles() {
        let (_, cycle) = solve(4, &[(0, 1, 1.0), (1, 2, 1.0), (2, 3, -3.0), (3, 1, 1.0)]);
        let cycle = cycle.unwrap();
        assert_eq!((cycle.len(), cycle.first()), (4, cycle.last()));
        assert_eq!(solve(1, &[(0, 0, -1.0)]).1, Some(vec![0, 0]));
        // not reachable from node 0
        assert_eq!(solve(3, &[(1, 2, -1.0), (2, 1, -1.0)]).1, None);
    }

    #[test]
    fn rounding_closes_a_predecessor_cycle() {
        let (p, cycle) = solve(3, &[(0, 1, 1.0), (1, 2, 1e17), (2, 1, -1e17)]);
        assert_eq!(cycle, None);
        assert_eq!(p.path(0, 1), None);
    }
}
