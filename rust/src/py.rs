//! PyO3 boundary: the only module that knows about Python.
//!
//! Errors raised here are instances of the classes in
//! `logarithma.algorithms.exceptions` (looked up at call time), so Python
//! callers see the same exception types as from the pure-Python code.

use std::sync::OnceLock;

use pyo3::exceptions::PyOverflowError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};
use pyo3::{PyTraverseError, PyVisit};

use crate::graph::{CsrBuilder, CsrGraph};
use crate::sssp::{self, Sssp};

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

type Items<'py> = Vec<(Bound<'py, PyAny>, Bound<'py, PyAny>)>;

/// Copy a mapping's items into `out` before touching them. Iterating a dict with
/// PyO3 panics if it changes size, and Python callbacks run during the walk
/// (`__float__`, `__hash__`, `__eq__`) may mutate the graph. Plain dicts take the
/// fast path (no Python code runs while copying); views (`FilterAdjacency`, ...)
/// go through `.items()`, which keeps their order.
fn items_into<'py>(obj: &Bound<'py, PyAny>, out: &mut Items<'py>) -> PyResult<()> {
    out.clear();
    if let Ok(d) = obj.cast::<PyDict>() {
        out.extend(d.iter());
        return Ok(());
    }
    for item in obj.call_method0("items")?.try_iter()? {
        out.push(item?.extract()?);
    }
    Ok(())
}

/// A weight value as f64, or the reason it is not usable.
fn weight_value(raw: &Bound<'_, PyAny>) -> Result<f64, &'static str> {
    if let Ok(f) = raw.cast::<PyFloat>() {
        return Ok(f.value());
    }
    if raw.is_exact_instance_of::<PyInt>() {
        if let Ok(i) = raw.extract::<i64>() {
            return Ok(i as f64); // same rounding as Python's float(int)
        }
    }
    match raw.extract::<f64>() {
        Ok(w) => Ok(w),
        Err(e) if e.is_instance_of::<PyOverflowError>(raw.py()) => Err("out of float64 range"),
        Err(_) => Err("not a real number"),
    }
}

/// NetworkX semantics: `data.get(weight, 1)`; NaN and non-numbers are rejected.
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
    let w = weight_value(&raw).map_err(reject)?;
    if w.is_nan() {
        return Err(reject("NaN"));
    }
    Ok(w)
}

/// Turn adjacency rows (already copied, see `items_into`) into CSR.
fn adjacency_to_csr<'py>(
    py: Python<'py>,
    rows: &Items<'py>,
    index: &Bound<'py, PyDict>,
    multigraph: bool,
    weight: &str,
) -> PyResult<CsrGraph> {
    let wkey = PyString::new(py, weight);
    let mut b = CsrBuilder::with_capacity(rows.len(), 0);
    let (mut nbrs, mut keyed) = (Items::new(), Items::new());
    for (u, nbr_map) in rows {
        items_into(nbr_map, &mut nbrs)?;
        for (v, data) in &nbrs {
            let vi: u32 = index
                .get_item(v)?
                .ok_or_else(|| {
                    pyo3::exceptions::PyKeyError::new_err(format!(
                        "adjacency refers to unknown node {v}"
                    ))
                })?
                .extract()?;
            let w = if multigraph {
                items_into(data, &mut keyed)?;
                if keyed.is_empty() {
                    continue; // a key dict with no edges is not an edge
                }
                let mut best = f64::INFINITY;
                for (_, d) in &keyed {
                    best = best.min(edge_weight(py, d, &wkey, u, v)?);
                }
                best
            } else {
                edge_weight(py, data, &wkey, u, v)?
            };
            b.push_arc(vi, w);
        }
        b.end_row();
    }
    Ok(b.finish())
}

/// Immutable CSR snapshot of a NetworkX graph (wrapped by `logarithma.Graph`).
#[pyclass(name = "CsrGraph", module = "logarithma._core", frozen)]
pub struct PyCsrGraph {
    pub(crate) csr: CsrGraph,
    /// Reverse arcs of a directed graph: from `G._pred` (NetworkX order) when
    /// requested at conversion, otherwise transposed from `csr` on first use.
    rev: OnceLock<CsrGraph>,
    nodes: Py<PyList>,
    index: Py<PyDict>,
    directed: bool,
    multigraph: bool,
    weight: String,
}

impl PyCsrGraph {
    fn ids(&self, py: Python<'_>, nodes: &[Bound<'_, PyAny>]) -> PyResult<Vec<usize>> {
        nodes.iter().map(|n| self.index_of(py, n)).collect()
    }

    fn reverse(&self) -> &CsrGraph {
        if self.directed {
            self.rev.get_or_init(|| self.csr.transpose())
        } else {
            &self.csr
        }
    }

    /// `{node: dist}` in settle order (NetworkX's dict order).
    fn dist_dict<'py>(&self, py: Python<'py>, r: &Sssp) -> PyResult<Bound<'py, PyDict>> {
        let nodes = self.nodes.bind(py);
        let out = PyDict::new(py);
        for &v in &r.order {
            out.set_item(nodes.get_item(v as usize)?, r.dist[v as usize])?;
        }
        Ok(out)
    }

    /// `{node: [path]}` in settle order; each path extends its parent's list
    /// (a parent always settles before its child), like NetworkX's `paths`.
    fn path_dict<'py>(&self, py: Python<'py>, r: &Sssp) -> PyResult<Bound<'py, PyDict>> {
        let nodes = self.nodes.bind(py);
        let mut built: Vec<Option<Bound<'py, PyList>>> = vec![None; r.dist.len()];
        let out = PyDict::new(py);
        for &v in &r.order {
            let v = v as usize;
            let node = nodes.get_item(v)?;
            let path = match r.parent[v] {
                sssp::NONE => PyList::new(py, [&node])?,
                p => match &built[p as usize] {
                    Some(pp) => {
                        let l = pp.get_slice(0, usize::MAX).cast_into::<PyList>()?;
                        l.append(&node)?;
                        l
                    }
                    None => PyList::new(py, [&node])?,
                },
            };
            out.set_item(&node, &path)?;
            built[v] = Some(path);
        }
        Ok(out)
    }

    fn node_path<'py>(&self, py: Python<'py>, ids: &[u32]) -> PyResult<Bound<'py, PyList>> {
        let nodes = self.nodes.bind(py);
        let items = ids
            .iter()
            .map(|&i| nodes.get_item(i as usize))
            .collect::<PyResult<Vec<_>>>()?;
        PyList::new(py, items)
    }
}

