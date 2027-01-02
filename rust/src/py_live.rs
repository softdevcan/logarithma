//! PyO3 boundary of the algorithms that read a NetworkX graph directly, without an
//! `lg.Graph`: traversals, spanning trees and maximum flow. Shared helpers are in `py.rs`.
//!
//! Callers (the Python shells) have checked the kind of graph and that nodes given by the
//! user are in it.

use std::time::{Duration, Instant};

use pyo3::exceptions::{PyOverflowError, PyTypeError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};

use crate::flow::{Amount, Network};
use crate::mst;
use crate::py::{items_into, lg_error, weight_value, Items, Kind, LiveGraph};
use crate::sssp::NONE;
use crate::traversal::{self, Levels, Order, Rows};

// ---------------------------------------------------------------------------
// Traversals
// ---------------------------------------------------------------------------

/// Rows of neighbours, read from the live graph when a walk asks for them.
struct NxRows<'py> {
    live: LiveGraph<'py>,
    adj: Bound<'py, PyAny>,
    /// Name a neighbour twice if parallel edges lead to it (see `traversal::find_cycle`).
    parallel: bool,
    roots: std::vec::IntoIter<Bound<'py, PyAny>>,
    row: Items<'py>,
    keys: Vec<Bound<'py, PyAny>>,
}

impl<'py> NxRows<'py> {
    /// `roots`: the walk starts from every node, not from given ones.
    fn new(graph: &Bound<'py, PyAny>, roots: bool) -> PyResult<Self> {
        let adj = graph.getattr("_adj")?;
        let mut nodes = Vec::new();
        if roots {
            keys_into(&adj, &mut nodes)?;
        }
        Ok(NxRows {
            live: LiveGraph::new(graph.py()),
            adj,
            parallel: false,
            roots: nodes.into_iter(),
            row: Items::new(),
            keys: Vec::new(),
        })
    }

    fn list(&self, py: Python<'py>, ids: &[u32]) -> PyResult<Bound<'py, PyList>> {
        PyList::new(py, ids.iter().map(|&v| &self.live.nodes[v as usize]))
    }
}

/// Copy a mapping's keys before touching them (see `items_into`).
fn keys_into<'py>(obj: &Bound<'py, PyAny>, out: &mut Vec<Bound<'py, PyAny>>) -> PyResult<()> {
    out.clear();
    if obj.is_exact_instance_of::<PyDict>() {
        out.extend(obj.cast::<PyDict>()?.iter().map(|(k, _)| k));
        return Ok(());
    }
    for key in obj.try_iter()? {
        out.push(key?);
    }
    Ok(())
}

impl Rows for NxRows<'_> {
    type Error = PyErr;

    fn row(&mut self, u: u32, out: &mut Vec<u32>) -> PyResult<()> {
        self.live.breathe()?;
        let nbrs = self.adj.get_item(&self.live.nodes[u as usize])?;
        if self.parallel {
            items_into(&nbrs, &mut self.row)?;
            for (v, edges) in &self.row {
                let v = self.live.id(v)?;
                out.push(v);
                if edges.len()? > 1 {
                    out.push(v);
                }
            }
            return Ok(());
        }
        keys_into(&nbrs, &mut self.keys)?;
        for v in &self.keys {
            out.push(self.live.id(v)?);
        }
        Ok(())
    }

    fn next_root(&mut self) -> PyResult<Option<u32>> {
        self.roots.next().map(|v| self.live.id(&v)).transpose()
    }
}

/// `{node: level}` in discovery order.
fn levels_dict<'py>(
    py: Python<'py>,
    rows: &NxRows<'py>,
    found: &Levels,
) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    for (&v, &d) in found.order.iter().zip(&found.dist) {
        out.set_item(&rows.live.nodes[v as usize], d)?;
    }
    Ok(out)
}

