use std::env;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    println!("cargo:rerun-if-changed=../src-tauri/icons/icon.ico");

    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }

    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let icon_path = manifest_dir
        .join("..")
        .join("src-tauri")
        .join("icons")
        .join("icon.ico");

    if !icon_path.is_file() {
        return;
    }

    let out_dir = PathBuf::from(env::var("OUT_DIR").unwrap());
    let rc_path = out_dir.join("app.rc");
    let res_obj = out_dir.join("app_res.o");

    let icon_escaped = icon_path
        .canonicalize()
        .unwrap_or(icon_path)
        .to_string_lossy()
        .replace(r"\\?\", "")
        .replace('\\', "/");

    let rc_content = format!(
        r#"1 ICON "{icon_escaped}"
1 VERSIONINFO
FILEVERSION 0,3,8,0
PRODUCTVERSION 0,3,8,0
BEGIN
    BLOCK "StringFileInfo"
    BEGIN
        BLOCK "040904B0"
        BEGIN
            VALUE "CompanyName", "LarcClipper Pro"
            VALUE "FileDescription", "LarcClipper Pro"
            VALUE "FileVersion", "0.3.8.0"
            VALUE "InternalName", "LarcClipper Pro"
            VALUE "OriginalFilename", "LarcClipper Pro.exe"
            VALUE "ProductName", "LarcClipper Pro"
            VALUE "ProductVersion", "0.3.8"
        END
    END
    BLOCK "VarFileInfo"
    BEGIN
        VALUE "Translation", 0x0409, 1200
    END
END
"#
    );

    fs::write(&rc_path, rc_content).expect("write app.rc");

    let status = Command::new("windres")
        .args([
            rc_path.to_str().unwrap(),
            "-O",
            "coff",
            "-o",
            res_obj.to_str().unwrap(),
        ])
        .status();

    if let Ok(st) = status {
        if st.success() && res_obj.is_file() {
            println!("cargo:rustc-link-arg={}", res_obj.display());
        }
    }
}
