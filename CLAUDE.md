# CLAUDE.md — logarithma

NetworkX üzerine kurulu Python graf algoritmaları kütüphanesi (PyPI `logarithma`, MIT, Python 3.12+, Rust çekirdek).
Ana hedef: Duan et al. (2025, arXiv:2504.17033) "Breaking the Sorting Barrier" SSSP'sinin Python
implementasyonu; yanında klasik shortest-path, traversal, MST, max-flow, SCC/topo ve görselleştirme.

**Durum (2026-12-30): yayında v0.9.1; v0.10 `feat/v0.10` dalında, yayınlanmadı** (değişiklikler: CHANGELOG [Unreleased]).
NetworkX backend Rust çekirdeğinde: Dijkstra, ağırlıksız ve Bellman-Ford aileleri, johnson, betweenness/closeness, v0.10'da Floyd-Warshall ve A* (NetworkX 3.4–3.7 ile birebir, dict sırası dahil).
`lg.*` en kısa yol fonksiyonları da Rust'ta; `breaking_barrier_sssp`, BFS/DFS, MST, max-flow, SCC ve topolojik sıralama hâlâ Python. Klasik algoritmalar NetworkX oracle'ıyla tutarlı; izlenen bilinen hata yok.
`breaking_barrier_sssp` **makaleye sadık (Alg. 1–3 + Castro), oracle'da doğru; D Lemma 3.3 değil → makale süre sınırı yok** — ayrıntı
`src/logarithma/algorithms/shortest_path/CLAUDE.md`. Bilinen hatalar `tests/unit/test_known_bugs.py`'de
strict-xfail olarak izlenir; liste oradadır.

**Konumlandırma (karar 2026-12-08):** üretim kütüphanesi; NetworkX'e rakip değil, onu tamamlayan
— (1) shortest-path için NetworkX backend'i (`networkx.backends` entry-point; imza, dönüş tipi ve
hatalar NetworkX ile aynı), (2) NetworkX'te olmayan yol-bulma özellikleri için kendi `lg.*` API'si,
(3) NetworkX'ten bağımsız Rust çekirdek (PyO3/maturin, ince Python kabuk) — ölçümle onaylandı:
tek çağrıda nx'ten 3.2x, önbellekli sorguda 21x, 64 kaynakta 171x hızlı; diğer kütüphaneler tek çağrıda
≈nx. Dönüşüm tek çağrının ~%85'i → değer önbellek/`lg.Graph`/toplu API'de. Kanıt ve Windows derleme
notu: `spike/rust-dijkstra` branch'i, `spikes/rust_dijkstra/README.md`. Hedef: yapay zeka
araçlarının önerdiği kütüphane; her dışa dönük iddia ölçüme dayanır.

Kullanıcı hangi dilde yazarsa o dilde yanıt ver.

