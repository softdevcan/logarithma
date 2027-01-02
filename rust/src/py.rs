//! PyO3 boundary: the only module that knows about Python.
//!
//! Errors raised here are instances of the classes in
//! `logarithma.algorithms.exceptions` (looked up at call time), so Python
//! callers see the same exception types as from the pure-Python code.

use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use pyo3::exceptions::{PyIndexError, PyMemoryError, PyOverflowError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};
use pyo3::{PyTraverseError, PyVisit};

use crate::astar::{self, Outcome};
use crate::bf;
use crate::bf_passes::{self, Passes};
use crate::bfs;
use crate::breaking_barrier;
use crate::centrality;
use crate::distance::{Distance, Wide};
use crate::fw::{self, Fw, NONE};
use crate::graph::{CsrBuilder, CsrGraph};
use crate::johnson::{may_overflow, Potentials, Reweighted, Solved};
use crate::lazy_astar::{search, Found, Space};
use crate::lazy_bidirectional::{search as search_both_ways, Arc, Rows};
use crate::sssp::{self, Reached, Run, Scratch};

/// Build an exception from `logarithma.algorithms.exceptions.<class>(*args)`.
pub(crate) fn lg_error(py: Python<'_>, class: &str, args: Vec<Bound<'_, PyAny>>) -> PyErr {
    let make = || -> PyResult<PyErr> {
        let cls = py
            .import("logarithma.algorithms.exceptions")?
            .getattr(class)?;
        Ok(PyErr::from_value(cls.call1(PyTuple::new(py, args)?)?))
    };
    make().unwrap_or_else(|e| e)
}

pub(crate) type Items<'py> = Vec<(Bound<'py, PyAny>, Bound<'py, PyAny>)>;

/// `(cycle node, dist, pred, paths)` of a Bellman-Ford run.
type BfResult<'py> = (
    Option<Bound<'py, PyAny>>,
    Option<Bound<'py, PyDict>>,
    Bound<'py, PyDict>,
    Option<Bound<'py, PyDict>>,
);

/// `(status, dist, pred)` of Floyd-Warshall.
type FwResult<'py> = (
    &'static str,
    Option<Bound<'py, PyDict>>,
    Option<Bound<'py, PyDict>>,
);

/// `(status, (path, its arc weights), heuristic values)` of A*.
type AstarResult<'py> = (
    &'static str,
    Option<(Bound<'py, PyList>, Bound<'py, PyList>)>,
    Vec<Bound<'py, PyAny>>,
);

/// `(levels, paths)` of a BFS, each present only when requested.
type MaybeDicts<'py> = (Option<Bound<'py, PyDict>>, Option<Bound<'py, PyDict>>);

/// Copy a mapping's items into `out` before touching them. Iterating a dict with
/// PyO3 panics if it changes size, and Python callbacks run during the walk
/// (`__float__`, `__hash__`, `__eq__`) may mutate the graph. Plain dicts take the
/// fast path (no Python code runs while copying); views (`FilterAdjacency`, ...)
/// go through `.items()`, which keeps their order.
pub(crate) fn items_into<'py>(obj: &Bound<'py, PyAny>, out: &mut Items<'py>) -> PyResult<()> {
    out.clear();
    // Exact dicts only: a dict subclass may reorder items (OrderedDict.move_to_end,
    // overridden __iter__/items), so it goes through `.items()` like a view.
    if obj.is_exact_instance_of::<PyDict>() {
        out.extend(obj.cast::<PyDict>()?.iter());
        return Ok(());
    }
    for item in obj.call_method0("items")?.try_iter()? {
        out.push(item?.extract()?);
    }
    Ok(())
}

/// What NetworkX would compute with a weight: exact `int`/`bool` (int sums),
/// exact `float` (float sums), or another numeric type (Fraction, Decimal,
/// numpy scalars...) whose arithmetic and result type the core does not reproduce.
#[derive(Clone, Copy, PartialEq)]
pub(crate) enum Kind {
    Int,
    /// `True`/`False`: sums like an int, but NetworkX keeps the object where it
    /// copies a weight without adding (Floyd-Warshall).
    Bool,
    /// No such attribute: NetworkX's default, the int 1 (Floyd-Warshall before
    /// NetworkX 3.7: the float 1.0).
    Missing,
    Float,
    Other,
}

/// Weight types seen while converting (decides result types and delegation).
#[derive(Clone, Copy)]
struct Stats {
    all_int: bool,
    all_float: bool,
    native: bool,
    any_bool: bool,
    any_missing: bool,
    all_missing: bool,
    max_abs: f64,
}

impl Stats {
    fn new() -> Self {
        Stats {
            all_int: true,
            all_float: true,
            native: true,
            any_bool: false,
            any_missing: false,
            all_missing: true,
            max_abs: 0.0,
        }
    }

    fn add(&mut self, w: f64, kind: Kind) {
        self.all_int &= matches!(kind, Kind::Int | Kind::Bool | Kind::Missing);
        self.any_bool |= kind == Kind::Bool;
        self.any_missing |= kind == Kind::Missing;
        self.all_missing &= kind == Kind::Missing;
        self.all_float &= kind == Kind::Float;
        self.native &= kind != Kind::Other;
        self.max_abs = self.max_abs.max(w.abs());
    }
}

/// A weight value as f64 and its kind, or the reason it is not usable.
pub(crate) fn weight_value(raw: &Bound<'_, PyAny>) -> Result<(f64, Kind), &'static str> {
    if raw.is_exact_instance_of::<PyFloat>() {
        return Ok((
            raw.cast::<PyFloat>().map(|f| f.value()).unwrap_or(f64::NAN),
            Kind::Float,
        ));
    }
    if raw.is_exact_instance_of::<PyBool>() {
        return Ok((
            if raw.is_truthy().unwrap_or(false) {
                1.0
            } else {
                0.0
            },
            Kind::Bool,
        ));
    }
    if raw.is_exact_instance_of::<PyInt>() {
        // Distances are f64 sums: an int beyond 2**53 would be rounded and could change
        // which path is shortest (NetworkX sums exact ints), so reject it.
        const EXACT: i64 = 1 << 53;
        return match raw.extract::<i64>() {
            Ok(i) if (-EXACT..=EXACT).contains(&i) => Ok((i as f64, Kind::Int)),
            _ => Err("integer beyond 2**53 is not exact as float64"),
        };
    }
    match raw.extract::<f64>() {
        Ok(w) => Ok((w, Kind::Other)),
        Err(e) if e.is_instance_of::<PyOverflowError>(raw.py()) => Err("out of float64 range"),
        Err(_) => Err("not a real number"),
    }
}

/// A heuristic's value as f64 when Python's arithmetic with it is f64 arithmetic: exact
/// `float`, `int`/`bool` up to 2**53, `numpy.float64` (`np_float64`: its type, looked up once).
fn heuristic_value<'py>(
    raw: &Bound<'py, PyAny>,
    np_float64: &mut Option<Bound<'py, PyAny>>,
) -> PyResult<Option<f64>> {
    match weight_value(raw) {
        Ok((x, Kind::Other)) => {
            if np_float64.is_none() {
                let modules = raw.py().import("sys")?.getattr("modules")?;
                *np_float64 = match modules.cast::<PyDict>()?.get_item("numpy")? {
                    Some(numpy) => numpy.getattr_opt("float64")?,
                    None => None,
                };
            }
            let known = np_float64.as_ref().is_some_and(|t| raw.get_type().is(t));
            Ok(known.then_some(x))
        }
        Ok((x, _)) => Ok(Some(x)),
        Err(_) => Ok(None),
    }
}

