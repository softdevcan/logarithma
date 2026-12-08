---
name: algoritma-ekle
description: logarithma'ya yeni algoritma ya da public fonksiyon ekler — dosya yerleşimi, validator'lar, dönüş sözleşmesi, üç katmanlı export, unit + oracle testi, doküman yüzeyleri ve hakem kontrolü. Kullanıcı yeni bir algoritma/fonksiyon eklemek, mevcut birine yeni varyant (ör. `*_path`) açmak istediğinde kullan.
---

# Algoritma ekle

Kurallar `src/logarithma/algorithms/CLAUDE.md`'de (validator'lar, dönüş sözleşmeleri, ağırlık
okuma, heap eşitlik bozma). Başlamadan oku; bu skill yalnızca SIRAYI verir.

## 1. Konum ve ad
- Kategori klasörü: `src/logarithma/algorithms/<kategori>/<ad>.py` (yeni kategori → yeni klasör + `__init__.py`).
- NetworkX'te aynı iş var mı bak (`nx.algorithms`). Varsa katkı ne — öğretici okunabilirlik,
  instrumentation (`*_with_stats`), görselleştirme? Kullanıcıya bir cümleyle söyle.
Bitti: dosya yolu ve fonksiyon imzası(ları) kararlaştırıldı; dönüş şekli sözleşme tablosundaki bir satıra uyuyor ya da sapma gerekçeli.

## 2. Önce test (kırmızı)
- `tests/unit/test_<ad>.py`: normal (directed + undirected), `EmptyGraphError`, `NodeNotFoundError`,
  algoritmaya özgü hata, tek düğüm, bağlantısız graf, erişilemeyen hedef, düğüm `0`.
- NetworkX karşılığı varsa `tests/oracle.py`'ye `Check(...)` ekle (desteklenen aileleri seç).
Bitti: `venv/Scripts/python.exe -m pytest tests/unit/test_<ad>.py -q` KIRMIZI (fonksiyon yok).

## 3. Uygula (yeşil)
Fonksiyon başı: `validate_graph` → `validate_source`/`validate_target` → (gerekirse) `validate_undirected`;
ağırlık kontrolü kenar döngüsünde `validate_weight`. Hook her kaydetmede ilgili testleri koşar.
Bitti: unit test yeşil; `venv/Scripts/python.exe -X utf8 tests/oracle.py <check> --seeds 500` temiz.

## 4. Export
Alt paket `__init__.py` → `algorithms/__init__.py` → `src/logarithma/__init__.py` (import + `__all__`).
Bitti: `venv/Scripts/python.exe -X utf8 scripts/dev/check.py --fast` → `exports` ok.

## 5. Doküman yüzeyleri
- README: algoritma bölümüne kısa örnek (çalıştırıp çıktıyı doğrula).
- CHANGELOG: `## [Unreleased]` altına satır.
- index.html: algo-grid kartı + section + complexity tablosu satırı (Grep ile yerleri bul).
- Görselleştirme eklenecekse `src/logarithma/visualization/CLAUDE.md`.
Bitti: README örneği koşuldu ve çıktı yorumla aynı.

## 6. Hakem ve kapı
- `hakem-dogruluk` ve `hakem-api` ajanlarını PARALEL çağır (istemde dosya listesi).
- Bulguları düzelt; `scripts/dev/check.py` (tam) yeşil.
Bitti: iki hakem "Kabul" ya da kalan maddeler kullanıcıya listelendi; check.py tüm kapılar ok.