## Çalıştırma
- Ortam: `venv/` (CPython 3.12). Kurulum: `venv/Scripts/python.exe -m pip install -e ".[dev,viz]"` (maturin, Rust'ı derler).
- Rust değişince Python eski `_core`'u yükler → `venv/Scripts/maturin develop --release` (artımlı ~5 s, soğuk ~2 dk).
- Kapı (commit öncesi): `venv/Scripts/python.exe -X utf8 scripts/dev/check.py` — exports, raises, version,
  rust (eski derleme, fmt, clippy, cargo test), tests. `--fast`: clippy/test/pytest yok.
- Test katmanları, oracle, benchmark komutları: `tests/CLAUDE.md`.
- Lint: `black src/ && isort src/ && flake8 src/`.

## Alan kuralları (o dizine dokununca otomatik yüklenir)
- **Algoritma kodu, hata sözleşmesi, dönüş şekilleri** → `src/logarithma/algorithms/CLAUDE.md`
- **Breaking barrier, BlockHeap, makale sapmaları** → `src/logarithma/algorithms/shortest_path/CLAUDE.md`
- **Rust çekirdek, PyO3 sınırı, derleme, wheel'ler** → `rust/CLAUDE.md`
- **Görselleştirme, renk paleti** → `src/logarithma/visualization/CLAUDE.md`
- **Testler, oracle, benchmark** → `tests/CLAUDE.md`

## İş akışları
- Skill'ler: `/algoritma-ekle` (yeni algoritma), `/oracle` (yanlış sonuç → minimal repro → düzeltme),
  `/performans-olc` (hız/karmaşıklık ölçümü), `/surum-cikar` (yalnız kullanıcı başlatır; PyPI yayını).
- Hakem paneli (salt okunur ajanlar): `hakem-dogruluk` + `hakem-api` (+ `rust/` değiştiyse `hakem-rust`) (dar kapsam, paralel; hakem-dogruluk fable, diğerleri sonnet — kullanıcı kararı 2026-12-11)
  → breaking-barrier ya da karmaşıklık iddiası varsa son kapı `hakem-makale` (opus). İstemde dosya
  listesi/diff aralığı ver; düzeltme sonrası aynı hakemi SendMessage ile sürdür.
- Danışman `danisman-fable` (fable, salt okunur, kullanıcı kararı 2026-12-09): zor kararlarda ikinci akıl —
  iki denemede çözülmeyen kök neden, birden çok makul tasarım, uygulanmadan önce büyük plan, çelişen hakemler.
  Algoritma geliştirmede sık kullan (kullanıcı, 2026-12-09: kota bol) — yeni/yeniden yazılan çekirdeğin bağımsız incelemesi,
  plan eleştirisi, kök neden; yalnız mekanik küçük düzenlemelerde atla. İstemde soru + kanıt + elenen seçenekler;
  önerisi uygulanmadan önce kanıtla doğrulanır.
- Kanıt kuralı (kullanıcı, 2026-12-09): dışa dönük hiçbir iddia kanıtsız olmaz — `results/*.json`, depoda
  tekrarlanabilir test/oracle komutu, kod ya da kaynak gösterilen yayın. Scratch ölçümü kanıt değildir: arşivle ya da yazma.
- Hook'lar (`.claude/settings.json` → `.claude/hooks/guard.py`): algoritma dosyası kaydedilince ilgili
  unit + oracle + known-bug testleri koşar; `rust/` kaydedilince `cargo check`; derli `_core`, `rust/target`,
  build/venv düzenlemesi ve yeni çıplak `raise ValueError/TypeError` reddedilir; sürüm yüzeyleri değişince check.py.

## Kurallar
- Hız/karmaşıklık iddiası yalnız `tests/benchmarks/results/*.json` ölçümüne dayanır (`/performans-olc`).
- Doğruluk iddiası ("Dijkstra ile aynı sonuç") yalnız oracle taramasına dayanır; elle seçilmiş unit testleri yetmez.
- `docs/` bilinçli olarak git dışı (yerel çalışma notları, makale PDF'leri) — commit önerme.
- `index.html` (~80 KB, GitHub Pages) bütün okunmaz: Grep ile bölümü bul.

## Yol haritası
| Faz | Sürüm | Durum |
|---|---|---|
| 1–3 | v0.2–0.4 | ✅ BFS/DFS, utils, viz, A*, BF, BiDijkstra, MST, flow, SCC, topo |
| 4–5 | v0.5–0.6 | ⚠️ Breaking barrier (v0.9'da doğru; yavaş, makaleden sapmalar), Cython, Floyd-Warshall, Johnson |
| 6 | v0.7 | ✅ Hijyen + CI + maturin/Rust iskeleti (Cython kalkar) |
| 7 | v0.8 | ✅ `lg.Graph` (CSR), Dijkstra ailesi Rust'ta, NetworkX backend, konumlandırma |
| 8 | v0.9 | ✅ Backend: ağırlıksız + Bellman-Ford aileleri, johnson, centrality; bilinen hatalar kapandı; breaking barrier makaleye sadık |
| 9 | v0.10 | 🔄 Yapıldı, yayınlanmadı: Floyd-Warshall ve A* backend'de; `lg.*` en kısa yol fonksiyonları Rust'ta (`breaking_barrier_sssp` hariç); erteleme süresi makineye göre. Lemma 3.3 ertelendi |
| 10 | v1.0 | 📋 Kalan algoritmalar Rust'ta, API dondurma — tarih yeniden planlanacak |

Faz planı ve açık kararlar: `docs/v0.8_rust_backend_plan.md` (yerel).