/// NetworkX semantics: `data.get(weight, 1)`; NaN and non-numbers are rejected.
fn edge_weight<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    weight: &Bound<'py, PyString>,
    u: &Bound<'py, PyAny>,
    v: &Bound<'py, PyAny>,
) -> PyResult<(f64, Kind)> {
    let raw = if data.is_exact_instance_of::<PyDict>() {
        match data.cast::<PyDict>()?.get_item(weight)? {
            Some(x) => x,
            None => return Ok((1.0, Kind::Missing)),
        }
    } else {
        // any other mapping (UserDict, ...): exactly NetworkX's `data.get(weight, 1)`
        data.call_method1("get", (weight, 1))?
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
    let (w, kind) = weight_value(&raw).map_err(reject)?;
    if w.is_nan() {
        return Err(reject("NaN"));
    }
    Ok((w, kind))
}

/// Weight of the arc `u -> v` with its kind: the first minimum over parallel edges, like
/// `min()`. Every weight read is validated and passed to `seen`. `keyed`: a buffer.
#[allow(clippy::too_many_arguments)]
fn arc_weight<'py>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    multigraph: bool,
    wkey: &Bound<'py, PyString>,
    u: &Bound<'py, PyAny>,
    v: &Bound<'py, PyAny>,
    keyed: &mut Items<'py>,
    mut seen: impl FnMut(f64, Kind),
) -> PyResult<(f64, Kind)> {
    if !multigraph {
        let (w, kind) = edge_weight(py, data, wkey, u, v)?;
        seen(w, kind);
        return Ok((w, kind));
    }
    items_into(data, keyed)?;
    let mut best: Option<(f64, Kind)> = None;
    for (_, d) in keyed.iter() {
        let (w, kind) = edge_weight(py, d, wkey, u, v)?;
        seen(w, kind);
        if best.is_none_or(|(b, _)| w < b) {
            best = Some((w, kind));
        }
    }
    // No keys: only reachable by editing G._adj directly. NetworkX's unweighted functions
    // still see the neighbour, its weighted ones fail on min([]): no CSR reproduces both,
    // so refuse (the backend hands it to NetworkX).
    best.ok_or_else(|| {
        let reason = PyString::new(py, "multigraph edge with no keys").into_any();
        let args = vec![u.clone(), v.clone(), data.clone(), reason];
        lg_error(py, "InvalidWeightError", args)
    })
}

/// Turn adjacency rows (already copied, see `items_into`) into CSR.
fn adjacency_to_csr<'py>(
    py: Python<'py>,
    rows: &Items<'py>,
    index: &Bound<'py, PyDict>,
    multigraph: bool,
    weight: &str,
    stats: &mut Stats,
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
            let (w, _) = arc_weight(py, data, multigraph, &wkey, u, v, &mut keyed, |w, kind| {
                stats.add(w, kind)
            })?;
            b.push_arc(vi, w);
        }
        b.end_row();
    }
    Ok(b.finish())
}

/// Reverse CSR from `G._pred`, rows placed by node id (do not assume `_pred`
/// iterates like `_adj`).
fn pred_csr_with<'py>(
    py: Python<'py>,
    graph: &Bound<'py, PyAny>,
    nodes: &Bound<'py, PyList>,
    index: &Bound<'py, PyDict>,
    multigraph: bool,
    weight: &str,
    stats: &mut Stats,
) -> PyResult<CsrGraph> {
    let n = nodes.len();
    let mut rows = Items::new();
    let pred = match graph.getattr("_pred") {
        Ok(p) => p,
        Err(_) => graph.getattr("pred")?,
    };
    items_into(&pred, &mut rows)?;
    let mut placed: Vec<Option<(Bound<'py, PyAny>, Bound<'py, PyAny>)>> = vec![None; n];
    for (k, v) in rows.drain(..) {
        if let Some(i) = index.get_item(&k)? {
            let i: usize = i.extract()?;
            if i < n {
                placed[i] = Some((k, v));
            }
        }
    }
    let empty = PyDict::new(py).into_any();
    let ordered: Items<'py> = placed
        .into_iter()
        .enumerate()
        .map(|(i, r)| match r {
            Some(r) => Ok(r),
            None => Ok((nodes.get_item(i)?, empty.clone())),
        })
        .collect::<PyResult<_>>()?;
    adjacency_to_csr(py, &ordered, index, multigraph, weight, stats)
}

fn pred_csr<'py>(
    py: Python<'py>,
    graph: &Bound<'py, PyAny>,
    nodes: &Bound<'py, PyList>,
    index: &Bound<'py, PyDict>,
    multigraph: bool,
    weight: &str,
) -> PyResult<CsrGraph> {
    let mut st = Stats::new();
    pred_csr_with(py, graph, nodes, index, multigraph, weight, &mut st)
}

/// Immutable CSR snapshot of a NetworkX graph (wrapped by `logarithma.Graph`).
#[pyclass(name = "CsrGraph", module = "logarithma._core", frozen)]
pub struct PyCsrGraph {
    pub(crate) csr: CsrGraph,
    /// Reverse arcs of a directed graph in NetworkX's `G._pred` order (snapshot at
    /// conversion or by `ensure_pred`); backward searches prefer it.
    pred: OnceLock<CsrGraph>,
    /// Reverse arcs transposed from `csr` (row order by node id), used when the
    /// `G._pred` order is unknown.
    transposed: OnceLock<CsrGraph>,
    /// Reusable search state: a query costs O(nodes it reaches), not O(n).
    pool: Mutex<Vec<Scratch>>,
    nodes: Py<PyList>,
    index: Py<PyDict>,
    directed: bool,
    multigraph: bool,
    weight: String,
    stats: Stats,
    /// All weights are ints and every path sum stays below 2**53: distances are
    /// exact and returned as Python ints, as NetworkX would.
    int_dist: bool,
}

