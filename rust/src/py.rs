//! PyO3 boundary: the only module that knows about Python.

use pyo3::prelude::*;

/// Health check used by tests and `scripts/dev/check.py` to prove the
/// extension imports and runs.
#[pyfunction]
fn ping() -> &'static str {
    "pong"
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", crate::VERSION)?;
    m.add_function(wrap_pyfunction!(ping, m)?)?;
    Ok(())
}
