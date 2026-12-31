//! Textbook Bellman-Ford behind `lg.bellman_ford`: passes over a flat arc list. Plain
//! Rust, no PyO3.
//!
//! Step for step the Python loop it replaces: arcs in the order given, distances updated
//! in place, at most `n - 1` passes, then one check for an arc that still shortens a
//! distance. Same predecessor among equal-length paths, same negative cycle.
//!
//! Sums beyond the range of f64 are the exception (`overflowed`): infinity hides cycles
//! and paths, so the caller solves again with `Wide` distances.
//!
//! `bf.rs` is another algorithm: NetworkX's queue-based version, used by the backend.

/// "No predecessor".
pub const NONE: u32 = u32::MAX;

pub type Arc = (u32, u32, f64);

/// A distance: a sum of weights.
pub trait Distance: Copy {
    const ZERO: Self;
    /// Greater than every sum.
    const UNREACHED: Self;
    fn plus(self, w: f64) -> Self;
    /// False if either is NaN.
    fn less(self, other: Self) -> bool;
}

impl Distance for f64 {
    const ZERO: f64 = 0.0;
    const UNREACHED: f64 = f64::INFINITY;

    fn plus(self, w: f64) -> f64 {
        self + w
    }

    fn less(self, other: f64) -> bool {
        self < other
    }
}

/// An f64 with a wider exponent: sums in the range of f64 are those of f64, bit for bit,
/// and no run can leave the range of this one (a distance is the weight of a walk of at
/// most arcs * nodes arcs, far fewer than 2**128).
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Wide {
    /// The value itself; infinite only if a weight is, or if not reached.
    Plain(f64),
    /// The value divided by 2**128, for values beyond the range of f64.
    Beyond(f64),
}

const DOWN: f64 = 1.0 / UP;
const UP: f64 = (1u128 << 127) as f64 * 2.0;

impl Wide {
    /// Infinite if beyond the range of f64.
    pub fn value(self) -> f64 {
        match self {
            Wide::Plain(d) => d,
            Wide::Beyond(d) => d * UP,
        }
    }
}

impl Distance for Wide {
    const ZERO: Wide = Wide::Plain(0.0);
    const UNREACHED: Wide = Wide::Plain(f64::INFINITY);

    fn plus(self, w: f64) -> Wide {
        match self {
            Wide::Plain(d) => {
                let sum = d + w;
                if sum.is_infinite() && d.is_finite() && w.is_finite() {
                    Wide::Beyond(d * DOWN + w * DOWN)
                } else {
                    Wide::Plain(sum)
                }
            }
            Wide::Beyond(_) if !w.is_finite() => Wide::Plain(w),
            Wide::Beyond(d) => {
                let sum = d + w * DOWN;
                if (sum * UP).is_finite() {
                    Wide::Plain(sum * UP)
                } else {
                    Wide::Beyond(sum)
                }
            }
        }
    }

    fn less(self, other: Wide) -> bool {
        match (self, other) {
            (Wide::Plain(a), Wide::Plain(b)) | (Wide::Beyond(a), Wide::Beyond(b)) => a < b,
            // beyond every finite value, but not beyond infinity
            (Wide::Plain(a), Wide::Beyond(b)) => {
                a == f64::NEG_INFINITY || (a.is_finite() && b > 0.0)
            }
            (Wide::Beyond(a), Wide::Plain(b)) => b == f64::INFINITY || (b.is_finite() && a < 0.0),
        }
    }
}

/// Distances and predecessors from one source. Arc ends must be below `n`.
pub struct Passes<D = f64> {
    /// Infinity: not reached, or beyond the range of f64 (`reached` tells which).
    pub dist: Vec<D>,
    pub pred: Vec<u32>,
    source: u32,
}

impl Passes<f64> {
    /// After the last pass: whether a distance left the range of f64, so that the result
    /// cannot be trusted. Also true for a distance made infinite by a weight of -infinity.
    pub fn overflowed(&self, arcs: &[Arc]) -> bool {
        self.dist.contains(&f64::NEG_INFINITY)
            || arcs.iter().any(|&(u, v, w)| {
                let from = self.dist[u as usize];
                self.dist[v as usize] == f64::INFINITY
                    && from.is_finite()
                    && w.is_finite()
                    && from + w == f64::INFINITY
            })
    }
}

impl From<Passes<Wide>> for Passes<f64> {
    fn from(run: Passes<Wide>) -> Self {
        Passes {
            dist: run.dist.into_iter().map(Wide::value).collect(),
            pred: run.pred,
            source: run.source,
        }
    }
}

impl<D: Distance> Passes<D> {
    pub fn new(n: usize, source: u32) -> Self {
        let mut dist = vec![D::UNREACHED; n];
        dist[source as usize] = D::ZERO;
        Passes {
            dist,
            pred: vec![NONE; n],
            source,
        }
    }

    pub fn reached(&self, v: u32) -> bool {
        v == self.source || self.pred[v as usize] != NONE
    }

