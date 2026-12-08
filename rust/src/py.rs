//! PyO3 boundary: the only module that knows about Python.
//!
//! Errors raised here are instances of the classes in
//! `logarithma.algorithms.exceptions` (looked up at call time), so Python
//! callers see the same exception types as from the pure-Python code.

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyFloat, PyList, PyString, PyTuple};

use crate::graph::{CsrBuilder, CsrGraph};

/// Build an exception from `logarithma.algorithms.exceptions.<class>(*args)`.
fn lg_error(py: Python<'_>, class: &str, args: Vec<Bound<'_, PyAny>>) -> PyErr {
    let make = || -> PyResult<PyErr> {
        let cls = py
            .import("logarithma.algorithms.exceptions")?
            .getattr(class)?;
        Ok(PyErr::from_value(cls.call1(PyTuple::new(py, args)?)?))
    };
    make().unwrap_or_else(|e| e)
}

/// NetworkX semantics: `data.get(weight, 1)`, must be a finite-or-infinite real (not NaN).
fn edge_weight<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    weight: &Bound<'py, PyString>,
    u: &Bound<'py, PyAny>,
    v: &Bound<'py, PyAny>,
) -> PyResult<f64> {
    let data = data.cast::<PyDict>()?;
    let raw = match data.get_item(weight)? {
        Some(x) => x,
        None => return Ok(1.0),
    };
    let reject = |reason: &str| {
        lg_error(
            py,
            "InvalidWeightError",
            vec![
                u.clone(),
                v.clone(),
                raw.clone(),
                PyString::new(py, reason).into_any(),
            ],
        )
    };
    let w: f64 = raw.extract().map_err(|_| reject("not a real number"))?;
    if w.is_nan() {
        return Err(reject("NaN"));
    }
    Ok(w)
}

/// Immutable CSR snapshot of a NetworkX graph (wrapped by `logarithma.Graph`).
#[pyclass(name = "CsrGraph", module = "logarithma._core", frozen)]
pub struct PyCsrGraph {
    pub(crate) csr: CsrGraph,
    nodes: Py<PyList>,
    index: Py<PyDict>,
    directed: bool,
    multigraph: bool,
    weight: String,
}

#[pymethods]
impl PyCsrGraph {
    /// Snapshot `graph` (any NetworkX graph class). Arc order follows `G.adj`;
    /// parallel edges of a multigraph collapse to their minimum weight.
    #[staticmethod]
    #[pyo3(signature = (graph, weight = "weight"))]
    fn from_networkx(py: Python<'_>, graph: &Bound<'_, PyAny>, weight: &str) -> PyResult<Self> {
        let directed: bool = graph.call_method0("is_directed")?.extract()?;
        let multigraph: bool = graph.call_method0("is_multigraph")?.extract()?;
        // Plain graphs expose `_adj` as a dict of dicts; views (subgraph_view, reverse_view,
        // ...) expose filtered mappings -> materialize with `graph.copy()` (same class, same order).
        let adj = match graph.getattr("_adj")?.cast_into::<PyDict>() {
            Ok(d) => d,
            Err(_) => graph
                .call_method0("copy")?
                .getattr("_adj")?
                .cast_into::<PyDict>()?,
        };
        let n = adj.len();
        if n > u32::MAX as usize {
            return Err(pyo3::exceptions::PyOverflowError::new_err(
                "graphs with more than 2^32 - 1 nodes are not supported",
            ));
        }
        let index = PyDict::new(py);
        let nodes = PyList::empty(py);
        for (i, (node, _)) in adj.iter().enumerate() {
            index.set_item(&node, i)?;
            nodes.append(&node)?;
        }
        let wkey = PyString::new(py, weight);
        let mut b = CsrBuilder::with_capacity(n, 0);
        for (u, nbrs) in adj.iter() {
            for (v, data) in nbrs.cast::<PyDict>()?.iter() {
                let vi: u32 = index
                    .get_item(&v)?
                    .ok_or_else(|| {
                        pyo3::exceptions::PyKeyError::new_err(format!(
                            "adjacency refers to unknown node {v}"
                        ))
                    })?
                    .extract()?;
                let w = if multigraph {
                    let mut best = f64::INFINITY;
                    for (_, d) in data.cast::<PyDict>()?.iter() {
                        best = best.min(edge_weight(py, &d, &wkey, &u, &v)?);
                    }
                    best
                } else {
                    edge_weight(py, &data, &wkey, &u, &v)?
                };
                b.push_arc(vi, w);
            }
            b.end_row();
        }
        Ok(PyCsrGraph {
            csr: b.finish(),
            nodes: nodes.unbind(),
            index: index.unbind(),
            directed,
            multigraph,
            weight: weight.to_owned(),
        })
    }

    #[getter]
    fn number_of_nodes(&self) -> usize {
        self.csr.n()
    }

    /// Stored arcs: an undirected edge counts twice, a self-loop once.
    #[getter]
    fn number_of_arcs(&self) -> usize {
        self.csr.arcs()
    }

    #[getter]
    fn is_directed(&self) -> bool {
        self.directed
    }

    #[getter]
    fn is_multigraph(&self) -> bool {
        self.multigraph
    }

    #[getter]
    fn weight(&self) -> &str {
        &self.weight
    }

    /// Copy of the node list (position = internal id).
    fn nodes<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        self.nodes
            .bind(py)
            .get_slice(0, usize::MAX)
            .cast_into::<PyList>()
            .map_err(Into::into)
    }

    /// Internal id of `node`; raises KeyError if absent.
    fn index_of(&self, py: Python<'_>, node: &Bound<'_, PyAny>) -> PyResult<usize> {
        match self.index.bind(py).get_item(node)? {
            Some(i) => i.extract(),
            None => Err(pyo3::exceptions::PyKeyError::new_err(node.clone().unbind())),
        }
    }

    fn __contains__(&self, py: Python<'_>, node: &Bound<'_, PyAny>) -> PyResult<bool> {
        self.index.bind(py).contains(node)
    }

    fn __len__(&self) -> usize {
        self.csr.n()
    }

    /// First arc `(u, v, weight)` with a negative weight, or None.
    fn negative_arc<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyTuple>>> {
        let nodes = self.nodes.bind(py);
        self.csr
            .first_negative_arc()
            .map(|(u, v, w)| {
                PyTuple::new(
                    py,
                    [
                        nodes.get_item(u)?,
                        nodes.get_item(v)?,
                        PyFloat::new(py, w).into_any(),
                    ],
                )
            })
            .transpose()
    }

    /// All arcs as `(u, v, weight)` tuples in storage order.
    fn arcs<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let nodes = self.nodes.bind(py);
        let out = PyList::empty(py);
        for (u, v, w) in self.csr.arc_list() {
            out.append((nodes.get_item(u)?, nodes.get_item(v)?, w))?;
        }
        Ok(out)
    }
}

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
    m.add_class::<PyCsrGraph>()?;
    Ok(())
}