/// `lg.bfs`. The loop of `traversal::bfs` with the result dict itself as the set of nodes
/// seen: one lookup per arc and no node ids, which took longer than the search.
#[pyfunction]
fn bfs<'py>(graph: Bound<'py, PyAny>, source: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    let py = graph.py();
    let adj = graph.getattr("_adj")?;
    let mut live = LiveGraph::new(py); // for `breathe`
    let dist = PyDict::new(py);
    dist.set_item(&source, 0)?;
    let (mut level, mut next, mut keys) = (vec![source], Vec::new(), Vec::new());
    for d in 1u32.. {
        if level.is_empty() {
            break;
        }
        let d = PyInt::new(py, d);
        for u in level.drain(..) {
            live.breathe()?;
            keys_into(&adj.get_item(u)?, &mut keys)?;
            for v in keys.drain(..) {
                if !dist.contains(&v)? {
                    dist.set_item(&v, &d)?;
                    next.push(v);
                }
            }
        }
        std::mem::swap(&mut level, &mut next);
    }
    Ok(dist)
}

/// `lg.bfs_path`: `({node: level}, {node: path})`. With a `target` the search ends there and
/// only its path is given, `[]` if it was not reached.
#[pyfunction]
fn bfs_path<'py>(
    graph: Bound<'py, PyAny>,
    source: Bound<'py, PyAny>,
    target: Option<Bound<'py, PyAny>>,
) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
    let py = graph.py();
    let mut rows = NxRows::new(&graph, false)?;
    let s = rows.live.id(&source)?;
    let t = target.as_ref().map(|t| rows.live.id(t)).transpose()?;
    let found = traversal::bfs(&mut rows, s, t)?;
    let paths = PyDict::new(py);
    if let Some(target) = target {
        let mut ids = Vec::new();
        let mut at = found.target.unwrap_or(NONE);
        while at != NONE {
            ids.push(found.order[at as usize]);
            at = found.parent[at as usize];
        }
        ids.reverse();
        paths.set_item(target, rows.list(py, &ids)?)?;
    } else {
        let mut built: Vec<Bound<'py, PyList>> = Vec::with_capacity(found.order.len());
        for (i, (&v, &p)) in found.order.iter().zip(&found.parent).enumerate() {
            let node = &rows.live.nodes[v as usize];
            let mut path = PyList::new(py, [node])?;
            if p != NONE {
                path = built[p as usize].as_any().add(path)?.cast_into()?;
            }
            paths.set_item(node, &path)?;
            built.push(path);
            if i % 4096 == 4095 {
                py.check_signals()?;
            }
        }
    }
    Ok((levels_dict(py, &rows, &found)?, paths))
}

/// `lg.dfs`.
#[pyfunction]
fn dfs<'py>(graph: Bound<'py, PyAny>, source: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyList>> {
    let mut rows = NxRows::new(&graph, false)?;
    let s = rows.live.id(&source)?;
    let order = traversal::dfs(&mut rows, s)?;
    rows.list(graph.py(), &order)
}

/// `lg.dfs_path`.
#[pyfunction]
fn dfs_path<'py>(
    graph: Bound<'py, PyAny>,
    source: Bound<'py, PyAny>,
    target: Bound<'py, PyAny>,
) -> PyResult<Option<Bound<'py, PyList>>> {
    let mut rows = NxRows::new(&graph, false)?;
    let (s, t) = (rows.live.id(&source)?, rows.live.id(&target)?);
    let path = traversal::dfs_path(&mut rows, s, t)?;
    path.map(|ids| rows.list(graph.py(), &ids)).transpose()
}

/// `lg.detect_cycle`: the cycle, None if there is none.
#[pyfunction]
fn find_cycle<'py>(graph: Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyList>>> {
    let directed: bool = graph.call_method0("is_directed")?.extract()?;
    let multigraph: bool = graph.call_method0("is_multigraph")?.extract()?;
    let mut rows = NxRows::new(&graph, true)?;
    rows.parallel = multigraph && !directed;
    let cycle = traversal::find_cycle(&mut rows, directed)?;
    cycle.map(|ids| rows.list(graph.py(), &ids)).transpose()
}

/// `lg.tarjan_scc`.
#[pyfunction]
fn tarjan_scc<'py>(graph: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyList>> {
    let py = graph.py();
    let mut rows = NxRows::new(&graph, true)?;
    let found = traversal::scc(&mut rows)?;
    let out = PyList::empty(py);
    let mut start = 0;
    for &end in &found.ends {
        out.append(rows.list(py, &found.nodes[start..end])?)?;
        start = end;
    }
    Ok(out)
}