    /// The new distance of the arc's end if the arc shortens it. An arc of weight NaN or
    /// from a node not reached never does.
    fn shorter(&self, &(u, v, w): &Arc) -> Option<D> {
        let from = self.dist[u as usize];
        let d = from.plus(w);
        (from.less(D::UNREACHED) && d.less(self.dist[v as usize])).then_some(d)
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

    /// Nodes from the source to a reached `target`. None if the predecessors form a cycle
    /// instead: rounding of weights of very different size can close one
    /// (1 + 1e17 - 1e17 is 0, less than 1).
    pub fn path(&self, target: u32) -> Option<Vec<u32>> {
        let mut path = vec![target];
        let mut current = target;
        while current != self.source {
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

    fn run<D: Distance>(n: usize, arcs: &[Arc]) -> (Passes<D>, Option<Vec<u32>>) {
        let mut p = Passes::new(n, 0);
        for _ in 1..n {
            if !p.pass(arcs) {
                break;
            }
        }
        let cycle = p.negative_cycle(arcs);
        (p, cycle)
    }

    fn solve(n: usize, arcs: &[Arc]) -> (Passes, Option<Vec<u32>>) {
        run(n, arcs)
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
        assert_eq!(p.path(3), Some(vec![0, 1, 2, 3]));
        assert_eq!(p.path(0), Some(vec![0]));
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

    fn solve_wide(n: usize, arcs: &[Arc]) -> (Passes, Option<Vec<u32>>) {
        assert!(solve(n, arcs).0.overflowed(arcs));
        let (p, cycle) = run::<Wide>(n, arcs);
        (p.into(), cycle)
    }

    const B: f64 = 1e308;
    const INF: f64 = f64::INFINITY;

    #[test]
    fn wide_sums() {
        let sum = |ws: &[f64]| ws.iter().fold(Wide::ZERO, |d, &w| d.plus(w));
        // in the range of f64: the sums of f64, also after leaving it
        for ws in [
            [0.1, 0.2, -0.3],
            [5e-324, -1.5e-323, 1e-310],
            [1e17, 1.0, -1e17],
        ] {
            assert_eq!(sum(&ws), Wide::Plain(ws.iter().sum::<f64>()));
        }
        assert_eq!(sum(&[B, B, -B]), Wide::Plain(B));
        assert_eq!(sum(&[f64::MAX, f64::MAX, -f64::MAX, -f64::MAX]), Wide::ZERO);
        // f64::MAX plus half a unit in its last place rounds beyond the range
        assert!(matches!(sum(&[f64::MAX, 2f64.powi(970)]), Wide::Beyond(_)));
        assert_eq!(sum(&[-B, -B]).value(), -INF);
        assert_eq!(sum(&[-B, -B, -INF]), Wide::Plain(-INF));
        // in increasing order; not reached is the last
        let order = [
            sum(&[-INF]),
            sum(&[-B, -B, -B]),
            sum(&[-B, -B]),
            sum(&[-B]),
            Wide::ZERO,
            sum(&[B]),
            sum(&[B, B]),
            sum(&[B, B, B]),
            Wide::UNREACHED,
        ];
        for (i, a) in order.iter().enumerate() {
            for (j, b) in order.iter().enumerate() {
                assert_eq!(a.less(*b), i < j, "{a:?} {b:?}");
            }
            assert!(!a.less(Wide::Plain(f64::NAN)) && !Wide::Plain(f64::NAN).less(*a));
        }
    }

    #[test]
    fn overflow() {
        // a negative cycle, also behind a distance beyond the range
        let two = Some(vec![1, 2, 1]);
        assert_eq!(solve_wide(3, &[(0, 1, 1.0), (1, 2, -B), (2, 1, -B)]).1, two);
        let behind = [(0, 1, B), (1, 2, B), (2, 3, -B), (3, 2, -B)];
        assert!(solve_wide(4, &behind).1.is_some());
        // a cycle of weight zero is none
        let (p, cycle) = solve_wide(4, &[(0, 1, -B), (1, 2, -B), (2, 1, B), (2, 3, 1.0)]);
        assert_eq!(cycle, None);
        assert_eq!(p.dist, [0.0, -B, -INF, -INF]);
        assert_eq!(p.path(3), Some(vec![0, 1, 2, 3]));
        // back in range after a distance beyond it; node 4 is not reached
        let (p, cycle) = solve_wide(5, &[(0, 1, B), (1, 2, B), (2, 3, -B)]);
        assert_eq!((cycle, p.dist[2], p.dist[3]), (None, INF, B));
        assert_eq!(p.path(3), Some(vec![0, 1, 2, 3]));
        assert_eq!([0, 2, 4].map(|v| p.reached(v)), [true, true, false]);
        // an infinite weight is not an overflow
        let arcs = [(0, 1, INF), (0, 2, 1.0)];
        assert!(!solve(3, &arcs).0.overflowed(&arcs));
    }

    #[test]
    fn overflow_keeps_the_smallest_weights() {
        let far = [(0, 2, B), (2, 3, B)];
        let tiny = 5e-324;
        let (p, cycle) = solve_wide(4, &[&[(0, 1, tiny)], &far[..]].concat());
        assert_eq!((cycle, p.dist[1]), (None, tiny));
        let arcs = [&[(0, 1, -tiny), (1, 0, 0.0)], &far[..]].concat();
        assert!(solve_wide(4, &arcs).1.is_some());
    }

    #[test]
    fn rounding_closes_a_predecessor_cycle() {
        let (p, cycle) = solve(3, &[(0, 1, 1.0), (1, 2, 1e17), (2, 1, -1e17)]);
        assert_eq!(cycle, None);
        assert_eq!(p.path(1), None);
    }
}
