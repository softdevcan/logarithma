//! PROTOTYPE — throwaway spike: is a Rust SSSP core worth it for logarithma?
//!
//! Kernels work on CSR arrays (indptr, indices, weights). Two ways in:
//!   * numpy CSR built in Python (`dijkstra`, `dijkstra_multi`)
//!   * `csr_from_nx`: walk a NetworkX `G._adj` dict-of-dicts from Rust
//! and one way out for NetworkX-compatible results: `dist_to_dict`.

use std::cmp::Reverse;
use std::collections::BinaryHeap;

use numpy::{IntoPyArray, PyArray1, PyReadonlyArray1};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use rayon::prelude::*;

/// Binary-heap Dijkstra. Non-negative f64 order == u64 bit-pattern order.
fn kernel(indptr: &[i64], indices: &[i64], w: &[f64], src: usize) -> Vec<f64> {
    let n = indptr.len() - 1;
    let mut dist = vec![f64::INFINITY; n];
    let mut heap = BinaryHeap::with_capacity(n);
    dist[src] = 0.0;
    heap.push(Reverse((0u64, src as u32)));
    while let Some(Reverse((db, u))) = heap.pop() {
        let d = f64::from_bits(db);
        let u = u as usize;
        if d > dist[u] {
            continue;
        }
        for e in indptr[u] as usize..indptr[u + 1] as usize {
            let v = indices[e] as usize;
            let nd = d + w[e];
            if nd < dist[v] {
                dist[v] = nd;
                heap.push(Reverse((nd.to_bits(), v as u32)));
            }
        }
    }
    dist
}

#[pyfunction]
fn dijkstra<'py>(
    py: Python<'py>,
    indptr: PyReadonlyArray1<'py, i64>,
    indices: PyReadonlyArray1<'py, i64>,
    weights: PyReadonlyArray1<'py, f64>,
    source: usize,
) -> PyResult<Bound<'py, PyArray1<f64>>> {
    let (p, i, w) = (indptr.as_slice()?, indices.as_slice()?, weights.as_slice()?);
    let dist = py.detach(|| kernel(p, i, w, source));
    Ok(dist.into_pyarray(py))
}

/// Many sources in parallel (rayon). Returns a flat k*n array.
#[pyfunction]
fn dijkstra_multi<'py>(
    py: Python<'py>,
    indptr: PyReadonlyArray1<'py, i64>,
    indices: PyReadonlyArray1<'py, i64>,
    weights: PyReadonlyArray1<'py, f64>,
    sources: Vec<usize>,
) -> PyResult<Bound<'py, PyArray1<f64>>> {
    let (p, i, w) = (indptr.as_slice()?, indices.as_slice()?, weights.as_slice()?);
    let flat: Vec<f64> = py.detach(|| {
        sources
            .par_iter()
            .map(|&s| kernel(p, i, w, s))
            .collect::<Vec<_>>()
            .concat()
    });
    Ok(flat.into_pyarray(py))
}

/// Walk NetworkX's adjacency (G._adj) from Rust -> (nodes, indptr, indices, weights).
#[pyfunction]
fn csr_from_nx<'py>(
    py: Python<'py>,
    adj: &Bound<'py, PyDict>,
    weight: &str,
    default: f64,
) -> PyResult<(
    Bound<'py, PyList>,
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<f64>>,
)> {
    let index = PyDict::new(py);
    let nodes = PyList::empty(py);
    for (i, (node, _)) in adj.iter().enumerate() {
        index.set_item(&node, i)?;
        nodes.append(&node)?;
    }
    let mut indptr = Vec::with_capacity(adj.len() + 1);
    let mut indices = Vec::new();
    let mut ws = Vec::new();
    indptr.push(0i64);
    for (_, nbrs) in adj.iter() {
        let nbrs = nbrs.cast::<PyDict>()?;
        for (v, data) in nbrs.iter() {
            let vi: i64 = index.get_item(&v)?.unwrap().extract()?;
            let data = data.cast::<PyDict>()?;
            let w = match data.get_item(weight)? {
                Some(x) => x.extract::<f64>()?,
                None => default,
            };
            indices.push(vi);
            ws.push(w);
        }
        indptr.push(indices.len() as i64);
    }
    Ok((nodes, indptr.into_pyarray(py), indices.into_pyarray(py), ws.into_pyarray(py)))
}

/// NetworkX-compatible result: {node: dist} for reachable nodes only.
#[pyfunction]
fn dist_to_dict<'py>(
    py: Python<'py>,
    nodes: &Bound<'py, PyList>,
    dist: PyReadonlyArray1<'py, f64>,
) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    for (i, &d) in dist.as_slice()?.iter().enumerate() {
        if d.is_finite() {
            out.set_item(nodes.get_item(i)?, d)?;
        }
    }
    Ok(out)
}

#[pymodule]
fn lg_spike(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(dijkstra, m)?)?;
    m.add_function(wrap_pyfunction!(dijkstra_multi, m)?)?;
    m.add_function(wrap_pyfunction!(csr_from_nx, m)?)?;
    m.add_function(wrap_pyfunction!(dist_to_dict, m)?)?;
    Ok(())
}
