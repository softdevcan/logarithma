---
name: performans-olc
description: logarithma algoritmalarının hızını ve ampirik karmaşıklık üssünü NetworkX'e karşı ölçer, profil çıkarır ve sonucu JSON olarak arşivler. Optimizasyon (saf Python ya da Cython) yapılırken, performans gerilemesi şüphesinde veya README/index.html'e hız/karmaşıklık iddiası yazılmadan önce kullan.
---

# Performans ölç

Kural: ölçülmemiş hız iddiası yazılmaz. Her iddia `tests/benchmarks/results/*.json`'a bağlanır.

## 1. Taban çizgisi (değişiklikten ÖNCE)
```
venv/Scripts/python.exe -X utf8 scripts/dev/bench.py <algo...> --sizes 1000 2000 4000 8000 --save
```
`slope` = time ~ n^b üssü (m = degree·n). O(m log n) ≈ 1.0–1.1; ~2 karesel.
Cython yolu için derli `.pyd`'nin ABI'sine uyan Python'u kullan (`python -c "import sys; print(sys.version)"`
ile `src/logarithma/algorithms/shortest_path/*.pyd` adındaki `cpXY`'yi eşleştir); çıktıdaki `cython=` alanını raporla.
Bitti: JSON kaydedildi, slope ve "x nx" oranları not edildi.

## 2. Profil
```
venv/Scripts/python.exe -X utf8 -c "import cProfile,pstats,random,networkx as nx,logarithma as lg; g=nx.gnm_random_graph(4000,16000,seed=1,directed=True); [g[u][v].__setitem__('weight',random.random()) for u,v in g.edges()]; cProfile.run('lg.<algo>(g,0)','prof.out'); pstats.Stats('prof.out').sort_stats('tottime').print_stats(12)"
```
`prof.out`'u scratchpad'e yaz. Çağrı SAYILARINA bak (ör. relax sayısı / m): n ile oranı büyüyorsa sorun algoritmik, sabit çarpan değil.
Bitti: en pahalı 3 fonksiyon ve çağrı sayısı/m oranı biliniyor.

## 3. Değiştir, doğrula, tekrar ölç
- Değişiklikten sonra önce doğruluk: `venv/Scripts/python.exe -X utf8 tests/oracle.py <check> --seeds 500`.
- Aynı `--sizes` ve `--degree` ile tekrar ölç, `--save`.
Bitti: oracle temiz; önce/sonra tablosu (n, süre, x nx, slope) hazır.

## 4. Raporla
Kullanıcıya önce/sonra tablosu + JSON yolları. README/index.html'e iddia yazılacaksa sayıyı
JSON'dan al, Python sürümü ve cython durumunu yanına yaz; karmaşıklık iddiası ise `hakem-makale`'ye gönder.