/// `lg.topological_sort`: `(order, None)` or `(None, cycle)`; Kahn's algorithm (`kahn`) does
/// not find the cycle: `(None, None)`.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn topological_sort<'py>(
    graph: Bound<'py, PyAny>,
    kahn: bool,
) -> PyResult<(Option<Bound<'py, PyList>>, Option<Bound<'py, PyList>>)> {
    let py = graph.py();
    let mut rows = NxRows::new(&graph, true)?;
    if kahn {
        let order = traversal::topological_kahn(&mut rows)?;
        let order = order.map(|ids| rows.list(py, &ids)).transpose()?;
        return Ok((order, None));
    }
    Ok(match traversal::topological_dfs(&mut rows)? {
        Order::Sorted(ids) => (Some(rows.list(py, &ids)?), None),
        Order::Cycle(ids) => (None, Some(rows.list(py, &ids)?)),
    })
}

// ---------------------------------------------------------------------------
// Edges with a number
// ---------------------------------------------------------------------------

/// Which entries of the adjacency `Edges::read` keeps.
#[derive(Clone, Copy, PartialEq)]
enum Keep {
    /// Every edge once, as `G.edges` lists them (parallel edges one by one).
    Edges,
    /// Every row entry, so an undirected edge twice; the lightest of parallel edges.
    Lightest,
}

/// The edges of a graph with one numeric attribute.
struct Edges<'py> {
    nodes: Vec<Bound<'py, PyAny>>,
    index: Bound<'py, PyDict>,
    /// Node ids are positions in `nodes`.
    ends: Vec<(u32, u32)>,
    /// Edges read up to and including each node's row.
    row_ends: Vec<usize>,
    /// The attribute as the graph holds it, and as f64 (rounded if `Number::exact` is not set).
    raw: Vec<Bound<'py, PyAny>>,
    value: Vec<f64>,
    all_exact: bool,
}

#[derive(Clone, Copy)]
struct Number {
    value: f64,
    /// Python's arithmetic and comparisons with it are those of `value`.
    exact: bool,
}

/// An edge attribute as a number; `InvalidWeightError` if it is NaN, not a number or out of
/// the range of a float. Ints beyond 2**53 are fine here: callers keep them exact.
fn number<'py>(
    raw: &Bound<'py, PyAny>,
    u: &Bound<'py, PyAny>,
    v: &Bound<'py, PyAny>,
) -> PyResult<Number> {
    let py = raw.py();
    let reason = match weight_value(raw) {
        Ok((value, _)) if value.is_nan() => "NaN",
        Ok((value, kind)) => {
            return Ok(Number {
                value,
                exact: kind != Kind::Other,
            })
        }
        Err(reason) if raw.is_exact_instance_of::<PyInt>() => match raw.extract::<f64>() {
            Ok(value) => {
                return Ok(Number {
                    value,
                    exact: false,
                })
            }
            Err(e) if e.is_instance_of::<PyOverflowError>(py) => "out of float64 range",
            Err(_) => reason,
        },
        Err(reason) => reason,
    };
    let reason = PyString::new(py, reason).into_any();
    let args = vec![u.clone(), v.clone(), raw.clone(), reason];
    Err(lg_error(py, "InvalidWeightError", args))
}