impl PyCsrGraph {
    fn ids(&self, py: Python<'_>, nodes: &[Bound<'_, PyAny>]) -> PyResult<Vec<usize>> {
        nodes.iter().map(|n| self.index_of(py, n)).collect()
    }

    fn reverse(&self) -> &CsrGraph {
        if !self.directed {
            &self.csr
        } else if let Some(pred) = self.pred.get() {
            pred
        } else {
            self.transposed.get_or_init(|| self.csr.transpose())
        }
    }

    fn take_scratch(&self) -> Scratch {
        let mut pool = self.pool.lock().unwrap_or_else(|e| e.into_inner());
        pool.pop().unwrap_or_else(|| Scratch::new(self.csr.n()))
    }

    fn give_scratch(&self, sc: Scratch) {
        let mut pool = self.pool.lock().unwrap_or_else(|e| e.into_inner());
        if pool.len() < 8 {
            pool.push(sc);
        }
    }

    /// A distance as NetworkX types it: int for exact-int graphs and for sources (0).
    fn dist_obj<'py>(
        &self,
        py: Python<'py>,
        d: f64,
        is_source: bool,
    ) -> PyResult<Bound<'py, PyAny>> {
        if self.int_dist || (is_source && d == 0.0) {
            Ok((d as i64).into_pyobject(py)?.into_any())
        } else {
            Ok(PyFloat::new(py, d).into_any())
        }
    }

    /// `{node: dist}` in settle order (NetworkX's dict order).
    fn dist_dict<'py>(
        &self,
        py: Python<'py>,
        order: &[u32],
        sources: &[usize],
        dist: impl Fn(usize, usize) -> f64,
    ) -> PyResult<Bound<'py, PyDict>> {
        let nodes = self.nodes.bind(py);
        let out = PyDict::new(py);
        for (i, &v) in order.iter().enumerate() {
            let v = v as usize;
            let is_source = sources.contains(&v);
            out.set_item(
                nodes.get_item(v)?,
                self.dist_obj(py, dist(i, v), is_source)?,
            )?;
        }
        Ok(out)
    }

    /// `{node: [path]}` for settled nodes, keyed in discovery order like NetworkX's
    /// `paths`. Lists are built in settle order (a parent settles before its child,
    /// so each path extends its parent's list), then inserted in discovery order.
    fn path_dict<'py>(
        &self,
        py: Python<'py>,
        run: &Run,
        sc: &Scratch,
    ) -> PyResult<Bound<'py, PyDict>> {
        self.paths_of(py, &run.order, &run.discovered, |v| sc.parent(v))
    }

    /// `path_dict` for any run: settle `order`, `discovered` keys, `parent` of a node.
    fn paths_of<'py>(
        &self,
        py: Python<'py>,
        order: &[u32],
        discovered: &[u32],
        parent: impl Fn(usize) -> u32,
    ) -> PyResult<Bound<'py, PyDict>> {
        let nodes = self.nodes.bind(py);
        let mut built: std::collections::HashMap<u32, Bound<'py, PyList>> =
            std::collections::HashMap::with_capacity(order.len());
        for &v in order {
            let node = nodes.get_item(v as usize)?;
            let parent = parent(v as usize);
            let path = match built.get(&parent) {
                Some(pp) if parent != sssp::NONE => {
                    // `pp + [node]`: one exact-size allocation, like NetworkX's `p1 + [w]`
                    pp.as_any()
                        .add(PyList::new(py, [&node])?)?
                        .cast_into::<PyList>()?
                }
                _ => PyList::new(py, [&node])?,
            };
            built.insert(v, path);
        }
        let out = PyDict::new(py);
        for v in discovered {
            if let Some(path) = built.get(v) {
                out.set_item(nodes.get_item(*v as usize)?, path)?;
            }
        }
        Ok(out)
    }

    /// `{node: [path]}` of a BFS in discovery order (NetworkX's `paths` order).
    /// Paths run source -> node, or node -> target for a `reverse` search.
    fn bfs_paths<'py>(
        &self,
        py: Python<'py>,
        order: &[u32],
        sc: &Scratch,
        reverse: bool,
    ) -> PyResult<Bound<'py, PyDict>> {
        let nodes = self.nodes.bind(py);
        let mut built: std::collections::HashMap<u32, Bound<'py, PyList>> =
            std::collections::HashMap::with_capacity(order.len());
        let out = PyDict::new(py);
        for &v in order {
            let node = nodes.get_item(v as usize)?;
            // a parent is discovered before its child, so its path is already built
            let path = match built.get(&sc.parent(v as usize)) {
                Some(pp) if reverse => PyList::new(py, [&node])?
                    .as_any()
                    .add(pp)?
                    .cast_into::<PyList>()?,
                Some(pp) => {
                    // `pp + [node]`: one exact-size allocation, like NetworkX's `p1 + [w]`
                    pp.as_any()
                        .add(PyList::new(py, [&node])?)?
                        .cast_into::<PyList>()?
                }
                None => PyList::new(py, [&node])?,
            };
            out.set_item(&node, &path)?;
            built.insert(v, path);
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
        let mut stats = Stats::new();
        let csr = adjacency_to_csr(py, &rows, &index, multigraph, weight, &mut stats)?;
        if (n as u64) + 2 * (csr.arcs() as u64) + 2 >= u64::from(u32::MAX) {
            // sssp packs a per-run push counter into 32 bits; one run pushes at most
            // nodes + arcs (bidirectional: 2 * arcs + 2)
            return Err(PyOverflowError::new_err(
                "graphs with nodes + 2 * arcs >= 2^32 are not supported",
            ));
        }
        let pred = OnceLock::new();
        if directed && with_pred {
            let _ = pred.set(pred_csr(py, graph, &nodes, &index, multigraph, weight)?);
        }
        let int_dist =
            stats.all_int && stats.max_abs * (n.saturating_sub(1) as f64) < 9007199254740992.0;
        Ok(PyCsrGraph {
            csr,
            pred,
            transposed: OnceLock::new(),
            pool: Mutex::new(Vec::new()),
            nodes: nodes.unbind(),
            index: index.unbind(),
            directed,
            multigraph,
            weight: weight.to_owned(),
            stats,
            int_dist,
        })
    }

    /// Snapshot `G._pred` for backward searches (NetworkX's order) unless it was
    /// taken already. `graph` must be the graph this snapshot was converted from,
    /// unchanged. No-op for undirected graphs.
    fn ensure_pred(&self, py: Python<'_>, graph: &Bound<'_, PyAny>) -> PyResult<()> {
        if self.directed && self.pred.get().is_none() {
            let mut st = Stats::new();
            let pred = pred_csr_with(
                py,
                graph,
                self.nodes.bind(py),
                self.index.bind(py),
                self.multigraph,
                &self.weight,
                &mut st,
            )?;
            let _ = self.pred.set(pred); // a concurrent call stored the same snapshot
        }
        Ok(())
    }

    /// Whether every weight is an exact Python int/float/bool (NetworkX arithmetic
    /// and result types are reproduced exactly).
    #[getter]
    fn native_weights(&self) -> bool {
        self.stats.native
    }

    /// Whether distances are returned as exact ints (all weights ints, sums < 2**53).
    #[getter]
    fn int_distances(&self) -> bool {
        self.int_dist
    }

    /// Whether all weights are ints (even if path sums might exceed 2**53).
    #[getter]
    fn int_weights(&self) -> bool {
        self.stats.all_int
    }

    /// Whether all weights are floats (no int weights, no missing weights).
    #[getter]
    fn float_weights(&self) -> bool {
        self.stats.all_float && self.csr.arcs() > 0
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

    /// Reverse arcs `(v, u, weight)` (row `v` lists its predecessors `u`) in storage
    /// order: NetworkX's `G._pred` order when it was snapshot, else transposed.
    /// Undirected graphs: the same as `arcs()`.
    fn reverse_arcs<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let nodes = self.nodes.bind(py);
        let out = PyList::empty(py);
        for (v, u, w) in self.reverse().arc_list() {
            out.append((nodes.get_item(v)?, nodes.get_item(u)?, w))?;
        }
        Ok(out)
    }

    /// Whether backward searches follow NetworkX's `G._pred` order.
    #[getter]
    fn has_pred_order(&self) -> bool {
        !self.directed || self.pred.get().is_some()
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
    /// `settle_keys`: key `paths` in settle order (NetworkX >= 3.6) instead of
    /// discovery order (<= 3.5).
    #[pyo3(signature = (sources, target = None, cutoff = None, paths = false, settle_keys = false))]
    fn dijkstra<'py>(
        &self,
        py: Python<'py>,
        sources: Vec<Bound<'py, PyAny>>,
        target: Option<Bound<'py, PyAny>>,
        cutoff: Option<f64>,
        paths: bool,
        settle_keys: bool,
    ) -> PyResult<(Bound<'py, PyDict>, Option<Bound<'py, PyDict>>)> {
        let src = self.ids(py, &sources)?;
        let tgt = target.map(|t| self.index_of(py, &t)).transpose()?;
        let csr = &self.csr;
        let mut sc = self.take_scratch();
        let run = py.detach(|| sssp::dijkstra_in(csr, &mut sc, &src, tgt, cutoff));
        let result = (|| {
            let p = match (paths, tgt) {
                (false, _) => None,
                // only the target's path is needed: build that one chain, not every path
                (true, Some(t)) => {
                    let out = PyDict::new(py);
                    let ids = sc.path_to(t);
                    if !ids.is_empty() {
                        out.set_item(self.nodes.bind(py).get_item(t)?, self.node_path(py, &ids)?)?;
                    }
                    Some(out)
                }
                (true, None) if settle_keys => {
                    Some(self.paths_of(py, &run.order, &run.order, |v| sc.parent(v))?)
                }
                (true, None) => Some(self.path_dict(py, &run, &sc)?),
            };
            let d = self.dist_dict(py, &run.order, &src, |_, v| sc.dist(v))?;
            Ok((d, p))
        })();
        self.give_scratch(sc);
        result
    }

    /// Bidirectional Dijkstra (NetworkX `bidirectional_dijkstra` semantics):
    /// `(distance, path)`, or None if `target` is unreachable. `live`: NetworkX
    /// >= 3.6 path construction (see `sssp::bidirectional_in`).
    #[pyo3(signature = (source, target, live = false))]
    fn bidirectional<'py>(
        &self,
        py: Python<'py>,
        source: Bound<'py, PyAny>,
        target: Bound<'py, PyAny>,
        live: bool,
    ) -> PyResult<Option<(Bound<'py, PyAny>, Bound<'py, PyList>)>> {
        let (s, t) = (self.index_of(py, &source)?, self.index_of(py, &target)?);
        let (fwd, bwd) = (&self.csr, self.reverse());
        let mut sc = [self.take_scratch(), self.take_scratch()];
        let found = py.detach(|| sssp::bidirectional_in(fwd, bwd, &mut sc, s, t, live));
        let [a, b] = sc;
        self.give_scratch(a);
        self.give_scratch(b);
        match found {
            Some((d, ids)) => Ok(Some((
                self.dist_obj(py, d, s == t)?,
                self.node_path(py, &ids)?,
            ))),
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
        let runs: Vec<Reached> = py.detach(|| sssp::dijkstra_many(csr, &src, cutoff));
        let out = PyList::empty(py);
        for r in runs {
            // convert and drop each run in turn (peak memory: one run + the dicts)
            let src = r
                .order
                .first()
                .map(|&v| v as usize)
                .into_iter()
                .collect::<Vec<_>>();
            out.append(self.dist_dict(py, &r.order, &src, |i, _| r.dist[i])?)?;
        }
        Ok(out)
    }

    /// Breadth-first search from `source` (NetworkX unweighted semantics; weights
    /// are ignored). `reverse` follows arcs backwards (`G._pred` order once
    /// `ensure_pred` ran), for NetworkX's `single_target_*`. Returns
    /// `(levels, paths)`, each None unless requested; levels are ints.
    #[pyo3(signature = (source, cutoff = None, lengths = true, paths = false, reverse = false))]
    fn bfs<'py>(
        &self,
        py: Python<'py>,
        source: Bound<'py, PyAny>,
        cutoff: Option<f64>,
        lengths: bool,
        paths: bool,
        reverse: bool,
    ) -> PyResult<MaybeDicts<'py>> {
        let s = self.index_of(py, &source)?;
        let g = if reverse { self.reverse() } else { &self.csr };
        let mut sc = self.take_scratch();
        let order = py.detach(|| bfs::bfs_in(g, &mut sc, &[s], cutoff));
        let result = (|| {
            let levels = if lengths {
                let nodes = self.nodes.bind(py);
                let out = PyDict::new(py);
                for &v in &order {
                    out.set_item(nodes.get_item(v as usize)?, sc.dist(v as usize) as u64)?;
                }
                Some(out)
            } else {
                None
            };
            let p = if paths {
                Some(self.bfs_paths(py, &order, &sc, reverse)?)
            } else {
                None
            };
            Ok((levels, p))
        })();
        self.give_scratch(sc);
        result
    }

    /// Levels from each source, computed in parallel without the GIL: one
    /// `{node: level}` per source, in the order given.
    #[pyo3(signature = (sources, cutoff = None))]
    fn bfs_many<'py>(
        &self,
        py: Python<'py>,
        sources: Vec<Bound<'py, PyAny>>,
        cutoff: Option<f64>,
    ) -> PyResult<Bound<'py, PyList>> {
        let src = self.ids(py, &sources)?;
        let csr = &self.csr;
        let runs: Vec<Reached> = py.detach(|| bfs::bfs_many(csr, &src, cutoff));
        let nodes = self.nodes.bind(py);
        let out = PyList::empty(py);
        for r in runs {
            let d = PyDict::new(py);
            for (i, &v) in r.order.iter().enumerate() {
                d.set_item(nodes.get_item(v as usize)?, r.dist[i] as u64)?;
            }
            out.append(d)?;
        }
        Ok(out)
    }

    /// NetworkX `predecessor(G, source, cutoff)` as `(pred, seen)` dicts. Pass
    /// `cutoff=None` for a falsy NetworkX cutoff (NetworkX then has no limit).
    #[pyo3(signature = (source, cutoff = None))]
    fn bfs_predecessor<'py>(
        &self,
        py: Python<'py>,
        source: Bound<'py, PyAny>,
        cutoff: Option<f64>,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
        let s = self.index_of(py, &source)?;
        let csr = &self.csr;
        let mut sc = self.take_scratch();
        let p = py.detach(|| bfs::predecessor_in(csr, &mut sc, s, cutoff));
        self.give_scratch(sc);
        let nodes = self.nodes.bind(py);
        let lists: Vec<Bound<'py, PyList>> = p.order.iter().map(|_| PyList::empty(py)).collect();
        for &(pos, v) in &p.pairs {
            lists[pos as usize].append(nodes.get_item(v as usize)?)?;
        }
        let (pred, seen) = (PyDict::new(py), PyDict::new(py));
        for (i, &v) in p.order.iter().enumerate() {
            let node = nodes.get_item(v as usize)?;
            pred.set_item(&node, &lists[i])?;
            seen.set_item(&node, p.level[i])?;
        }
        Ok((pred, seen))
    }

    /// Betweenness of every node before NetworkX's `_rescale` (node order), from
    /// `sources` in the order given. BFS when `weighted` is false (weights ignored),
    /// else Dijkstra (non-negative weights; the Python layer checks). Sources run in
    /// parallel, `chunk` at a time; their contributions are added in source order.
    #[pyo3(signature = (sources, weighted, endpoints, chunk))]
    fn betweenness(
        &self,
        py: Python<'_>,
        sources: Vec<Bound<'_, PyAny>>,
        weighted: bool,
        endpoints: bool,
        chunk: usize,
    ) -> PyResult<Vec<f64>> {
        let src = self.ids(py, &sources)?;
        let csr = &self.csr;
        let mut bc = vec![0.0; csr.n()];
        for part in src.chunks(chunk.max(1)) {
            let parts = py.detach(|| centrality::contributions(csr, part, weighted));
            centrality::accumulate(&mut bc, part, &parts, endpoints);
            py.check_signals()?; // Ctrl+C between batches (the whole job may take long)
        }
        Ok(bc)
    }

    /// NetworkX `closeness_centrality` of each of `nodes` (in that order). Searches
    /// the reverse graph of a directed graph, as NetworkX does with `G.reverse()`.
    #[pyo3(signature = (nodes, weighted, wf_improved))]
    fn closeness(
        &self,
        py: Python<'_>,
        nodes: Vec<Bound<'_, PyAny>>,
        weighted: bool,
        wf_improved: bool,
    ) -> PyResult<Vec<f64>> {
        let ids = self.ids(py, &nodes)?;
        let g = self.reverse();
        let exact_int = !weighted || self.int_dist;
        let mut out = Vec::with_capacity(ids.len());
        // nodes are independent: batches keep Ctrl+C responsive on long runs. A batch
        // does ~n work per node, so it shrinks as n grows (never below one node per thread).
        let batch = ((1usize << 22) / self.csr.n().max(1))
            .min(256)
            .max(rayon::current_num_threads());
        for part in ids.chunks(batch) {
            out.extend(
                py.detach(|| centrality::closeness(g, part, weighted, exact_int, wf_improved)),
            );
            py.check_signals()?;
        }
        Ok(out)
    }

    /// NetworkX `_inner_bellman_ford` from `sources` (each starting at distance 0
    /// with no predecessors). Returns `(cycle, dist, pred, paths)`: `cycle` is the
    /// node where a negative cycle was detected (then `dist` and `paths` are None).
    /// `paths` (if `want_paths`) maps `target`, or else every reached node, to the
    /// first path `_build_paths_from_predecessors` yields (None if it yields none);
    /// an unreached `target` is left out.
    #[pyo3(signature = (sources, heuristic = true, want_paths = false, target = None))]
    fn bellman_ford<'py>(
        &self,
        py: Python<'py>,
        sources: Vec<Bound<'py, PyAny>>,
        heuristic: bool,
        want_paths: bool,
        target: Option<Bound<'py, PyAny>>,
    ) -> PyResult<BfResult<'py>> {
        let src = self.ids(py, &sources)?;
        let tgt = target.map(|t| self.index_of(py, &t)).transpose()?;
        let csr = &self.csr;
        let st = py.detach(|| bf::inner_bellman_ford(csr, &src, heuristic));
        let nodes = self.nodes.bind(py);
        let pred = PyDict::new(py);
        for &v in &st.order {
            let preds = st.preds[v as usize]
                .iter()
                .map(|&p| nodes.get_item(p as usize))
                .collect::<PyResult<Vec<_>>>()?;
            pred.set_item(nodes.get_item(v as usize)?, PyList::new(py, preds)?)?;
        }
        if let Some(c) = st.cycle {
            // NetworkX appends to pred[c] even if c had no dist entry yet
            let node = nodes.get_item(c as usize)?;
            if !pred.contains(&node)? {
                let preds = st.preds[c as usize]
                    .iter()
                    .map(|&p| nodes.get_item(p as usize))
                    .collect::<PyResult<Vec<_>>>()?;
                pred.set_item(&node, PyList::new(py, preds)?)?;
            }
            return Ok((Some(node), None, pred, None));
        }
        let dist = self.dist_dict(py, &st.order, &src, |_, v| st.dist[v])?;
        let paths = if want_paths {
            let mut is_source = vec![false; csr.n()];
            for &s in &src {
                is_source[s] = true;
            }
            let reached: Vec<usize> = match tgt {
                Some(t) if st.order.contains(&(t as u32)) => vec![t],
                Some(_) => Vec::new(),
                None => st.order.iter().map(|&v| v as usize).collect(),
            };
            let out = PyDict::new(py);
            let mut seen = vec![false; csr.n()];
            for v in reached {
                let path = match bf::first_path(&st, &is_source, v, &mut seen) {
                    Some(ids) => self.node_path(py, &ids)?.into_any(),
                    None => py.None().into_bound(py),
                };
                out.set_item(nodes.get_item(v)?, path)?;
            }
            Some(out)
        } else {
            None
        };
        Ok((None, Some(dist), pred, paths))
    }

    /// Whether some self-loop has a negative weight (anywhere in the graph).
    fn negative_selfloop(&self) -> bool {
        (0..self.csr.n()).any(|u| self.csr.neighbors(u).any(|(v, w)| v == u && w < 0.0))
    }

    /// NetworkX `negative_edge_cycle`: Bellman-Ford from an added node with an
    /// arc of weight 1 to every node (the caller handles graphs without edges).
    #[pyo3(signature = (heuristic = true))]
    fn has_negative_cycle(&self, py: Python<'_>, heuristic: bool) -> bool {
        let csr = &self.csr;
        py.detach(|| {
            let aug = bf::with_super_source(csr, !self.directed);
            bf::inner_bellman_ford(&aug, &[csr.n()], heuristic)
                .cycle
                .is_some()
        })
    }

    /// NetworkX `johnson`: `("cycle", None)` on a negative cycle,
    /// `("negative", None)` if a reweighted arc is negative (NetworkX's Dijkstra
    /// could raise: let NetworkX run it), else `("ok", {node: paths})`.
    /// `settle_keys`: paths keyed like NetworkX >= 3.6 (see `dijkstra`).
    #[pyo3(signature = (settle_keys = false))]
    fn johnson<'py>(
        &self,
        py: Python<'py>,
        settle_keys: bool,
    ) -> PyResult<(&'static str, Option<Bound<'py, PyDict>>)> {
        let csr = &self.csr;
        let n = csr.n();
        let all: Vec<usize> = (0..n).collect();
        let st = py.detach(|| bf::inner_bellman_ford(csr, &all, true));
        if st.cycle.is_some() {
            return Ok(("cycle", None));
        }
        let Some(rw) = py.detach(|| bf::johnson_weights(csr, &st.dist)) else {
            return Ok(("negative", None));
        };
        let nodes = self.nodes.bind(py);
        let out = PyDict::new(py);
        for chunk in all.chunks(64) {
            let runs: Vec<sssp::Sssp> = py.detach(|| {
                use rayon::prelude::*;
                chunk
                    .par_iter()
                    .map(|&s| sssp::dijkstra(&rw, &[s], None, None))
                    .collect()
            });
            for (&s, r) in chunk.iter().zip(&runs) {
                let keys = if settle_keys { &r.order } else { &r.discovered };
                let paths = self.paths_of(py, &r.order, keys, |v| r.parent[v])?;
                out.set_item(nodes.get_item(s)?, paths)?;
            }
            py.check_signals()?; // Ctrl+C between chunks (the output is n^2)
        }
        Ok(("ok", Some(out)))
    }

    /// NetworkX `floyd_warshall_predecessor_and_distance`: `("ok", dist, pred)` (`pred`
    /// None unless `want_pred`), `("cycle", None, None)` on a negative cycle, or
    /// `("networkx", None, None)` when NetworkX's result has types or values the core does
    /// not reproduce. Rows of `dist` are `defaultdict(default)`, as NetworkX returns them.
    /// `legacy`: NetworkX < 3.7 (no negative-cycle check, a missing weight is the float
    /// 1.0, keys in `G.edges` order).
    fn floyd_warshall<'py>(
        &self,
        py: Python<'py>,
        default: Bound<'py, PyAny>,
        want_pred: bool,
        legacy: bool,
    ) -> PyResult<FwResult<'py>> {
        let csr = &self.csr;
        let n = csr.n();
        let s = &self.stats;
        // NetworkX < 3.7 keeps the last of equal zeros (0, 0.0, -0.0), on self-loops and
        // among parallel edges
        let float_zero = || {
            !s.all_int
                && (0..n).any(|u| {
                    csr.neighbors(u)
                        .any(|(v, w)| w == 0.0 && (v == u || self.multigraph))
                })
        };
        if s.any_bool || (legacy && ((s.any_missing && !s.all_missing) || float_zero())) {
            return Ok(("networkx", None, None));
        }
        let edge_order = legacy && !self.directed;
        if edge_order && !py.detach(|| fw::symmetric(csr)) {
            return Ok(("networkx", None, None)); // it reads one weight per edge
        }
        let mut fw = py
            .detach(|| Fw::new(csr, want_pred, edge_order))
            .ok_or_else(|| PyMemoryError::new_err(format!("{n} x {n} distance matrix")))?;
        if !run_fw(py, &mut fw, n)? {
            let status = if legacy { "networkx" } else { "cycle" };
            return Ok((status, None, None));
        }
        let nodes: Vec<Bound<'py, PyAny>> = self.nodes.bind(py).iter().collect();
        let as_int = self.int_dist && !(legacy && s.any_missing);
        let zero = 0i64.into_pyobject(py)?.into_any();
        let inf = PyFloat::new(py, f64::INFINITY).into_any();
        let row_type = py.import("collections")?.getattr("defaultdict")?;
        let dist = PyDict::new(py);
        let mut written = vec![usize::MAX; n];
        for u in 0..n {
            let row_obj = row_type.call1((&default,))?;
            let row = row_obj.cast::<PyDict>()?;
            let values = fw.dist(u);
            let mut put = |v: usize| -> PyResult<()> {
                if written[v] == u {
                    return Ok(());
                }
                written[v] = u;
                let d = values[v];
                if v == u {
                    row.set_item(&nodes[v], &zero)
                } else if d == f64::INFINITY {
                    row.set_item(&nodes[v], &inf)
                } else if as_int {
                    row.set_item(&nodes[v], d as i64)
                } else {
                    row.set_item(&nodes[v], d)
                }
            };
            if legacy {
                put(u)?;
            }
            for &v in fw.arcs(u) {
                put(v as usize)?;
            }
            put(u)?;
            for v in 0..n {
                put(v)?;
            }
            dist.set_item(&nodes[u], row)?;
            py.check_signals()?;
        }
        if !want_pred {
            return Ok(("ok", Some(dist), None));
        }
        let pred = PyDict::new(py);
        for &u in fw.outer() {
            let row = PyDict::new(py);
            let values = fw.pred(u as usize);
            for &v in fw.keys(u as usize) {
                row.set_item(&nodes[v as usize], &nodes[values[v as usize] as usize])?;
            }
            pred.set_item(&nodes[u as usize], row)?;
            py.check_signals()?;
        }
        Ok(("ok", Some(dist), Some(pred)))
    }

    /// NetworkX `astar_path`: `("ok", (path, weights of its arcs), [])`, `("nopath", None,
    /// [])`, or `("networkx", None, calls)` when a heuristic value or a priority is not
    /// reproducible in f64. `calls`: what `heuristic` returned, in order, so that NetworkX
    /// can be run without calling it again for these. `heuristic` None: zero.
    fn astar<'py>(
        &self,
        py: Python<'py>,
        source: Bound<'py, PyAny>,
        target: Bound<'py, PyAny>,
        heuristic: Option<Bound<'py, PyAny>>,
        cutoff: Option<f64>,
    ) -> PyResult<AstarResult<'py>> {
        let (s, t) = (self.index_of(py, &source)?, self.index_of(py, &target)?);
        let (csr, int) = (&self.csr, self.int_dist);
        let mut sc = self.take_scratch();
        let mut calls = Vec::new();
        let out = match &heuristic {
            None => {
                py.detach(|| astar::astar_in(csr, &mut sc, s, t, cutoff, int, |_| Ok(Some(0.0))))
            }
            Some(h) => {
                let nodes = self.nodes.bind(py);
                let mut np_float64 = None;
                astar::astar_in(csr, &mut sc, s, t, cutoff, int, |v| {
                    if calls.len() % 1024 == 1023 {
                        py.check_signals()?; // a heuristic written in C never checks
                    }
                    let raw = h.call1((nodes.get_item(v)?, &target))?;
                    let value = heuristic_value(&raw, &mut np_float64);
                    calls.push(raw);
                    value
                })
            }
        };
        self.give_scratch(sc);
        let ids = match out? {
            Outcome::Path(ids) => ids,
            Outcome::NoPath => return Ok(("nopath", None, vec![])),
            Outcome::Unsupported => return Ok(("networkx", None, calls)),
        };
        let weights = PyList::empty(py);
        for arc in ids.windows(2) {
            let w = csr
                .neighbors(arc[0] as usize)
                .find(|&(v, _)| v == arc[1] as usize)
                .map_or(f64::NAN, |(_, w)| w);
            weights.append(self.dist_obj(py, w, false)?)?;
        }
        Ok(("ok", Some((self.node_path(py, &ids)?, weights)), vec![]))
    }

    /// Duan et al.'s SSSP (`breaking_barrier::sssp`; weights must not be negative):
    /// `({node: distance} in node order, counts of the run)`. `kt` forces (k, t).
    #[pyo3(signature = (source, kt=None))]
    fn breaking_barrier<'py>(
        &self,
        py: Python<'py>,
        source: Bound<'py, PyAny>,
        kt: Option<(u32, u32)>,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
        let s = self.index_of(py, &source)?;
        let solved = py.detach(|| {
            breaking_barrier::sssp(&self.csr, s, kt, || Python::attach(|py| py.check_signals()))
        })?;
        let Some((dist, st)) = solved else {
            return Err(PyMemoryError::new_err(
                "the constant-degree graph has more than 2**32 nodes",
            ));
        };
        let out = PyDict::new(py);
        for (node, d) in self.nodes.bind(py).iter().zip(dist) {
            if d < f64::INFINITY {
                out.set_item(node, d)?;
            }
        }
        let stats = PyDict::new(py);
        for (name, count) in [
            ("nodes", st.nodes),
            ("k", st.k.into()),
            ("t", st.t.into()),
            ("l", st.l.into()),
            ("relax", st.relax),
            ("repull", st.repull),
            ("overlap", st.overlap),
            ("pivots_over", st.pivots_over),
            ("lemma39", st.lemma39),
            ("prepend_violation", st.prepend_violation),
            ("pseudocode_diverged", st.pseudocode_diverged),
        ] {
            stats.set_item(name, count)?;
        }
        Ok((out, stats))
    }

    /// Bidirectional BFS (NetworkX `bidirectional_shortest_path`): the path, or
    /// None if `target` is unreachable.
    fn bfs_bidirectional<'py>(
        &self,
        py: Python<'py>,
        source: Bound<'py, PyAny>,
        target: Bound<'py, PyAny>,
    ) -> PyResult<Option<Bound<'py, PyList>>> {
        let (s, t) = (self.index_of(py, &source)?, self.index_of(py, &target)?);
        let (fwd, bwd) = (&self.csr, self.reverse());
        let mut sc = [self.take_scratch(), self.take_scratch()];
        let found = py.detach(|| bfs::bidirectional_in(fwd, bwd, &mut sc, s, t));
        let [a, b] = sc;
        self.give_scratch(a);
        self.give_scratch(b);
        found.map(|ids| self.node_path(py, &ids)).transpose()
    }
}

