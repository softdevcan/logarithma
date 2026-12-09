# shortest_path/ — Breaking-the-Sorting-Barrier notları

Makale: Duan, Mao, Mao, Shu, Yin (2025), arXiv:2504.17033v2. PDF ve planlar yerel `docs/` altında
(git dışı): `Breaking the Sorting Barrier ... .pdf`, `breaking_barrier_implementation_plan.md`,
`breaking_barrier_walkthrough.md` (n=8 elle çalıştırma). 2026 devamı: `duan2026_faster_sssp_analysis.md`.

## Durum (ölçüldü 2026-12-08)
- **Doğruluk: hatalı.** Rastgele grafların ~%0.1–0.3'ünde her ailede (pozitif ağırlık dahil) yanlış
  mesafe / eksik erişilebilir düğüm (v0.6'da saf Python ve Cython yolları aynı hatayı verdi). Minimal karşı örnek (9 düğüm, 14 kenar):
  `tests/unit/test_known_bugs.py::test_breaking_barrier_positive_weights_counterexample`.
  Mevcut 63 unit testi bunu yakalamaz — doğrulama oracle ile: `tests/oracle.py breaking_barrier_sssp --seeds 1000`.
- **Performans: makale karmaşıklığında değil.** `scripts/dev/bench.py` eğimi ≈1.65 (Dijkstra ≈1.03);
  n=8000'de NetworkX Dijkstra'dan ~690x (saf) / ~465x (Cython) yavaş. Profil: `_bmssp_int` içindeki
  W-sweep heap'i her özyineleme seviyesinde bölgeyi yeniden Dijkstra'lıyor (n'=40k'da 8.3M relax).
  Ölçüm: `tests/benchmarks/results/2026-12-08_dijkstra+breaking_barrier_sssp.json`.
- Undirected girdi `DirectedGraphRequiredError` (2026-12-09 düzeltildi). MultiDiGraph: dönüşüm en hafif paralel
  kenarı alır. Makale sürümleri ve olası sapma listesi: `docs/breaking_barrier_research_2026-12.md` (§7).

## Makaleden sapmalar (bilinçli ya da değil)
- BMSSP sonundaki **W-sweep propagation** makalede yok; doğruluğu yamamak için eklendi ve
  karmaşıklığı bozuyor. Kaldırmak/daraltmak = asıl düzeltme adayı.
- `_compute_params`: k, t için doğal log, l için log2 — makale tek taban kullanır.
- Çağrı yığını: `_bmssp_int` özyinelemeli (derinlik l ≈ log n / t, küçük).

## Cython (kaldırıldı, v0.7)
v0.6'daki Cython ikizleri (`*.pyx`) silindi; algoritma saf Python. Rust yeniden yazımı v0.8+ —
`rust/CLAUDE.md`. Yukarıdaki "~465x (Cython)" ölçümü tarihsel.

## Değişiklik sonrası
Oracle (`/oracle`) → bench (`/performans-olc`) → `hakem-makale` (opus). README/index.html'deki
"breaks the sorting barrier" ve hız iddiaları bu ölçümlerle sınırlanmadan güncellenmez.
