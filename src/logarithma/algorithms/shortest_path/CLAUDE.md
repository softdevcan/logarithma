# shortest_path/ — Breaking-the-Sorting-Barrier notları

Makale: Duan, Mao, Mao, Shu, Yin (2025), arXiv:2504.17033v2. PDF ve planlar yerel `docs/` altında
(git dışı): `Breaking the Sorting Barrier ... .pdf`, `breaking_barrier_implementation_plan.md`,
`breaking_barrier_walkthrough.md` (n=8 elle çalıştırma). 2026 devamı: `duan2026_faster_sssp_analysis.md`.

## Durum (ölçüldü 2026-12-08)
- **Doğruluk: hatalı.** Rastgele grafların ~%0.1–0.3'ünde her ailede (pozitif ağırlık dahil) yanlış
  mesafe / eksik erişilebilir düğüm; saf Python ve Cython aynı. Minimal karşı örnek (9 düğüm, 14 kenar):
  `tests/unit/test_known_bugs.py::test_breaking_barrier_positive_weights_counterexample`.
  Mevcut 63 unit testi bunu yakalamaz — doğrulama oracle ile: `tests/oracle.py breaking_barrier_sssp --seeds 1000`.
- **Performans: makale karmaşıklığında değil.** `scripts/dev/bench.py` eğimi ≈1.65 (Dijkstra ≈1.03);
  n=8000'de NetworkX Dijkstra'dan ~690x (saf) / ~465x (Cython) yavaş. Profil: `_bmssp_int` içindeki
  W-sweep heap'i her özyineleme seviyesinde bölgeyi yeniden Dijkstra'lıyor (n'=40k'da 8.3M relax).
  Ölçüm: `tests/benchmarks/results/2026-12-08_dijkstra+breaking_barrier_sssp.json`.
- Undirected girdi `AttributeError` fırlatır (known bug).

## Makaleden sapmalar (bilinçli ya da değil)
- BMSSP sonundaki **W-sweep propagation** makalede yok; doğruluğu yamamak için eklendi ve
  karmaşıklığı bozuyor. Kaldırmak/daraltmak = asıl düzeltme adayı.
- `_compute_params`: k, t için doğal log, l için log2 — makale tek taban kullanır.
- Çağrı yığını: `_bmssp_int` özyinelemeli (derinlik l ≈ log n / t, küçük).

## İkiz dosyalar (Cython)
| Saf Python | Cython | Derli |
|---|---|---|
| `breaking_barrier.py` (`_find_pivots_int`, `_base_case_int`, `_bmssp_int`, `_should_relax_int`) | `breaking_barrier_core.pyx` (`bmssp_run`) | `breaking_barrier_core.cp313-*.pyd` |
| `block_heap.py` (`BlockHeap`) | `block_heap.pyx` | `block_heap_cy.cp313-*.pyd` |

- `.pyd` yalnız CPython 3.13'te yüklenir; `venv` 3.12 → saf Python yolu. İki yolu da sına:
  `venv/Scripts/python.exe ...` ve `python ...` (3.13, `PYTHONPATH=src`).
- Bir algoritma adımı değişirse ikisine de uygula, sonra `python setup_ext.py build_ext --inplace`
  (Windows'ta MSVC `cl.exe` gerekir). `scripts/dev/check.py` eski `.pyd`'yi `cython` kapısında yakalar.
- `.c` dosyaları Cython çıktısı: hook düzenlemeyi reddeder; okumak yerine `.pyx`'i oku.

## Değişiklik sonrası
Oracle (`/oracle`) → bench (`/performans-olc`) → `hakem-makale` (opus). README/index.html'deki
"breaks the sorting barrier" ve hız iddiaları bu ölçümlerle sınırlanmadan güncellenmez.