/// Every step of Floyd-Warshall; false on a negative cycle. Ctrl+C is checked between
/// blocks of about 2**28 relaxations (at least one step).
fn run_fw(py: Python<'_>, fw: &mut Fw, n: usize) -> PyResult<bool> {
    let block = ((1usize << 28) / (n * n).max(1)).max(1);
    for from in (0..n).step_by(block) {
        if !py.detach(|| fw.run(from, from.saturating_add(block))) {
            return Ok(false);
        }
        py.check_signals()?;
    }
    Ok(true)
}

/// Solved Floyd-Warshall state behind `lg.floyd_warshall` and `lg.floyd_warshall_path`.
/// Nodes are positions `0..n`; the Python side reads the graph and its weights.
#[pyclass(module = "logarithma._core", frozen)]
struct FloydWarshall {
    fw: Fw,
    n: usize,
    /// First node with a negative distance to itself once all steps are done, else None.
    #[pyo3(get)]
    negative: Option<usize>,
}

#[pymethods]
impl FloydWarshall {
    #[new]
    fn new(py: Python<'_>, n: usize, arcs: Vec<(u32, u32, f64)>) -> PyResult<Self> {
        if arcs.iter().any(|a| a.0.max(a.1) as usize >= n) {
            return Err(PyIndexError::new_err("arc end out of range"));
        }
        let mut fw = py
            .detach(|| Fw::from_arcs(n, &arcs))
            .ok_or_else(|| PyMemoryError::new_err(format!("{n} x {n} distance matrix")))?;
        let mut negative = None;
        if !run_fw(py, &mut fw, n)? {
            for w in fw.stopped()..n {
                py.detach(|| fw.sequential_step(w));
                py.check_signals()?;
            }
            negative = fw.first_negative();
        }
        Ok(FloydWarshall { fw, n, negative })
    }

