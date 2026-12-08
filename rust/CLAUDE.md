# rust/ — Rust çekirdek (`logarithma._core`)

Crate `logarithma-core`, Python'dan `logarithma._core` olarak yüklenir (maturin, PyO3 0.30,
`abi3-py312` → platform başına tek wheel). Mimari ve faz planı: `docs/v0.8_rust_backend_plan.md`.

## Sınır kuralı
- Algoritma modülleri PyO3 bilmez: düz Rust, `cargo test` ile test edilir.
- Python'a dokunan her şey `src/py.rs`'te: dönüşüm, `py.detach(...)` ile GIL bırakma, hata eşleme.
- Rust tarafında panic Python'a sızmaz: girdi doğrulaması Python kabuğunda (`exceptions.py` validator'ları)
  ya da `py.rs`'te `PyResult` hatası olarak; hata sınıfı `logarithma.algorithms.exceptions`'tan.
- Public Python API'si `src/logarithma/`'da kalır; `_core` alt çizgili ve iç kullanım içindir.

## Derleme
- `venv/Scripts/maturin develop --release` — kaynak değişince şart; yoksa Python ESKİ `_core`'u yükler.
  `scripts/dev/check.py` `rust` kapısı eski derlemeyi, `ping()`'i ve sürüm eşitliğini denetler.
- Hook: `.rs`/`Cargo.toml` kaydında `cargo check`; hata Claude'a geri döner. Derli `_core.pyd/.so`
  ve `rust/target/` düzenlenemez.
- `cargo test`/`clippy` PyO3 için Python ister: check.py `PYO3_PYTHON`'u venv'e ayarlar; elle koşarken
  `PYO3_PYTHON=venv/Scripts/python.exe cargo test` (rust/ içinde).
- Windows: VS Build Tools 2026 (MSVC) kurulu; rustc linker'ı kendisi bulur.
- Sürüm: `Cargo.toml` `version` = `pyproject.toml` `version` (check.py `version` kapısı).

## Wheel'ler ve yayın
`.github/workflows/python-publish.yml` (maturin-action): GitHub release → Linux x86_64/aarch64
(manylinux + musllinux), Windows x64, macOS x86_64/arm64 + sdist → kurulu wheel'le smoke test →
PyPI (trusted publishing; dosya adını değiştirme, PyPI kaydı ona bağlı). `workflow_dispatch` = yalnız
build + smoke. Free-threaded (3.14t) wheel yok: önce `#[pymodule(gil_used = false)]` güvenliği gerekir.
