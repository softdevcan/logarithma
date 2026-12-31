//! Distances as sums of f64 weights, with a wider type for sums beyond the range of f64.
//! Plain Rust, no PyO3. Used by `bf_passes.rs` and `johnson.rs`.

use std::cmp::Ordering;
use std::ops::{Add, Sub};

/// A sum of weights. Comparisons with a NaN are false, as for f64.
pub trait Distance:
    Copy + PartialOrd + From<f64> + Add<Output = Self> + Sub<Output = Self> + Send + Sync
{
    /// Infinite if beyond the range of f64.
    fn value(self) -> f64;
}

impl Distance for f64 {
    fn value(self) -> f64 {
        self
    }
}

/// An f64 with a wider exponent: sums in the range of f64 are those of f64, bit for bit,
/// and no run can leave the range of this one (a sum has far fewer than 2**128 terms).
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Wide {
    /// The value itself; infinite only if a weight is, or if not reached.
    Plain(f64),
    /// The value divided by 2**128, for values beyond the range of f64.
    Beyond(f64),
}

const DOWN: f64 = 1.0 / UP;
const UP: f64 = (1u128 << 127) as f64 * 2.0;

impl From<f64> for Wide {
    fn from(w: f64) -> Wide {
        Wide::Plain(w)
    }
}

impl Distance for Wide {
    fn value(self) -> f64 {
        match self {
            Wide::Plain(d) => d,
            Wide::Beyond(d) => d * UP,
        }
    }
}

impl Add for Wide {
    type Output = Wide;

    fn add(self, other: Wide) -> Wide {
        let sum = match (self, other) {
            (Wide::Plain(a), Wide::Plain(b)) => {
                let sum = a + b;
                if sum.is_infinite() && a.is_finite() && b.is_finite() {
                    return Wide::Beyond(a * DOWN + b * DOWN);
                }
                return Wide::Plain(sum);
            }
            (Wide::Beyond(_), Wide::Plain(w)) | (Wide::Plain(w), Wide::Beyond(_))
                if !w.is_finite() =>
            {
                return Wide::Plain(w)
            }
            (Wide::Beyond(a), Wide::Plain(b)) | (Wide::Plain(b), Wide::Beyond(a)) => a + b * DOWN,
            (Wide::Beyond(a), Wide::Beyond(b)) => a + b,
        };
        if (sum * UP).is_finite() {
            Wide::Plain(sum * UP)
        } else {
            Wide::Beyond(sum)
        }
    }
}

impl Sub for Wide {
    type Output = Wide;

    fn sub(self, other: Wide) -> Wide {
        self + match other {
            Wide::Plain(d) => Wide::Plain(-d),
            Wide::Beyond(d) => Wide::Beyond(-d),
        }
    }
}

impl PartialOrd for Wide {
    fn partial_cmp(&self, other: &Wide) -> Option<Ordering> {
        match (self, other) {
            (Wide::Plain(a), Wide::Plain(b)) | (Wide::Beyond(a), Wide::Beyond(b)) => {
                a.partial_cmp(b)
            }
            // beyond every finite value, but not beyond infinity
            (Wide::Plain(a), Wide::Beyond(b)) if a.is_finite() => 0.0.partial_cmp(b),
            (Wide::Plain(a), Wide::Beyond(_)) => a.partial_cmp(&0.0),
            (Wide::Beyond(_), Wide::Plain(_)) => other.partial_cmp(self).map(Ordering::reverse),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const B: f64 = 1e308;
    const INF: f64 = f64::INFINITY;

    fn sum(ws: &[f64]) -> Wide {
        ws.iter().fold(Wide::from(0.0), |d, &w| d + w.into())
    }

    #[test]
    fn sums() {
        // in the range of f64: the sums of f64, also after leaving it
        for ws in [
            [0.1, 0.2, -0.3],
            [5e-324, -1.5e-323, 1e-310],
            [1e17, 1.0, -1e17],
        ] {
            assert_eq!(sum(&ws), Wide::Plain(ws.iter().sum::<f64>()));
        }
        assert_eq!(sum(&[B, B, -B]), Wide::Plain(B));
        let zero = Wide::from(0.0);
        assert_eq!(sum(&[f64::MAX, f64::MAX, -f64::MAX, -f64::MAX]), zero);
        // f64::MAX plus half a unit in its last place rounds beyond the range
        assert!(matches!(sum(&[f64::MAX, 2f64.powi(970)]), Wide::Beyond(_)));
        assert_eq!(sum(&[-B, -B]).value(), -INF);
        assert_eq!(sum(&[-B, -B, -INF]), Wide::Plain(-INF));
    }

    #[test]
    fn differences() {
        let (two, three) = (sum(&[B, B]), sum(&[B, B, B]));
        assert_eq!(two - two, Wide::Plain(0.0));
        assert_eq!(two - B.into(), Wide::Plain(B));
        assert_eq!(Wide::from(B) - two, Wide::Plain(-B));
        assert!(matches!(three - sum(&[-B, -B]), Wide::Beyond(d) if d > 0.0));
        assert_eq!(two - INF.into(), Wide::Plain(-INF));
        assert_eq!(Wide::from(INF) - two, Wide::Plain(INF));
        assert!((Wide::from(INF) - INF.into()).value().is_nan());
    }

    #[test]
    fn order() {
        // in increasing order; not reached is the last
        let order = [
            sum(&[-INF]),
            sum(&[-B, -B, -B]),
            sum(&[-B, -B]),
            sum(&[-B]),
            sum(&[]),
            sum(&[B]),
            sum(&[B, B]),
            sum(&[B, B, B]),
            sum(&[INF]),
        ];
        for (i, a) in order.iter().enumerate() {
            for (j, b) in order.iter().enumerate() {
                assert_eq!(a.partial_cmp(b), Some(i.cmp(&j)), "{a:?} {b:?}");
            }
            assert_eq!(a.partial_cmp(&Wide::Plain(f64::NAN)), None);
            assert_eq!(Wide::Plain(f64::NAN).partial_cmp(a), None);
        }
    }
}