    /// `({v: distance}, {v: predecessor or None})` from node `u`, keyed by `nodes`.
    fn row<'py>(
        &self,
        py: Python<'py>,
        nodes: Vec<Bound<'py, PyAny>>,
        u: usize,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
        if nodes.len() != self.n || u >= self.n {
            return Err(PyIndexError::new_err("node out of range"));
        }
        let inf = PyFloat::new(py, f64::INFINITY);
        row_dicts(py, &nodes, self.fw.dist(u), self.fw.pred(u), &inf)
    }

    /// `({u: {v: distance}}, {u: {v: predecessor or None}})`, keyed by `nodes`.
    fn rows<'py>(
        &self,
        py: Python<'py>,
        nodes: Vec<Bound<'py, PyAny>>,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
        if nodes.len() != self.n {
            return Err(PyIndexError::new_err("node out of range"));
        }
        let inf = PyFloat::new(py, f64::INFINITY);
        let (dist, pred) = (PyDict::new(py), PyDict::new(py));
        for (u, node) in nodes.iter().enumerate() {
            let (d, p) = row_dicts(py, &nodes, self.fw.dist(u), self.fw.pred(u), &inf)?;
            dist.set_item(node, d)?;
            pred.set_item(node, p)?;
            py.check_signals()?;
        }
        Ok((dist, pred))
    }
}

