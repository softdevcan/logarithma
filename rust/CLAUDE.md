# rust/ — Rust çekirdek (`logarithma._core`)

Crate `logarithma-core`, Python'dan `logarithma._core` olarak yüklenir (maturin, PyO3 0.30,
`abi3-py312` → platform başına tek wheel). Mimari ve faz planı: `docs/v0.8_rust_backend_plan.md`.

## Modüller
| Dosya | İçerik | PyO3? |
|---|---|---|
| `src/graph.rs` | `CsrGraph` (u32 düğüm kimliği, satır içi sıra = ekleme sırası), `CsrBuilder` | hayır |
| `src/sssp.rs` | Dijkstra ailesi (`dijkstra_in`, `bidirectional_in`, `dijkstra_many`); NetworkX'i adım adım taklit eder; `Scratch` = epoch damgalı yeniden kullanılan durum (sorgu maliyeti O(ulaşılan)) | hayır |
| `src/bfs.rs` | Ağırlıksız aile (`bfs_in`, `bfs_many`, `predecessor_in`, `bidirectional_in`); NetworkX `unweighted.py`'yi adım adım taklit eder, ağırlıkları yok sayar; `Scratch`'te `dist` = seviye | hayır |
| `src/centrality.rs` | Betweenness/closeness (`single_source_basic`, `dependency`, `betweenness`, `closeness`, `py_fsum_like`); NetworkX'le bit düzeyinde aynı: kaynaklar paralel, toplama kaynak sırasıyla; katkı pop anındaki delta (sıfır ağırlıklı döngüler); closeness CPython `sum()` (Neumaier) | hayır |
| `src/fw.rs` | Floyd-Warshall (`Fw`): yoğun n×n mesafe/öncül, adım içinde satırlar paralel (256 düğümden itibaren), köşegen negatife düşünce durur; `pred` anahtar sırası; `edge_order` = NetworkX < 3.7. `lg.floyd_warshall`: `from_arcs` (ağırlıkları Python kabuğu `float()` ile okur), negatif döngüde `sequential_step` eski Python döngüsünü bitirir → aynı `NegativeCycleError.source` | hayır |
| `src/astar.rs` | A* (`astar_in`): NetworkX `astar_path` döngüsü; heuristic closure, üretilemeyen değerde `Unsupported` → backend NetworkX'e devreder ve yapılmış çağrıları `_replay` ile oynatır | hayır |
| `src/distance.rs` | `Distance` trait'i (f64 ya da `Wide`): `Wide` = üssü geniş f64, sınır içindeki toplamlar bit düzeyinde f64 ile aynı; `bf_passes.rs` ve `johnson.rs` taşmada kullanır | hayır |
| `src/bf_passes.rs` | `lg.bellman_ford*` (`Passes`): ders kitabı geçişleri, düz kenar listesi `G.edges` sırasında (eşit yolda öncülü ve bulunan döngüyü bu sıra belirler; CSR'a çevirme). Toplam float64 sınırını aşarsa (`overflowed`) `Wide` mesafelerle yeniden çözer; ağırlıkları ölçekleme (küçükler kaybolur). Backend'in kuyruklu sürümü `bf.rs` | hayır |
| `src/johnson.rs` | `lg.johnson*` (`Potentials`, `Reweighted`): eski Python döngüsünün adımları (düğüm sırasında Bellman-Ford geçişleri, kaynak başına Dijkstra, kaynaklar paralel); negatif döngüde aynı düğüm ve döngü. Ağırlıklar toplamı taşırabilecek kadar büyükse (`may_overflow`, baştan tek tarama) aynı adımlar `Wide` ile koşar. Backend `johnson`'ı bunu kullanmaz (`bf.rs`) | hayır |
| `src/lazy_astar.rs` | `lg.astar*` (`search`): CSR yok, `Space` trait'iyle yalnız açılan düğümlerin satırı canlı NetworkX grafından okunur; daha ucuz yol bulunan düğüm yeniden açılır (tutarsız heuristic), her kuyruk girdisi kendi yolunu tutar; `Heap` = CPython `heapq` (NaN önceliklerde de aynı sıra) | hayır |
| `src/lazy_bidirectional.rs` | NetworkX grafında `lg.bidirectional_dijkstra` (`search`): `sssp::bidirectional_in` ile aynı döngü (testi eşitliği denetler; birini değiştiren ötekini de değiştirir), satırlar `Rows` trait'iyle okundukça gelir. `lg.Graph` ve backend `sssp.rs`'i kullanır | hayır |
| `src/traversal.rs` | `lg.bfs_path/dfs*/detect_cycle/tarjan_scc/topological_sort`: CSR yok, `Rows` trait'iyle her düğümün satırı gerektiğinde bir kez okunur; özyineleme yok (`Path` = açık yığın). `lg.bfs`'in döngüsü hız için `py_live.rs`'te (sonuç sözlüğü = görülenler kümesi); biri değişince öteki de | hayır |
| `src/mst.rs` | Kruskal, Prim; anahtar = ağırlık, f64'e tam sığmayan ağırlıkta Python sıralamasından sıra numarası | hayır |
| `src/flow.rs` | Edmonds-Karp (`Network`): kapasiteler hepsi int ise `i128`, yoksa `f64`; `int`/`edge` alanları Python sürümünün sayı tiplerini korur | hayır |
| `src/breaking_barrier.rs` | `lg.breaking_barrier_sssp`: makale Alg. 1–3 + sabit dereceli dönüşüm; `Stats` sayaçları her koşuda döner | hayır |
| `src/py_live.rs` | `traversal`/`mst`/`flow` sınırı: canlı NetworkX grafı okuma (`NxRows`, `Edges`) | evet |
| `src/py.rs` | `CsrGraph` pyclass (`from_networkx`, `G._adj`/`_pred` yürüyüşü, `ensure_pred`, `reverse_arcs`, `dijkstra`/`bidirectional`/`dijkstra_many`, `bfs`/`bfs_many`/`bfs_predecessor`/`bfs_bidirectional`, scratch havuzu), `FloydWarshall` pyclass (`lg.floyd_warshall*`), `Johnson` pyclass (`lg.johnson*`), `BellmanFord` pyclass (`lg.bellman_ford*`), `LiveGraph` (canlı NetworkX satırları), `lazy_astar`/`NxSpace` (`lg.astar*`), `lazy_bidirectional`/`NxRows`, `lg_error`, `ping`. Ters yön: `pred` (NetworkX `_pred` sırası) varsa o, yoksa `transposed` | evet |

Python tarafı: `src/logarithma/graph.py` (`lg.Graph` sarmalayıcı). Ağırlık kuralı NetworkX ile aynı:
`data.get(weight, 1)`, multigraph'ta paralel kenarların minimumu, NaN/sayı-olmayan → `InvalidWeightError`.
Komşu sırası `G.adj` sırası — eşit uzunluklu yollarda NetworkX'in seçimini tekrar üretmek için şart; bozma.
NetworkX'le tam eşitlik (sıra, eşit-yol seçimi, hatalar) sözleşmedir: kernel değişince oracle + NetworkX'in kendi
testleri (`check.py` `nx-backend` kapısı) koşar. NetworkX backend'i: `src/logarithma/nx_backend.py`; meta veri
`src/_logarithma_nx/` (import etmez — NetworkX onu `import networkx` sırasında çağırır).

## Sınır kuralı
- Algoritma modülleri PyO3 bilmez: düz Rust, `cargo test` ile test edilir.
- Python'a dokunan her şey `src/py.rs` ve `src/py_live.rs`'te: dönüşüm, `py.detach(...)` ile GIL bırakma, hata eşleme.
- İnceleme: `rust/` değişikliğinde `hakem-rust` (+ algoritma ise `hakem-dogruluk`) paralel.
- Rust tarafında panic Python'a sızmaz: girdi doğrulaması Python kabuğunda (`exceptions.py` validator'ları)
  ya da `py.rs`'te `PyResult` hatası olarak; hata sınıfı `logarithma.algorithms.exceptions`'tan.