impl<'py> Edges<'py> {
    /// `missing`: the value of an edge without the attribute.
    fn read(
        graph: &Bound<'py, PyAny>,
        attr: &Bound<'py, PyAny>,
        missing: &Bound<'py, PyAny>,
        keep: Keep,
    ) -> PyResult<Self> {
        let py = graph.py();
        let directed: bool = graph.call_method0("is_directed")?.extract()?;
        let multigraph: bool = graph.call_method0("is_multigraph")?.extract()?;
        let mut rows = Items::new();
        items_into(&graph.getattr("_adj")?, &mut rows)?;
        let index = PyDict::new(py);
        for (i, (node, _)) in rows.iter().enumerate() {
            index.set_item(node, i)?;
        }
        let mut out = Edges {
            nodes: rows.iter().map(|(node, _)| node.clone()).collect(),
            index,
            ends: Vec::new(),
            row_ends: Vec::with_capacity(rows.len()),
            raw: Vec::new(),
            value: Vec::new(),
            all_exact: true,
        };
        let get = |data: &Bound<'py, PyAny>| -> PyResult<Bound<'py, PyAny>> {
            if data.is_exact_instance_of::<PyDict>() {
                let found = data.cast::<PyDict>()?.get_item(attr)?;
                return Ok(found.unwrap_or_else(|| missing.clone()));
            }
            data.call_method1("get", (attr, missing))
        };
        let (mut nbrs, mut keyed) = (Items::new(), Items::new());
        for (i, (u, nbr_map)) in rows.iter().enumerate() {
            if i % 1024 == 1023 {
                py.check_signals()?;
            }
            items_into(nbr_map, &mut nbrs)?;
            for (v, data) in &nbrs {
                let j: usize = out.index.as_any().get_item(v)?.extract()?;
                if keep == Keep::Edges && !directed && j < i {
                    continue; // listed in row j
                }
                let ends = (u32::try_from(i)?, u32::try_from(j)?);
                if !multigraph {
                    let raw = get(data)?;
                    let x = number(&raw, u, v)?;
                    out.push(ends, raw, x)?;
                    continue;
                }
                items_into(data, &mut keyed)?;
                let mut best: Option<(Bound<'py, PyAny>, Number)> = None;
                for (_, d) in &keyed {
                    let raw = get(d)?;
                    let x = number(&raw, u, v)?;
                    if keep == Keep::Edges {
                        out.push(ends, raw, x)?;
                    } else if match &best {
                        None => true,
                        Some((_, b)) if x.exact && b.exact => x.value < b.value,
                        Some((b_raw, b)) => less(&raw, b_raw, x.value < b.value)?,
                    } {
                        best = Some((raw, x));
                    }
                }
                if let Some((raw, x)) = best {
                    out.push(ends, raw, x)?;
                }
            }
            out.row_ends.push(out.ends.len());
        }
        Ok(out)
    }

    fn push(&mut self, ends: (u32, u32), raw: Bound<'py, PyAny>, x: Number) -> PyResult<()> {
        u32::try_from(self.ends.len() + 1)?; // positions are u32
        self.ends.push(ends);
        self.raw.push(raw);
        self.value.push(x.value);
        self.all_exact &= x.exact;
        Ok(())
    }

    /// Numbers that order the edges as Python orders their attributes: the values, or ranks
    /// if some value is rounded (large ints, `Fraction`, `Decimal`, ...).
    fn sort_keys(&self, py: Python<'py>) -> PyResult<Vec<f64>> {
        if self.all_exact {
            return Ok(self.value.clone());
        }
        let builtins = py.import("builtins")?;
        let raw = PyList::new(py, &self.raw)?;
        let options = PyDict::new(py);
        options.set_item("key", raw.getattr("__getitem__")?)?;
        let positions = builtins.call_method1("range", (self.raw.len(),))?;
        let sorted = match builtins.call_method("sorted", (positions,), Some(&options)) {
            Ok(sorted) => sorted,
            // types that do not compare with each other (Decimal and Fraction)
            Err(e) if e.is_instance_of::<PyTypeError>(py) => return Ok(self.value.clone()),
            Err(e) => return Err(e),
        };
        let mut keys = vec![0.0; self.raw.len()];
        let (mut rank, mut last) = (0.0, None);
        for e in sorted.cast::<PyList>()?.iter() {
            let e: usize = e.extract()?;
            if let Some(last) = last.replace(e) {
                if !self.raw[e].eq(&self.raw[last])? {
                    rank += 1.0;
                }
            }
            keys[e] = rank;
        }
        Ok(keys)
    }
}

/// Python's `a < b`; `rounded` for types that do not compare.
fn less(a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>, rounded: bool) -> PyResult<bool> {
    match a.lt(b) {
        Err(e) if e.is_instance_of::<PyTypeError>(a.py()) => Ok(rounded),
        other => other,
    }
}

// ---------------------------------------------------------------------------
// Spanning trees
// ---------------------------------------------------------------------------

/// `([(u, v, weight)], total weight, number of trees)` for the edges at `taken`.
type Forest<'py> = (Bound<'py, PyList>, f64, usize);

fn forest<'py>(py: Python<'py>, edges: &Edges<'py>, taken: &[u32]) -> PyResult<Forest<'py>> {
    let list = PyList::empty(py);
    let mut total = 0.0;
    for &e in taken {
        let e = e as usize;
        let (u, v) = edges.ends[e];
        let (u, v) = (&edges.nodes[u as usize], &edges.nodes[v as usize]);
        list.append(PyTuple::new(py, [u, v, &edges.raw[e]])?)?;
        total += edges.value[e];
    }
    Ok((list, total, edges.nodes.len() - taken.len()))
}