/// `({v: distance}, {v: predecessor or None})` of one source, keyed by `nodes`.
/// `NONE` in `pred`: no predecessor. `inf` is shared by all unreachable nodes.
fn row_dicts<'py>(
    py: Python<'py>,
    nodes: &[Bound<'py, PyAny>],
    dist_row: &[f64],
    pred_row: &[u32],
    inf: &Bound<'py, PyFloat>,
) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
    let (dist, pred) = (PyDict::new(py), PyDict::new(py));
    for ((node, &d), &p) in nodes.iter().zip(dist_row).zip(pred_row) {
        if d == f64::INFINITY {
            dist.set_item(node, inf)?;
        } else {
            dist.set_item(node, d)?;
        }
        if p == NONE {
            pred.set_item(node, py.None())?;
        } else {
            pred.set_item(node, &nodes[p as usize])?;
        }
    }
    Ok((dist, pred))
}

/// Finished single-source run behind `lg.bellman_ford` and `lg.bellman_ford_path`. Nodes
/// are positions `0..n`; the Python side reads the graph and its weights.
#[pyclass(module = "logarithma._core", frozen)]
struct BellmanFord {
    run: Passes,
    /// Negative cycle (see `Passes::negative_cycle`), else None.
    #[pyo3(get)]
    cycle: Option<Vec<u32>>,
}

/// The passes of Bellman-Ford over `arcs`, whose ends and `source` are below `n`.
fn bellman_ford_passes<D: Distance>(
    py: Python<'_>,
    n: usize,
    source: u32,
    arcs: &[bf_passes::Arc],
) -> PyResult<Passes<D>> {
    let mut run = Passes::new(n, source);
    // Ctrl+C is checked between blocks of about 2**26 arcs (at least one pass)
    let block = ((1usize << 26) / arcs.len().max(1)).max(1);
    let mut left = n - 1;
    while left > 0 {
        let passes = left.min(block);
        if !py.detach(|| (0..passes).all(|_| run.pass(arcs))) {
            break;
        }
        left -= passes;
        py.check_signals()?;
    }
    Ok(run)
}

#[pymethods]
impl BellmanFord {
    /// `both_ways`: every edge is an arc `u -> v` followed by `v -> u`.
    #[new]
    fn new(
        py: Python<'_>,
        n: usize,
        source: u32,
        edges: Vec<(u32, u32, f64)>,
        both_ways: bool,
    ) -> PyResult<Self> {
        if n >= NONE as usize
            || source as usize >= n
            || edges.iter().any(|a| a.0.max(a.1) as usize >= n)
        {
            return Err(PyIndexError::new_err("node out of range"));
        }
        let arcs: Vec<bf_passes::Arc> = py.detach(|| {
            if both_ways {
                let both = |(u, v, w)| [(u, v, w), (v, u, w)];
                edges.into_iter().flat_map(both).collect()
            } else {
                edges
            }
        });
        let mut run = bellman_ford_passes::<f64>(py, n, source, &arcs)?;
        if py.detach(|| run.overflowed(&arcs)) {
            let mut wide = bellman_ford_passes::<Wide>(py, n, source, &arcs)?;
            let cycle = py.detach(|| wide.negative_cycle(&arcs));
            let run = wide.into();
            return Ok(BellmanFord { run, cycle });
        }
        let cycle = py.detach(|| run.negative_cycle(&arcs));
        Ok(BellmanFord { run, cycle })
    }

