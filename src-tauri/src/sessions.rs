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
    if let Some(parent) = out_path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let file = File::create(out_path).map_err(|e| format!("Could not create ZIP: {e}"))?;
    let mut zip = ZipWriter::new(file);
    let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);

    let mut written = 0usize;
    let mut used_names = std::collections::HashSet::new();

    for raw_path in clip_paths {
        let p = Path::new(raw_path);
        if !p.is_file() {
            continue;
        }
        // Prefer parent folder name + .mp4 when file is named master.mp4
        let base_name = if p.file_name().and_then(|s| s.to_str()) == Some("master.mp4") {
            let parent_slug = p
                .parent()
                .and_then(|d| d.file_name())
                .and_then(|s| s.to_str())
                .unwrap_or("clip");
            format!("{parent_slug}.mp4")
        } else {
            p.file_name()
                .and_then(|s| s.to_str())
                .unwrap_or("clip.mp4")
                .to_string()
        };

        let mut entry_name = base_name.clone();
        let mut suffix = 2usize;
        while !used_names.insert(entry_name.clone()) {
            let stem = base_name.trim_end_matches(".mp4");
            entry_name = format!("{stem}_{suffix}.mp4");
            suffix += 1;
        }

        zip.start_file(entry_name, opts).map_err(|e| e.to_string())?;
        let mut src = File::open(p).map_err(|e| e.to_string())?;
        io::copy(&mut src, &mut zip).map_err(|e| e.to_string())?;
        written += 1;
    }

    zip.finish().map_err(|e| e.to_string())?;
    if written == 0 {
        return Err("None of the selected clip files existed on disk.".into());
    }
    Ok(written)
}

pub fn open_in_explorer(target_path: &str) -> Result<(), String> {
    let p = Path::new(target_path);
    if !p.exists() {
        return Err(format!("Path does not exist: {target_path}"));
    }

    #[cfg(windows)]
    {
        let mut cmd = Command::new("explorer.exe");
        if p.is_file() {
            cmd.arg(format!("/select,{}", p.display()));
        } else {
            cmd.arg(p);
        }
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd.spawn().map_err(|e| e.to_string())?;
        return Ok(());
    }

    #[cfg(target_os = "macos")]
    {
        Command::new("open")
            .arg(p)
            .spawn()
            .map_err(|e| e.to_string())?;
        return Ok(());
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        Command::new("xdg-open")
            .arg(p)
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
}
