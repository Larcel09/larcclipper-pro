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

    let pkg_ver = env::var("CARGO_PKG_VERSION").unwrap_or_else(|_| "0.5.6".to_string());
    let ver_nums: Vec<u16> = pkg_ver
        .split('.')
        .take(3)
        .map(|p| p.parse::<u16>().unwrap_or(0))
        .collect();
    let (v_maj, v_min, v_pat) = (
        ver_nums.first().copied().unwrap_or(0),
        ver_nums.get(1).copied().unwrap_or(5),
        ver_nums.get(2).copied().unwrap_or(5),
    );
    let win_ver_commas = format!("{v_maj},{v_min},{v_pat},0");
    let win_ver_dots = format!("{v_maj}.{v_min}.{v_pat}.0");

    let rc_content = format!(
        r#"1 ICON "{icon_escaped}"
1 VERSIONINFO
FILEVERSION {win_ver_commas}
PRODUCTVERSION {win_ver_commas}
BEGIN
    BLOCK "StringFileInfo"
    BEGIN
        BLOCK "040904B0"
        BEGIN
            VALUE "CompanyName", "LarcClipper Pro"
            VALUE "FileDescription", "LarcClipper Pro"
            VALUE "FileVersion", "{win_ver_dots}"
            VALUE "InternalName", "LarcClipper Pro"
            VALUE "OriginalFilename", "LarcClipper Pro.exe"
            VALUE "ProductName", "LarcClipper Pro"
            VALUE "ProductVersion", "{pkg_ver}"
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