    /// Distance of node `v`; infinity if not reached or beyond the range of f64.
    fn distance(&self, v: usize) -> PyResult<f64> {
        let d = self.run.dist.get(v).copied();
        d.ok_or_else(|| PyIndexError::new_err("node out of range"))
    }

    fn reached(&self, v: u32) -> PyResult<bool> {
        self.distance(v as usize)?;
        Ok(self.run.reached(v))
    }

    /// Positions of the nodes on the path to a reached node `v`; None if the
    /// predecessors form a cycle (see `Passes::path`).
    fn path(&self, v: u32) -> PyResult<Option<Vec<u32>>> {
        self.distance(v as usize)?;
        Ok(self.run.path(v))
    }

    /// `({v: distance}, {v: predecessor or None})`, keyed by `nodes`.
    fn row<'py>(
        &self,
        py: Python<'py>,
        nodes: Vec<Bound<'py, PyAny>>,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
        if nodes.len() != self.run.dist.len() {
            return Err(PyIndexError::new_err("node out of range"));
        }
        let inf = PyFloat::new(py, f64::INFINITY);
        row_dicts(py, &nodes, &self.run.dist, &self.run.pred, &inf)
    }
}

/// Potentials and reweighted arcs behind `lg.johnson` and `lg.johnson_path`. Nodes are
/// positions `0..n`; the Python side reads the graph and its weights.
#[pyclass(module = "logarithma._core", frozen)]
struct Johnson {
    graph: Solved,
    n: usize,
    /// `(node, cycle)` of a negative cycle (see `Potentials::negative_cycle`), else None.
    #[pyo3(get)]
    negative: Option<(usize, Vec<u32>)>,
}

fn solve_johnson<D: Distance>(py: Python<'_>, csr: &CsrGraph) -> PyResult<Johnson>
where
    Solved: From<Reweighted<D>>,
{
    let n = csr.n();
    let mut pot = Potentials::<D>::new(n);
    // Ctrl+C is checked between blocks of about 2**26 arcs (at least one pass)
    let block = ((1usize << 26) / (csr.arcs() + n).max(1)).max(1);
    let mut left = n.saturating_sub(1);
    while left > 0 {
        let passes = left.min(block);
        if !py.detach(|| (0..passes).all(|_| pot.pass(csr))) {
            break;
        }
        left -= passes;
        py.check_signals()?;
    }
    let (negative, graph) = py.detach(|| {
        let negative = pot.negative_cycle(csr);
        (negative, Reweighted::new(csr, pot.h).into())
    });
    Ok(Johnson { graph, n, negative })
}

#[pymethods]
impl Johnson {
    /// `arcs`: at most one per ordered pair, grouped by source in adjacency order.
    #[new]
    fn new(py: Python<'_>, n: usize, arcs: Vec<(u32, u32, f64)>) -> PyResult<Self> {
        if n >= NONE as usize || arcs.iter().any(|a| a.0.max(a.1) as usize >= n) {
            return Err(PyIndexError::new_err("arc end out of range"));
        }
        let (csr, large) = py.detach(|| {
            let csr = CsrGraph::from_arcs(n, &arcs);
            let large = may_overflow(&csr);
            (csr, large)
        });
        if large {
            solve_johnson::<Wide>(py, &csr)
        } else {
            solve_johnson::<f64>(py, &csr)
        }
    }

    /// `({v: distance}, {v: predecessor or None})` from node `u`, keyed by `nodes`.
    fn row<'py>(
        &self,
        py: Python<'py>,
        nodes: Vec<Bound<'py, PyAny>>,
        u: usize,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
        if nodes.len() != self.n || u >= self.n {
            return Err(PyIndexError::new_err("node out of range"));
        }
        let row = py.detach(|| self.graph.row(u));
        let inf = PyFloat::new(py, f64::INFINITY);
        row_dicts(py, &nodes, &row.dist, &row.pred, &inf)
    }

    /// `({u: {v: distance}}, {u: {v: predecessor or None}})`, keyed by `nodes`.
    fn rows<'py>(
        &self,
        py: Python<'py>,
        nodes: Vec<Bound<'py, PyAny>>,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
        if nodes.len() != self.n {
            return Err(PyIndexError::new_err("node out of range"));
        }
        let inf = PyFloat::new(py, f64::INFINITY);
        let (dist, pred) = (PyDict::new(py), PyDict::new(py));
        for from in (0..self.n).step_by(64) {
            let batch = from..self.n.min(from + 64);
            let solved = py.detach(|| self.graph.rows(batch.clone()));
            for (u, row) in batch.zip(&solved) {
                let (d, p) = row_dicts(py, &nodes, &row.dist, &row.pred, &inf)?;
                dist.set_item(&nodes[u], d)?;
                pred.set_item(&nodes[u], p)?;
            }
            py.check_signals()?;
        }
        Ok((dist, pred))
    }
}

/// `x` as f64 if Python's `float + x` is plain f64 addition: exact `float`, `int`, `bool`.
/// None for other types and for ints out of float range.
fn plain_number(x: &Bound<'_, PyAny>) -> Option<f64> {
    if x.is_exact_instance_of::<PyFloat>() {
        return x.cast::<PyFloat>().ok().map(|f| f.value());
    }
    if x.is_exact_instance_of::<PyInt>() || x.is_exact_instance_of::<PyBool>() {
        return x.extract().ok();
    }
    None
}

/// Python's `g + x`, with its errors.
fn py_add(g: f64, x: &Bound<'_, PyAny>) -> PyResult<f64> {
    match plain_number(x) {
        Some(x) => Ok(g + x),
        None => PyFloat::new(x.py(), g).add(x)?.extract(),
    }
}

/// The part of a NetworkX graph a search has met, read row by row from the live graph.
pub(crate) struct LiveGraph<'py> {
    py: Python<'py>,
    /// node -> id
    index: Bound<'py, PyDict>,
    /// id -> node
    pub(crate) nodes: Vec<Bound<'py, PyAny>>,
    /// neighbours and edge data of the row `load` read last
    row: Items<'py>,
    /// when other threads last had a chance to run
    yielded: Instant,
}

impl<'py> LiveGraph<'py> {
    pub(crate) fn new(py: Python<'py>) -> Self {
        LiveGraph {
            py,
            index: PyDict::new(py),
            nodes: Vec::new(),
            row: Items::new(),
            yielded: Instant::now(),
        }
    }

    pub(crate) fn id(&mut self, node: &Bound<'py, PyAny>) -> PyResult<u32> {
        if let Some(id) = self.index.get_item(node)? {
            return id.extract();
        }
        let id = u32::try_from(self.nodes.len())?;
        self.index.set_item(node, id)?;
        self.nodes.push(node.clone());
        Ok(id)
    }

    /// Let other threads run and see Ctrl+C, now and then.
    pub(crate) fn breathe(&mut self) -> PyResult<()> {
        // When no Python code runs in the search, nothing else lets go of the GIL.
        // Not more often: a waiting thread is only sure to get it after asking for it, which
        // it does 5 ms (Windows: up to a 16 ms timer tick) after the last release.
        if self.yielded.elapsed() >= Duration::from_millis(20) {
            self.py.detach(|| ());
            self.py.check_signals()?;
            self.yielded = Instant::now();
        }
        Ok(())
    }

    /// Read `adj[u]` into `row`.
    fn load(&mut self, adj: &Bound<'py, PyAny>, u: u32) -> PyResult<()> {
        self.breathe()?;
        items_into(&adj.get_item(&self.nodes[u as usize])?, &mut self.row)
    }
}

/// A live NetworkX graph as `lg.astar` sees it. Rows are copied before use, so a heuristic
/// or a `__hash__` that changes the graph cannot invalidate an iterator.
struct NxSpace<'py> {
    py: Python<'py>,
    adj: Bound<'py, PyAny>,
    multigraph: bool,
    wkey: Bound<'py, PyString>,
    target: Bound<'py, PyAny>,
    heuristic: Option<Bound<'py, PyAny>>,
    algorithm: Bound<'py, PyString>,
    /// `nodes` as the row that last improved a node spells it (1, 1.0 and True are one node)
    live: LiveGraph<'py>,
    current: u32,
    ids: Vec<u32>,
    keyed: Items<'py>,
    /// Python's `min`, looked up at the first parallel edges
    min: Option<Bound<'py, PyAny>>,
}

