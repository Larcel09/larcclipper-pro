use std::fs::{self, File};
use std::io;
use std::path::Path;
use std::process::Command;
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub fn read_text_file(path: &str) -> Result<String, String> {
    fs::read_to_string(path).map_err(|e| format!("Failed reading file '{path}': {e}"))
}

pub fn export_clips_zip(clip_paths: &[String], dest_zip_path: &str) -> Result<usize, String> {
    if clip_paths.is_empty() {
        return Err("No clip files provided for ZIP export.".into());
    }
    let out_path = Path::new(dest_zip_path);
    let out_canon = out_path.canonicalize().ok();

    let valid_sources: Vec<&Path> = clip_paths
        .iter()
        .map(Path::new)
        .filter(|p| {
            if !p.is_file() {
                return false;
            }
            if let (Some(ref oc), Ok(pc)) = (&out_canon, p.canonicalize()) {
                if oc == &pc {
                    return false;
                }
            }
            true
        })
        .collect();

    if valid_sources.is_empty() {
        return Err("None of the selected clip files existed on disk.".into());
    }

    if let Some(parent) = out_path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }

    let write_res: Result<usize, String> = (|| {
        let file = File::create(out_path).map_err(|e| format!("Could not create ZIP: {e}"))?;
        let mut zip = ZipWriter::new(file);
        let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);

        let mut written = 0usize;
        let mut used_names_lower = std::collections::HashSet::new();

        for p in &valid_sources {
            let file_name_str = p.file_name().and_then(|s| s.to_str()).unwrap_or("clip.mp4");
            let base_name = if file_name_str.eq_ignore_ascii_case("master.mp4") {
                let parent_slug = p
                    .parent()
                    .and_then(|d| d.file_name())
                    .and_then(|s| s.to_str())
                    .unwrap_or("clip");
                format!("{parent_slug}.mp4")
            } else {
                file_name_str.to_string()
            };

            let base_path = Path::new(&base_name);
            let stem = base_path
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or("clip");
            let ext = base_path
                .extension()
                .and_then(|s| s.to_str())
                .unwrap_or("mp4");

            let mut entry_name = base_name.clone();
            let mut suffix = 2usize;
            while !used_names_lower.insert(entry_name.to_ascii_lowercase()) {
                entry_name = format!("{stem}_{suffix}.{ext}");
                suffix += 1;
            }

            zip.start_file(entry_name, opts).map_err(|e| e.to_string())?;
            let mut src = File::open(p).map_err(|e| e.to_string())?;
            io::copy(&mut src, &mut zip).map_err(|e| e.to_string())?;
            written += 1;
        }

        zip.finish().map_err(|e| e.to_string())?;
        Ok(written)
    })();

    if write_res.is_err() {
        let _ = fs::remove_file(out_path);
    }
    write_res
}

pub fn open_in_explorer(target_path: &str) -> Result<(), String> {
    let p = Path::new(target_path);
    if !p.exists() {
        return Err(format!("Path does not exist: {target_path}"));
    }

    #[cfg(windows)]
    {
        let resolved = p.canonicalize().unwrap_or_else(|_| p.to_path_buf());
        let clean = resolved.to_string_lossy().replace(r"\\?\", "");
        let mut cmd = Command::new("explorer.exe");
        if p.is_file() {
            cmd.raw_arg(format!("/select,\"{clean}\""));
        } else {
            cmd.arg(&clean);
        }
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd.spawn().map_err(|e| e.to_string())?;
        return Ok(());
    }

    #[cfg(target_os = "macos")]
    {
        let mut cmd = Command::new("open");
        if p.is_file() {
            cmd.arg("-R").arg(p);
        } else {
            cmd.arg(p);
        }
        cmd.spawn().map_err(|e| e.to_string())?;
        return Ok(());
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let dir = if p.is_file() {
            p.parent().unwrap_or(p)
        } else {
            p
        };
        Command::new("xdg-open")
            .arg(dir)
            .spawn()
            .map_err(|e| e.to_string())?;
        return Ok(());
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn export_clips_zip_renames_master_mp4_cleanly() {
        let tmp = std::env::temp_dir().join(format!("larc_zip_test_{}", uuid::Uuid::new_v4()));
        let clip_a = tmp.join("clip_01_viral");
        let clip_b = tmp.join("clip_02_funny");
        fs::create_dir_all(&clip_a).unwrap();
        fs::create_dir_all(&clip_b).unwrap();
        fs::write(clip_a.join("master.mp4"), b"fake-mp4-a").unwrap();
        fs::write(clip_b.join("master.mp4"), b"fake-mp4-b").unwrap();

        let out_zip = tmp.join("batch.zip");
        let count = export_clips_zip(
            &[
                clip_a.join("master.mp4").to_string_lossy().into_owned(),
                clip_b.join("master.mp4").to_string_lossy().into_owned(),
            ],
            &out_zip.to_string_lossy(),
        )
        .unwrap();
        assert_eq!(count, 2);
        assert!(out_zip.is_file());

        let reader = File::open(&out_zip).unwrap();
        let mut archive = zip::ZipArchive::new(reader).unwrap();
        let names: Vec<String> = (0..archive.len())
            .map(|i| archive.by_index(i).unwrap().name().to_string())
            .collect();
        assert!(names.contains(&"clip_01_viral.mp4".to_string()));
        assert!(names.contains(&"clip_02_funny.mp4".to_string()));

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn export_clips_zip_handles_missing_sources_case_collisions_and_extensions() {
        let tmp = std::env::temp_dir().join(format!("larc_zip_edge_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&tmp).unwrap();

        // 1. All-missing sources must return Err AND not leave behind a corrupt empty zip
        let empty_zip = tmp.join("should_not_exist.zip");
        let missing_res = export_clips_zip(
            &[tmp.join("does_not_exist.mp4").to_string_lossy().into_owned()],
            &empty_zip.to_string_lossy(),
        );
        assert!(missing_res.is_err());
        assert!(!empty_zip.exists(), "Failed ZIP export must not leave an empty/corrupt archive on disk");

        // 2. Case-insensitive collisions & non-.mp4 extension preservation
        let dir1 = tmp.join("a");
        let dir2 = tmp.join("b");
        fs::create_dir_all(&dir1).unwrap();
        fs::create_dir_all(&dir2).unwrap();
        fs::write(dir1.join("Viral.MOV"), b"mov-1").unwrap();
        fs::write(dir2.join("viral.mov"), b"mov-2").unwrap();

        let edge_zip = tmp.join("edge.zip");
        let count = export_clips_zip(
            &[
                dir1.join("Viral.MOV").to_string_lossy().into_owned(),
                dir2.join("viral.mov").to_string_lossy().into_owned(),
            ],
            &edge_zip.to_string_lossy(),
        )
        .unwrap();
        assert_eq!(count, 2);

        let reader = File::open(&edge_zip).unwrap();
        let mut archive = zip::ZipArchive::new(reader).unwrap();
        let names: Vec<String> = (0..archive.len())
            .map(|i| archive.by_index(i).unwrap().name().to_string())
            .collect();
        let lower_unique: std::collections::HashSet<String> =
            names.iter().map(|n| n.to_ascii_lowercase()).collect();
        assert_eq!(lower_unique.len(), 2, "ZIP entries collided case-insensitively: {names:?}");
        assert!(
            names.iter().any(|n| n.ends_with("_2.mov")),
            "Non-.mp4 extension should be preserved cleanly: {names:?}"
        );

        let _ = fs::remove_dir_all(&tmp);
    }
}