/// `lg.kruskal_mst`.
#[pyfunction]
fn kruskal<'py>(graph: Bound<'py, PyAny>, weight: Bound<'py, PyAny>) -> PyResult<Forest<'py>> {
    let py = graph.py();
    let one = PyInt::new(py, 1).into_any();
    let edges = Edges::read(&graph, &weight, &one, Keep::Edges)?;
    let keys = edges.sort_keys(py)?;
    let (n, ends) = (edges.nodes.len(), &edges.ends);
    let taken = py.detach(|| mst::kruskal(n, ends, &keys));
    forest(py, &edges, &taken)
}

/// `lg.prim_mst`; `start` None: the first node.
#[pyfunction]
fn prim<'py>(
    graph: Bound<'py, PyAny>,
    start: Option<Bound<'py, PyAny>>,
    weight: Bound<'py, PyAny>,
) -> PyResult<Forest<'py>> {
    let py = graph.py();
    let one = PyInt::new(py, 1).into_any();
    let edges = Edges::read(&graph, &weight, &one, Keep::Lightest)?;
    let keys = edges.sort_keys(py)?;
    let start: u32 = match start {
        Some(node) => edges.index.as_any().get_item(node)?.extract()?,
        None => 0,
    };
    let (row_ends, ends) = (&edges.row_ends, &edges.ends);
    let taken = py.detach(|| {
        let heads: Vec<u32> = ends.iter().map(|e| e.1).collect();
        mst::prim(row_ends, &heads, &keys, start)
    });
    forest(py, &edges, &taken)
}

// ---------------------------------------------------------------------------
// Maximum flow
// ---------------------------------------------------------------------------

/// Amounts Python gets back as an int or a float.
trait ToPython: Amount + Send + Sync {
    fn to_int<'py>(self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>>;

    fn to_python<'py>(self, py: Python<'py>, int: bool) -> PyResult<Bound<'py, PyAny>> {
        if int && !self.unlimited() {
            self.to_int(py)
        } else {
            Ok(PyFloat::new(py, self.as_f64()).into_any())
        }
    }
}

impl ToPython for f64 {
    fn to_int<'py>(self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        (self as i64)
            .into_pyobject(py)
            .map_or_else(|e| match e {}, |x| Ok(x.into_any()))
    }
}

impl ToPython for i128 {
    /// An int also where the float would be rounded.
    fn to_python<'py>(self, py: Python<'py>, int: bool) -> PyResult<Bound<'py, PyAny>> {
        if !self.unlimited() && (int || self.as_f64() as i128 != self) {
            self.to_int(py)
        } else {
            Ok(PyFloat::new(py, self.as_f64()).into_any())
        }
    }

    fn to_int<'py>(self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        self.into_pyobject(py)
            .map_or_else(|e| match e {}, |x| Ok(x.into_any()))
    }
}

/// `(flow value, {u: {v: flow}})`.
type Flow<'py> = (f64, Bound<'py, PyDict>);

/// `lg.max_flow`. `residual`: an `nx.DiGraph` with the graph's nodes and no edges; gets the
/// residual network, each edge with its `capacity` left and the `flow` pushed along it.
#[pyfunction]
fn max_flow<'py>(
    graph: Bound<'py, PyAny>,
    source: Bound<'py, PyAny>,
    sink: Bound<'py, PyAny>,
    capacity: Bound<'py, PyAny>,
    residual: Bound<'py, PyAny>,
) -> PyResult<Flow<'py>> {
    const LARGE: f64 = (1u128 << 96) as f64; // i128 sums of fewer than 2**31 stay in range
    let both_ways = !graph.call_method0("is_directed")?.extract::<bool>()?;
    let unlimited = PyFloat::new(graph.py(), f64::INFINITY).into_any();
    let edges = Edges::read(&graph, &capacity, &unlimited, Keep::Edges)?;
    let id = |node| edges.index.as_any().get_item(node)?.extract::<u32>();
    let ends = (id(source)?, id(sink)?);
    // an unlimited edge does not turn the flow of int capacities into floats
    let capacities = || edges.raw.iter().zip(edges.value.iter().copied());
    let unlimited = |x: f64| x == f64::INFINITY;
    if capacities().all(|(raw, x)| unlimited(x) || raw.is_instance_of::<PyInt>() && x.abs() < LARGE)
    {
        let exact = capacities().map(|(raw, x)| match unlimited(x) {
            true => Ok((i128::UNLIMITED, true)),
            false => Ok((raw.extract()?, true)),
        });
        let exact = exact.collect::<PyResult<Vec<(i128, bool)>>>()?;
        return solve_flow(&edges, &exact, both_ways, ends, &residual);
    }
    // ints beyond 2**53 come back as floats here
    let small_int = |raw| matches!(weight_value(raw), Ok((_, Kind::Int | Kind::Bool)));
    let rounded = capacities().map(|(raw, x)| (x, unlimited(x) || small_int(raw)));
    let rounded: Vec<(f64, bool)> = rounded.collect();
    solve_flow(&edges, &rounded, both_ways, ends, &residual)
}