#[pymethods]
impl PyCsrGraph {
    /// Snapshot `graph` (any NetworkX graph class). Arc order follows `G.adj`;
    /// parallel edges of a multigraph collapse to their minimum weight.
    #[staticmethod]
    #[pyo3(signature = (graph, weight = "weight", with_pred = false))]
    fn from_networkx(
        py: Python<'_>,
        graph: &Bound<'_, PyAny>,
        weight: &str,
        with_pred: bool,
    ) -> PyResult<Self> {
        let directed: bool = graph.call_method0("is_directed")?.extract()?;
        let multigraph: bool = graph.call_method0("is_multigraph")?.extract()?;
        let mut rows = Items::new();
        items_into(&graph.getattr("_adj")?, &mut rows)?;
        let n = rows.len();
        if n > u32::MAX as usize {
            return Err(pyo3::exceptions::PyOverflowError::new_err(
                "graphs with more than 2^32 - 1 nodes are not supported",
            ));
        }
        let index = PyDict::new(py);
        let nodes = PyList::empty(py);
        for (i, (node, _)) in rows.iter().enumerate() {
            index.set_item(node, i)?;
            nodes.append(node)?;
        }
        let csr = adjacency_to_csr(py, &rows, &index, multigraph, weight)?;
        if (n as u64) + (csr.arcs() as u64) >= u64::from(u32::MAX) {
            // sssp packs a per-run push counter (< nodes + arcs) into 32 bits
            return Err(PyOverflowError::new_err(
                "graphs with nodes + arcs >= 2^32 are not supported",
            ));
        }
        let rev = OnceLock::new();
        if directed && with_pred {
            items_into(&graph.getattr("_pred")?, &mut rows)?;
            let _ = rev.set(adjacency_to_csr(py, &rows, &index, multigraph, weight)?);
        }
        Ok(PyCsrGraph {
            csr,
            rev,
            nodes: nodes.unbind(),
            index: index.unbind(),
            directed,
            multigraph,
            weight: weight.to_owned(),
        })
    }

    /// Lets the cycle collector see the node objects this snapshot holds
    /// (a node that references the snapshot would otherwise leak).
    fn __traverse__(&self, visit: PyVisit<'_>) -> Result<(), PyTraverseError> {
        visit.call(&self.nodes)?;
        visit.call(&self.index)?;
        Ok(())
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

    /// Multi-source Dijkstra (NetworkX `_dijkstra_multisource` semantics).
    /// Returns `(dist, paths)`; `paths` is None unless requested. Weights must be
    /// non-negative (checked by the Python layer). Missing nodes raise KeyError.
    #[pyo3(signature = (sources, target = None, cutoff = None, paths = false))]
    fn dijkstra<'py>(
        &self,
        py: Python<'py>,
        sources: Vec<Bound<'py, PyAny>>,
        target: Option<Bound<'py, PyAny>>,
        cutoff: Option<f64>,
        paths: bool,
    ) -> PyResult<(Bound<'py, PyDict>, Option<Bound<'py, PyDict>>)> {
        let src = self.ids(py, &sources)?;
        let tgt = target.map(|t| self.index_of(py, &t)).transpose()?;
        let csr = &self.csr;
        let r = py.detach(|| sssp::dijkstra(csr, &src, tgt, cutoff));
        let p = if paths {
            Some(self.path_dict(py, &r)?)
        } else {
            None
        };
        Ok((self.dist_dict(py, &r)?, p))
    }

    /// Bidirectional Dijkstra (NetworkX `_bidirectional_dijkstra` semantics):
    /// `(distance, path)`, or None if `target` is unreachable.
    fn bidirectional<'py>(
        &self,
        py: Python<'py>,
        source: Bound<'py, PyAny>,
        target: Bound<'py, PyAny>,
    ) -> PyResult<Option<(f64, Bound<'py, PyList>)>> {
        let (s, t) = (self.index_of(py, &source)?, self.index_of(py, &target)?);
        let (fwd, bwd) = (&self.csr, self.reverse());
        match py.detach(|| sssp::bidirectional(fwd, bwd, s, t)) {
            Some((d, ids)) => Ok(Some((d, self.node_path(py, &ids)?))),
            None => Ok(None),
        }
    }

    /// Independent single-source runs, computed in parallel without the GIL.
    /// Returns one `{node: dist}` per source, in the order given.
    #[pyo3(signature = (sources, cutoff = None))]
    fn dijkstra_many<'py>(
        &self,
        py: Python<'py>,
        sources: Vec<Bound<'py, PyAny>>,
        cutoff: Option<f64>,
    ) -> PyResult<Bound<'py, PyList>> {
        let src = self.ids(py, &sources)?;
        let csr = &self.csr;
        let runs = py.detach(|| sssp::dijkstra_many(csr, &src, cutoff));
        let out = PyList::empty(py);
        for r in &runs {
            out.append(self.dist_dict(py, r)?)?;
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
