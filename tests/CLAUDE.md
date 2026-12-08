# tests/ — test katmanları

| Katman | Komut | Ne zaman |
|---|---|---|
| Unit | `venv/Scripts/python.exe -m pytest tests/unit -q` (~7 s) | her değişiklik (hook ilgili alt kümeyi otomatik koşar) |
| Oracle (NetworkX'e karşı) | `venv/Scripts/python.exe -X utf8 tests/oracle.py [check] [--seeds N] [--shrink]` | algoritma değişince derin tarama, hata küçültme |
| NetworkX backend | `tests/unit/test_nx_backend.py` (sözleşme: NetworkX ile aynı değer/yol/hata, devretme yolları) + `check.py` `nx-backend` kapısı (NetworkX'in kendi `shortest_paths` testleri backend'e karşı) | backend ya da Dijkstra kernel'i değişince |
| Bilinen hatalar | `tests/unit/test_known_bugs.py` (strict xfail) | hata düzeltildiğinde XPASS → kırmızı → işareti sil |
| Kapı | `venv/Scripts/python.exe -X utf8 scripts/dev/check.py [--fast]` (Rust: fmt, clippy, `cargo test`, eski derleme) | commit/PR öncesi |
| Benchmark | `venv/Scripts/python.exe -X utf8 scripts/dev/bench.py ... --save` | performans iddiası, optimizasyon |
| Integration (viz) | `pytest tests/integration` | matplotlib kurulu ortamda |

- `test_oracle.py` aile başına 30 seed koşar; daha derin: `ORACLE_SEEDS=500 pytest tests/unit/test_oracle.py`.
- Oracle'a yeni aile/check eklemek: `tests/oracle.py` (`make_graph`, `FAMILIES`, `CHECKS`).
  Bir hata sınıfı mevcut ailelerin dışında kaldıysa önce aile ekle.
- Hata akışı: `/oracle` skill'i (yakala → küçült → sabitle → düzelt → doğrula).
- `tests/benchmarks/benchmark_*.py` eski betikler; yeni ölçüm `scripts/dev/bench.py`, sonuçlar
  `tests/benchmarks/results/*.json`.