fn solve_flow<'py, A: ToPython>(
    edges: &Edges<'py>,
    capacities: &[(A, bool)],
    both_ways: bool,
    (s, t): (u32, u32),
    residual: &Bound<'py, PyAny>,
) -> PyResult<Flow<'py>> {
    let py = residual.py();
    let (n, ends) = (edges.nodes.len(), &edges.ends);
    let (value, net) = py.detach(|| {
        let mut net = Network::new(n);
        for (e, (&uv, &(cap, int))) in ends.iter().zip(capacities).enumerate() {
            net.add_edge(e as u32, uv, cap, int, both_ways);
        }
        let mut checked = Instant::now();
        let value = net.run(s, t, || {
            if checked.elapsed() >= Duration::from_millis(50) {
                Python::attach(|py| py.check_signals())?;
                checked = Instant::now();
            }
            Ok::<(), PyErr>(())
        })?;
        Ok::<_, PyErr>((value, net))
    })?;

    let node = |v: u32| &edges.nodes[v as usize];
    let rows_of = |name: &str| -> PyResult<Vec<Bound<'py, PyAny>>> {
        let adj = residual.getattr(name)?;
        edges.nodes.iter().map(|v| adj.get_item(v)).collect()
    };
    let (succ, pred) = (rows_of("_adj")?, rows_of("_pred")?);
    let (capacity_key, flow_key) = (
        PyString::intern(py, "capacity"),
        PyString::intern(py, "flow"),
    );
    for a in &net.arcs {
        let data = PyDict::new(py);
        if a.edge == NONE {
            data.set_item(&capacity_key, a.left.to_python(py, a.int)?)?;
        } else {
            data.set_item(&capacity_key, &edges.raw[a.edge as usize])?;
        }
        data.set_item(&flow_key, a.pushed.as_f64())?;
        succ[a.from as usize].set_item(node(a.to), &data)?;
        pred[a.to as usize].set_item(node(a.from), &data)?;
    }

    let flows = PyDict::new(py);
    let rows: Vec<_> = edges.nodes.iter().map(|_| PyDict::new(py)).collect();
    for (v, row) in edges.nodes.iter().zip(&rows) {
        flows.set_item(v, row)?;
    }
    for (&(u, v), &(cap, _)) in ends.iter().zip(capacities) {
        let (x, int) = net.flow(u, v, cap);
        rows[u as usize].set_item(node(v), x.to_python(py, int)?)?;
        if both_ways && u != v {
            let (x, int) = net.flow(v, u, cap);
            rows[v as usize].set_item(node(u), x.to_python(py, int)?)?;
        }
    }
    Ok((value.as_f64(), flows))
}

pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(bfs, m)?)?;
    m.add_function(wrap_pyfunction!(bfs_path, m)?)?;
    m.add_function(wrap_pyfunction!(dfs, m)?)?;
    m.add_function(wrap_pyfunction!(dfs_path, m)?)?;
    m.add_function(wrap_pyfunction!(find_cycle, m)?)?;
    m.add_function(wrap_pyfunction!(tarjan_scc, m)?)?;
    m.add_function(wrap_pyfunction!(topological_sort, m)?)?;
    m.add_function(wrap_pyfunction!(kruskal, m)?)?;
    m.add_function(wrap_pyfunction!(prim, m)?)?;
    m.add_function(wrap_pyfunction!(max_flow, m)?)?;
    Ok(())
}
