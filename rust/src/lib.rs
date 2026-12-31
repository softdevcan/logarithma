//! Rust core of logarithma, imported from Python as `logarithma._core`.
//!
//! Layout rule: algorithm modules stay PyO3-free (plain Rust, testable with
//! `cargo test`); everything that touches Python lives in `py.rs`.

pub mod astar;
pub mod bf;
pub mod bf_passes;
pub mod bfs;
pub mod centrality;
pub mod distance;
pub mod fw;
pub mod graph;
pub mod johnson;
pub mod lazy_astar;
pub mod lazy_bidirectional;
mod py;
pub mod sssp;

/// Crate version; equal to the Python package version (checked by scripts/dev/check.py).
pub const VERSION: &str = env!("CARGO_PKG_VERSION");

#[cfg(test)]
mod tests {
    #[test]
    fn version_is_semver() {
        assert_eq!(super::VERSION.split('.').count(), 3);
    }
}
