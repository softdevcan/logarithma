# shortest_path/ — Breaking-the-Sorting-Barrier notları

Makale: Duan, Mao, Mao, Shu, Yin (2025), arXiv:2504.17033v2. PDF ve planlar yerel `docs/` altında
(git dışı): `Breaking the Sorting Barrier ... .pdf`, `breaking_barrier_implementation_plan.md`,
`breaking_barrier_walkthrough.md` (n=8 elle çalıştırma). 2026 devamı: `duan2026_faster_sssp_analysis.md`.

## Durum (2026-12-09, feat/bb-faithful)
- **Makaleye sadık çekirdek** (`_run`): Alg. 1–3 satır satır; Assumption 2.1 her karşılaştırma, D değeri ve
  sınırda (key = (d, α, düğüm)), Remark 3.4 u == Pred[v] geçerli; Castro vd. (arXiv:2511.03007) düzeltmesi
  (tamamlanan U_i D'den silinir); satır 22: D boşalınca B' = B (§3.1 adım 5, Lemma 3.9 ispatı s.13 — sözde koddaki
  min() bunu kaçırıyordu, danisman-fable buldu; hakem-makale Lemma 3.7 (a),(b) ile ispatladı; `pseudocode_diverged`
  sayacı farkın gerçek olduğunu gösteriyor: 900 oracle grafında 14, (4,3)'te 107 kez); F ormanında sıkılık d ve α; log2 + `_icbrt` (tam küp güvenli).
  W-sweep, #6 yaması, `del U` kaldırıldı.
- **Kalan sapmalar:** D = `PullHeap` (Lemma 3.3 arayüzü, tembel ikili heap; blok yapısı/süre sınırı yok —
  kullanıcı kararıyla ertelendi, "A"); BaseCase'te DecreaseKey yerine tembel heap.
- **Kanıt:** oracle `breaking_barrier_sssp` + `[k=..,t=..]` (5 zorlanmış) × 9 aile × 1000 seed temiz;
  `test_paper_invariants_hold_on_oracle_graphs` (repull, overlap, pivots_over, lemma39 = |U| > 4k2^{lt}, prepend_violation = 0);
  işlem sayıları `scripts/dev/bb_ops.py` → `results/2026-12-09_v0.9_breaking_barrier_ops_faithful{,_kt43}.json`
  (relax/n' 8.0–9.0, n' 4k–512k, k=2 l=3 sabit; eğim 1.02; kt43'te 10.6–15.5); süre `results/2026-12-09_v0.9_breaking_barrier_faithful.json`
  (eğim 1.10, nx Dijkstra'dan 66–71x yavaş). Eğim ≈1 makale sınırını kanıtlamaz (log^{2/3} vs log ayrılmaz).
- Undirected girdi → `DirectedGraphRequiredError`; MultiDiGraph: dönüşüm en hafif paralel kenarı alır.
- Zorlanmış (k,t): `_sssp(graph, source, kt=(k, t))`; varsayılan parametrelerle k = 2, n' < 2^27'ye kadar.

## Sonraki adımlar
- A (ertelendi): Lemma 3.3 BlockHeap. Ölçüt sayaç (blok sayısı ≤ c·max(1, N/M), Pull işi ≤ c·|S'|), süre değil;
  property testi sözleşmesi `docs/breaking_barrier_paper_vs_code_2026-12-09.md`'de. Süre kazancı beklentisi ≤ ~%13.
- Rust'a taşıma: karar açık (sadık çekirdekten sonra mümkün; getirisi hız değil).
- JACM 73(6) metninin Remark 3.8'i düzeltip düzeltmediği doğrulanmadı.

## Cython (kaldırıldı, v0.7)
v0.6'daki Cython ikizleri (`*.pyx`) silindi; algoritma saf Python. Rust yeniden yazımı v0.8+ —
`rust/CLAUDE.md`. Yukarıdaki "~465x (Cython)" ölçümü tarihsel.

## Değişiklik sonrası
Oracle (`/oracle`) → bench (`/performans-olc`) → `hakem-makale` (opus). README/index.html'deki
"breaks the sorting barrier" ve hız iddiaları bu ölçümlerle sınırlanmadan güncellenmez.
