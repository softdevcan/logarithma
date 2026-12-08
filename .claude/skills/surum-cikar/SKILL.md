---
name: surum-cikar
description: Yeni logarithma sürümü çıkarır (sürüm yükseltme, CHANGELOG, index.html, kapı, tag, GitHub release → PyPI). Yalnızca kullanıcı /surum-cikar yazınca.
disable-model-invocation: true
---

# Sürüm çıkar

Argüman: yeni sürüm (`0.7.0`). Yoksa CHANGELOG `[Unreleased]` içeriğinden SemVer öner ve sor.
Yayın PyPI'ye gider ve geri alınamaz: tag/push/release öncesi kullanıcıdan açık onay al.

## 1. Kapı (değişiklikten önce)
`venv/Scripts/python.exe -X utf8 scripts/dev/check.py` — tests dahil hepsi ok. `test_known_bugs.py`
xfail'leri yayın notunda "bilinen sorunlar" olarak listelenecek.
Bitti: tüm kapılar ok; bilinen hata listesi çıkarıldı.

## 2. Sürüm yüzeyleri
- `pyproject.toml` `version`, `src/logarithma/__init__.py` `__version__`.
- `CHANGELOG.md`: `[Unreleased]` → `## [X.Y.Z] - <bugün>`; Breaking changes ayrı başlık.
- `index.html`: nav-badge, hero badge (+ test sayısı), changelog timeline (önceki "current" → "done"),
  roadmap timeline, yeni algoritmalar için grid/section/complexity satırı (Grep ile yerleri bul).
- README: yeni özellikler; performans sayıları yalnız `tests/benchmarks/results/*.json`'dan.
- Kök `CLAUDE.md` "Durum" satırı.
Bitti: `scripts/dev/check.py --fast` → `version X.Y.Z` ok.

## 3. Hakem
`hakem-api` ajanını çağır (istem: "sürüm X.Y.Z, son tag'den beri diff"). Karmaşıklık/performans
iddiası değiştiyse `hakem-makale` da. Bulguları düzelt.
Bitti: hakem-api Kabul.

## 4. Paket kontrolü
```
venv/Scripts/python.exe -m pip install build twine
venv/Scripts/python.exe -m build
venv/Scripts/python.exe -m twine check dist/*
```
Temiz bir venv'e wheel'i kurup `import logarithma as lg; lg.__version__` doğrula.
Bitti: twine PASSED, sürüm doğru.

## 5. Yayın (ONAYDAN sonra)
Branch + commit (`release: vX.Y.Z`) + PR; birleştirme kullanıcının işi. Birleşince:
`git tag vX.Y.Z && git push origin vX.Y.Z && gh release create vX.Y.Z --generate-notes`
→ `.github/workflows/python-publish.yml` PyPI'ye yükler. `gh run watch` ile izle.
Bitti: workflow yeşil, `pip index versions logarithma` yeni sürümü gösteriyor.
