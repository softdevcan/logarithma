# algorithms/ — algoritma kodu kuralları

Yeni algoritma/fonksiyon eklemenin sırası: `/algoritma-ekle` skill'i. Bu dosya kuralları tutar.

## Hata sözleşmesi
- Tüm hatalar `exceptions.py`'den. Fonksiyon başı: `validate_graph(G, "<ad>")` → `validate_source` →
  `validate_target` (target varsa) → `validate_undirected` (yalnız undirected algoritmalarda);
  kenar döngüsünde `validate_weight`. Karşılanmayan durum → `exceptions.py`'ye yeni `GraphError`
  alt sınıfı + üç `__init__` export'u. (Hook yeni çıplak `raise ValueError/TypeError`'ı reddeder.)
- Docstring `Raises:` gerçekte fırlatılan sınıf adlarını yazar.
- Desteklenmeyen girdi (ör. DiGraph-özel algoritmaya undirected, MultiGraph) açık bir `GraphError`
  fırlatır; `AttributeError`/sessiz yanlış sonuç sızdırmaz.

## Uygulama kalıpları (bilinen hata sınıflarından çıkarıldı)
- Opsiyonel düğüm parametresi: `if target is not None:` — düğüm `0` geçerli bir düğümdür.
- Heap girdisi `(öncelik, sayaç, düğüm)`: eşit öncelikte düğümleri karşılaştırmamak için artan
  sayaç (`astar.py`, `bidirectional_dijkstra.py` doğru örnek; `dijkstra.py` henüz değil).
- Ağırlık: `G[u][v].get('weight', 1)`. MultiGraph'ta bu anahtar sözlüğüdür → ya reddet ya min ağırlığı al.
- NetworkX `weight=` parametresini yalnız `kruskal_mst`/`prim_mst` destekliyor; yeni fonksiyonlarda
  `weight: str = 'weight'` ekle.

## Dönüş sözleşmeleri (mevcut durum; yeni fonksiyon kardeşini izler)
| Fonksiyon(lar) | Dönüş | Erişilemeyen |
|---|---|---|
| `dijkstra` | `{node: dist}` tüm düğümler | `inf` |
| `breaking_barrier_sssp`, `bfs` | `{node: dist}` | **anahtar yok** (tutarsız) |
| `dijkstra_with_path`, `bfs_path` | `{'distances', 'paths'}` | `inf` / `[]` |
| `bellman_ford` | `{'distances', 'predecessors'}` | `inf` / `None` |
| `astar`, `bidirectional_dijkstra`, `bellman_ford_path` | `{'distance', 'path'}` (+ `astar_with_stats`: `nodes_expanded`, `nodes_generated`) | `inf`, `[]` |
| `floyd_warshall`, `johnson` | `{'distances': {u: {v: d}}, 'predecessors'}` | `inf` |
| `floyd_warshall_path`, `johnson_path` | `list` (dict değil — tutarsız) | `[]` |
| `dfs` / `dfs_path` / `detect_cycle` | `list` / `list or None` / `(bool, cycle or None)` | — |
| `kruskal_mst`, `prim_mst` | `{'mst_edges', 'total_weight', 'num_components'}` (orman) | — |
| `max_flow` | `{'flow_value', 'flow_dict', 'residual_graph'}` | — |
| `tarjan_scc` / `topological_sort` | `List[List]` / `List` | — |

Tutarsızlıkları düzeltmek kırıcı değişikliktir: CHANGELOG "Breaking" + minor sürüm.

## Doğrulama
- Her kaydetmede hook: ilgili `tests/unit/test_<modul>.py` + oracle alt kümesi + `test_known_bugs.py`.
- Oracle'da karşılığı olan her algoritma `tests/oracle.py::CHECKS`'te; yeni algoritma da girer.
- Shortest-path / breaking-barrier ayrıntıları: `shortest_path/CLAUDE.md`.