- Public Python API'si `src/logarithma/`'da kalır; `_core` alt çizgili ve iç kullanım içindir.

## Derleme
- `venv/Scripts/maturin develop --release` — kaynak değişince şart; yoksa Python ESKİ `_core`'u yükler.
  `scripts/dev/check.py` `rust` kapısı eski derlemeyi, `ping()`'i ve sürüm eşitliğini denetler.
- Hook: `.rs`/`Cargo.toml` kaydında `cargo check`; hata Claude'a geri döner. Derli `_core.pyd/.so`
  ve `rust/target/` düzenlenemez.
- `cargo test`/`clippy` PyO3 için Python ister: check.py `PYO3_PYTHON`'u venv'e ayarlar; elle koşarken
  `PYO3_PYTHON=venv/Scripts/python.exe cargo test` (rust/ içinde).
- Windows: VS Build Tools 2026 (MSVC) kurulu; rustc linker'ı kendisi bulur.
- Sürüm: `Cargo.toml` `version` = `pyproject.toml` `version` (check.py `version` kapısı).

## Wheel'ler ve yayın
`.github/workflows/python-publish.yml` (maturin-action): GitHub release → Linux x86_64/aarch64
(manylinux + musllinux), Windows x64, macOS x86_64/arm64 + sdist → kurulu wheel'le smoke test →
PyPI (trusted publishing; dosya adını değiştirme, PyPI kaydı ona bağlı). `workflow_dispatch` = yalnız
build + smoke. Free-threaded (3.14t) wheel yok: önce `#[pymodule(gil_used = false)]` güvenliği gerekir.
