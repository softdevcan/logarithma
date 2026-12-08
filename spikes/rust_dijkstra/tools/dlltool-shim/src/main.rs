// rustc (windows-gnu, raw-dylib) calls `dlltool.exe`; forward to `zig dlltool` (llvm-dlltool).
// ZIG env var = path to zig.exe. GNU `--temp-prefix X` -> llvm `-t X`.
fn main() {
    let zig = std::env::var("ZIG").expect("set ZIG to zig.exe");
    let args: Vec<String> = std::env::args()
        .skip(1)
        .map(|a| if a == "--temp-prefix" { "-t".into() } else { a })
        .collect();
    let st = std::process::Command::new(zig).arg("dlltool").args(&args).status().unwrap();
    std::process::exit(st.code().unwrap_or(1));
}
