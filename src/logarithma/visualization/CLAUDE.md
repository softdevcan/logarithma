# visualization/ — görselleştirme kuralları

- `matplotlib`/`plotly` opsiyonel (`pip install logarithma[viz]`). Modül seviyesinde `try: import ...`
  + her public fonksiyonun başında `_check_matplotlib('<ad>')` (bkz. `mst_viz.py`). Import'ta asla çökme.
- Testler `matplotlib.use('Agg')` ile; açılan figürleri `plt.close('all')` ile kapat.
- `mst_viz.py`, `flow_viz.py`, `graph_properties_viz.py`'nin unit testi yok (açık iş).
- Algoritma sonucunu yeniden hesaplamak yerine algoritmanın dönüş sözlüğünü al
  (sözleşmeler: `../algorithms/CLAUDE.md`).

## Renk paleti (tüm fonksiyonlarda tek kaynak — yeni fonksiyon bunu kullanır)
| Anlam | Renk |
|---|---|
| Path / MST kenarı / Source | `#2ecc71` yeşil |
| Target / Sink | `#e67e22` turuncu |
| Expanded / visited | `#3498db` mavi |
| Unexplored / non-MST | `#bdc3c7` gri |
| Saturated / negatif / döngü | `#e74c3c` kırmızı |
| Negatif kenar (koyu) | `#c0392b` |
| Buluşma noktası | `#f1c40f` sarı |

## Fonksiyon → dosya
Liste `__init__.py`'de; dosya başına: `graph_plotter` (genel 5), `algorithm_viz` (performans 5),
`shortest_path_viz` (A*, BF, negatif döngü, BiDijkstra, karşılaştırma, breaking-barrier),
`traversal_viz` (`plot_dfs_tree`: tree/back/cross kenar sınıfları), `mst_viz` (3), `flow_viz` (2),
`graph_properties_viz` (`plot_scc`, `plot_topological_order`).
