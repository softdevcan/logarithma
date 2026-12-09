# shortest_path/ — Breaking-the-Sorting-Barrier notları

Makale: Duan, Mao, Mao, Shu, Yin (2025), arXiv:2504.17033v2. PDF ve planlar yerel `docs/` altında
(git dışı): `Breaking the Sorting Barrier ... .pdf`, `breaking_barrier_implementation_plan.md`,
`breaking_barrier_walkthrough.md` (n=8 elle çalıştırma). 2026 devamı: `duan2026_faster_sssp_analysis.md`.

## Durum (2026-12-09)
- **Doğruluk: oracle'da temiz.** Kök neden `hakem-makale` ile kanıtlandı ve düzeltildi: BMSSP'de Alg. 3
  satır 21'i (S_i'nin [B'_i, B_i) üyelerini D'ye geri koymak) `if B_i < B:` koşulu Pull D'yi boşalttığında
  atlıyordu → kısmi alt çağrının tamamlamadığı düğümler kayboluyordu. Kanıt: 2000 seed × 9 aile temiz,
  30 büyük graf (300–4000) temiz; karşı örnek `test_breaking_barrier.py::test_positive_weights_counterexample`.
- **Performans: makale karmaşıklığında değil.** Eğim ≈1.63, n=8000'de nx Dijkstra'dan 767x yavaş
  (`tests/benchmarks/results/2026-12-09_v0.9_breaking_barrier_after_fix.json`). Ana kaynak W-sweep.
- Undirected girdi → `DirectedGraphRequiredError`; MultiDiGraph: dönüşüm en hafif paralel kenarı alır.

## Makaleden sapmalar ve plan (hakem-makale 2026-12-09; tam tablo: `docs/breaking_barrier_paper_vs_code_2026-12-09.md`)
Kalan sapmalar (öncelik sırası): W-sweep (makalede yok; n=8000'de 20.3M→1.36M relax, eğim 1.57→1.16 olur);
satır 359 while-else B'=B (makale min(B'_i,B)); Assumption 2.1 yalnız relax'ta — D değerleri/B/B_i/B'_i
float (tuple (d, α, id) olmalı) ve u==pred[v]'de relax False (True olmalı) → #6 `< B'_i` D'ye ekleme
ve `del U[v]` yamaları bunları telafi ediyor; Castro vd. (arXiv:2511.03007) Remark 3.8 düzeltmesi yok
(U_i D'den silinmeli); BlockHeap Lemma 3.3 değil (bayat D0 kopyaları, açgözlü Pull, O(|D|) min tarama);
FindPivots W/P küçükleri; k,t için ln (log2 olmalı).
Plan (danisman-fable eleştirisiyle revize, 2026-12-09): W-sweep tek başına kaldırılamaz — #3 ve BlockHeap
kusurlarını maskeliyor: yalnız W-sweep'siz sürüm zorlanmış (k,t)=(2,2),(4,3)'te yanlış mesafe veriyor
(selfloop/59, strnodes/49, multi/48; ana oturumda yeniden üretildi). Sıra: (1) çekirdeğe k,t geçersiz kılma +
oracle'a zorlanmış (k,t) check'leri (oracle ≤40 düğümde yalnız k=1'i sınıyor) (2) sadık çekirdek TEK değişim
(eski 2+3+4+5: tuple (d,α,id), u==Pred geçerli, L22 filtresi, min(B'_i,B), güncel d[x], Castro erase, sadık
FindPivots, log2; D = basit yapı) — bitiş: oracle varsayılan + zorlanmış 0 hata, relax eğimi bench.py --save
(3) iddiaları sınırla (4) Lemma 3.3 BlockHeap — kullanıcı kararı; ölçütü sayaç (blok sayısı, Pull işi),
süre değil (n'=9k–72k arasında log^{2/3} ile log farkı ölçüm gürültüsünün altında).
Rust: hakem-makale "6'dan sonra", danisman-fable "2'den sonra (D sözleşmesi sabit)" diyor — karar açık.
Scratch'teki "sadık sürüm ~145x yavaş" rakamı SimpleD'nin (her Pull'da sıralama) maliyetidir, algoritmanın değil;
arşivlenmedi, iddia olarak kullanma.

## Cython (kaldırıldı, v0.7)
v0.6'daki Cython ikizleri (`*.pyx`) silindi; algoritma saf Python. Rust yeniden yazımı v0.8+ —
`rust/CLAUDE.md`. Yukarıdaki "~465x (Cython)" ölçümü tarihsel.

## Değişiklik sonrası
Oracle (`/oracle`) → bench (`/performans-olc`) → `hakem-makale` (opus). README/index.html'deki
"breaks the sorting barrier" ve hız iddiaları bu ölçümlerle sınırlanmadan güncellenmez.
