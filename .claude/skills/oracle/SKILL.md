---
name: oracle
description: Bir algoritmanın yanlış sonucunu NetworkX oracle'ıyla yakalar, minimal grafa küçültür, kalıcı regresyon testine çevirir ve düzeltmeyi doğrular. Yanlış/şüpheli çıktı raporlandığında, test_known_bugs.py'deki bir hata düzeltilirken veya oracle testi kırmızıya döndüğünde kullan.
---

# Oracle döngüsü

Araç: `tests/oracle.py` (aileler ve check adları dosyanın docstring'inde). Hedef: hatayı
deterministik, küçük, KIRMIZI bir teste sabitlemek; sonra yeşile çevirmek.

## 1. Yakala
```
venv/Scripts/python.exe -X utf8 tests/oracle.py <check> --seeds 1000
```
Hiçbir aile düşmüyorsa: raporlanan girdiyi `run_oracle_graph(<check>, G, s)` ile dene; yine
temizse eksik aileyi ekle (`make_graph` + `FAMILIES`) — mevcut aileler o hata sınıfını üretmiyor.
Bitti: en az bir `FAIL` satırı ve seed'i var.

## 2. Küçült
```
venv/Scripts/python.exe -X utf8 tests/oracle.py <check> --family <f> --seeds <seed+1> --shrink
```
Çıktı yapıştırılabilir bir test fonksiyonu. Elle daha da sadeleştirebiliyorsan sadeleştir
(ağırlıkları yuvarla, düğümleri yeniden adlandır) ve hâlâ düştüğünü koş.
Bitti: minimal graf ≤ ~15 kenar ve test KIRMIZI.

## 3. Sabitle
- Düzeltmeyi bu oturumda yapacaksan: testi `tests/unit/test_<modul>.py`'ye ekle.
- Yapmayacaksan: `tests/unit/test_known_bugs.py`'ye `xfail(strict=True)` ile ekle; sweep
  rastgele düşüyorsa `tests/oracle.py::KNOWN_BUGS`'a check adını yaz.
Bitti: `pytest tests/unit -q` → yeni test `failed` (düzeltilecek) ya da `xfailed` (izlenecek).

## 4. Teşhis ve düzeltme
Kök nedeni minimal grafta izle (adım adım `dist`/`pred` yazdır, scratchpad betiği). Belirtiyi
değil nedeni düzelt; Cython ikizi varsa (`src/logarithma/algorithms/shortest_path/CLAUDE.md`) ona da uygula.
Bitti: minimal test yeşil.

## 5. Doğrula
- `venv/Scripts/python.exe -X utf8 tests/oracle.py <check> --seeds 2000` — tüm aileler temiz.
- Bilinen hata düzeldiyse: xfail işaretini sil (strict XPASS kırmızıdır), `KNOWN_BUGS` girdisini sil.
- `venv/Scripts/python.exe -X utf8 scripts/dev/check.py` yeşil; ardından `hakem-dogruluk`.
Bitti: 2000 seed temiz, check.py ok, hakem Kabul.