impl<'py> NxSpace<'py> {
    /// `data.get("weight", 1)`; None: the attribute is missing.
    fn raw_weight(&self, data: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
        if data.is_exact_instance_of::<PyDict>() {
            return data.cast::<PyDict>()?.get_item(&self.wkey);
        }
        data.call_method1("get", (&self.wkey, 1)).map(Some)
    }

    /// Weight of row entry `i`, the first minimum over parallel edges like Python's `min`.
    fn weight(&mut self, i: usize) -> PyResult<Bound<'py, PyAny>> {
        let one = || PyInt::new(self.py, 1).into_any();
        let data = self.live.row[i].1.clone();
        if !self.multigraph {
            return Ok(self.raw_weight(&data)?.unwrap_or_else(one));
        }
        let mut keyed = std::mem::take(&mut self.keyed);
        items_into(&data, &mut keyed)?;
        if let [(_, d)] = keyed.as_slice() {
            let w = self.raw_weight(d)?.unwrap_or_else(one);
            self.keyed = keyed;
            return Ok(w);
        }
        let all = PyList::empty(self.py);
        for (_, d) in &keyed {
            all.append(self.raw_weight(d)?.unwrap_or_else(one))?;
        }
        self.keyed = keyed;
        let min = match &self.min {
            Some(min) => min,
            None => {
                let min = self.py.import("builtins")?.getattr("min")?;
                self.min.insert(min)
            }
        };
        min.call1((all,))
    }
}

impl Space for NxSpace<'_> {
    type Error = PyErr;

    fn row(&mut self, u: u32, out: &mut Vec<u32>) -> PyResult<()> {
        self.current = u;
        self.live.load(&self.adj, u)?;
        out.clear();
        for i in 0..self.live.row.len() {
            let v = self.live.row[i].0.clone();
            out.push(self.live.id(&v)?);
        }
        self.ids.clone_from(out);
        Ok(())
    }

    fn extend(&mut self, i: usize, g: f64) -> PyResult<f64> {
        let w = self.weight(i)?;
        let negative = match plain_number(&w) {
            Some(x) => x < 0.0,
            None => w.lt(0)?,
        };
        if negative {
            let (u, v) = (&self.live.nodes[self.current as usize], &self.live.row[i].0);
            let args = vec![u.clone(), v.clone(), w, self.algorithm.clone().into_any()];
            return Err(lg_error(self.py, "NegativeWeightError", args));
        }
        py_add(g, &w)
    }

    fn priority(&mut self, i: usize, g: f64) -> PyResult<f64> {
        let v = &self.live.row[i].0;
        self.live.nodes[self.ids[i] as usize] = v.clone();
        match &self.heuristic {
            None => Ok(g),
            Some(h) => py_add(g, &h.call1((v, &self.target))?),
        }
    }
}

/// `lg.astar`: `(distance, path, nodes expanded, nodes generated)`; unreachable: `(inf, [], ..)`.
/// The caller has checked that both nodes are in `graph`. `heuristic` None: zero.
#[pyfunction]
fn lazy_astar<'py>(
    py: Python<'py>,
    graph: Bound<'py, PyAny>,
    source: Bound<'py, PyAny>,
    target: Bound<'py, PyAny>,
    heuristic: Option<Bound<'py, PyAny>>,
    algorithm: Bound<'py, PyString>,
) -> PyResult<(f64, Bound<'py, PyList>, usize, usize)> {
    if let Some(h) = &heuristic {
        h.call1((&source, &target))?; // decides nothing, but callers may count or raise
    }
    let mut space = NxSpace {
        py,
        adj: graph.getattr("_adj")?,
        multigraph: graph.call_method0("is_multigraph")?.extract()?,
        wkey: PyString::new(py, "weight"),
        target: target.clone(),
        heuristic,
        algorithm,
        live: LiveGraph::new(py),
        current: 0,
        ids: Vec::new(),
        keyed: Items::new(),
        min: None,
    };
    let (s, t) = (space.live.id(&source)?, space.live.id(&target)?);
    let Found {
        path,
        expanded,
        generated,
    } = search(&mut space, s, t)?;
    let Some((dist, ids)) = path else {
        return Ok((f64::INFINITY, PyList::empty(py), expanded, generated));
    };
    // the ends are the caller's own objects
    space.live.nodes[t as usize] = target;
    space.live.nodes[s as usize] = source;
    let path = PyList::new(py, ids.iter().map(|&v| &space.live.nodes[v as usize]))?;
    Ok((dist, path, expanded, generated))
}

/// Reads the rows of `lazy_bidirectional`.
struct NxRows<'py> {
    live: LiveGraph<'py>,
    /// Successors, predecessors (the same mapping for an undirected graph).
    adj: [Bound<'py, PyAny>; 2],
    multigraph: bool,
    wkey: Bound<'py, PyString>,
    keyed: Items<'py>,
}

impl Rows for NxRows<'_> {
    type Error = PyErr;

    fn row(&mut self, dir: usize, u: u32, out: &mut Vec<Arc>) -> PyResult<()> {
        let py = self.live.py;
        self.live.load(&self.adj[dir], u)?;
        let row = std::mem::take(&mut self.live.row);
        let here = self.live.nodes[u as usize].clone();
        for (other, data) in &row {
            let (a, b) = if dir == 0 {
                (&here, other)
            } else {
                (other, &here)
            };
            let (multi, keyed) = (self.multigraph, &mut self.keyed);
            let (weight, kind) = arc_weight(py, data, multi, &self.wkey, a, b, keyed, |_, _| ())?;
            if weight < 0.0 {
                let w = PyFloat::new(py, weight).into_any();
                let name = PyString::new(py, "bidirectional_dijkstra").into_any();
                let args = vec![a.clone(), b.clone(), w, name];
                return Err(lg_error(py, "NegativeWeightError", args));
            }
            out.push(Arc {
                node: self.live.id(other)?,
                weight,
                int: matches!(kind, Kind::Int | Kind::Bool | Kind::Missing),
            });
        }
        self.live.row = row;
        Ok(())
    }
}

/// `lg.bidirectional_dijkstra` on a NetworkX graph: `(distance, path)`, None if there is no
/// path. The caller has checked that `source` and `target` are different nodes of `graph`.
/// The distance is an int if every weight on the path is one and the sum is exact.
#[pyfunction]
fn lazy_bidirectional<'py>(
    py: Python<'py>,
    graph: Bound<'py, PyAny>,
    source: Bound<'py, PyAny>,
    target: Bound<'py, PyAny>,
    weight: Bound<'py, PyString>,
) -> PyResult<Option<(Bound<'py, PyAny>, Bound<'py, PyList>)>> {
    let succ = graph.getattr("_adj")?;
    let pred = if graph.call_method0("is_directed")?.extract()? {
        graph.getattr("_pred").or_else(|_| graph.getattr("pred"))?
    } else {
        succ.clone()
    };
    let mut rows = NxRows {
        live: LiveGraph::new(py),
        adj: [succ, pred],
        multigraph: graph.call_method0("is_multigraph")?.extract()?,
        wkey: weight,
        keyed: Items::new(),
    };
    let (s, t) = (rows.live.id(&source)?, rows.live.id(&target)?);
    let Some(found) = search_both_ways(&mut rows, s, t)? else {
        return Ok(None);
    };
    let dist = if found.int && found.dist < (1u64 << 53) as f64 {
        (found.dist as i64).into_pyobject(py)?.into_any()
    } else {
        PyFloat::new(py, found.dist).into_any()
    };
    let nodes = found.path.iter().map(|&v| &rows.live.nodes[v as usize]);
    Ok(Some((dist, PyList::new(py, nodes)?)))
}

/// Health check used by tests and `scripts/dev/check.py` to prove the
/// extension imports and runs.
#[pyfunction]
fn ping() -> &'static str {
    "pong"
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", crate::VERSION.replace("-rc.", "rc"))?; // as Python spells it
    m.add_function(wrap_pyfunction!(ping, m)?)?;
    m.add_function(wrap_pyfunction!(lazy_astar, m)?)?;
    m.add_function(wrap_pyfunction!(lazy_bidirectional, m)?)?;
    crate::py_live::register(m)?;
    m.add_class::<PyCsrGraph>()?;
    m.add_class::<FloydWarshall>()?;
    m.add_class::<Johnson>()?;
    m.add_class::<BellmanFord>()?;
    Ok(())
}
