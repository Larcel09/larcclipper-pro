fn main() {
    println!("cargo:rerun-if-changed=../dist");
    if std::env::var("PROFILE").as_deref() == Ok("release") && tauri_build::is_dev() {
        panic!(
            "Release builds must enable the `custom-protocol` feature so frontend assets from ../dist are embedded instead of loading http://localhost:1420. Use `scripts/build-single-exe.ps1` or `cargo build --release --features custom-protocol`."
        );
    }
    tauri_build::build()
}
