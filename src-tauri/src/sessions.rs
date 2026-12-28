use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::fs::{self, File};
use std::io::{BufWriter, Read, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

const MAX_TEXT_READ_BYTES: u64 = 10 * 1024 * 1024; // 10 MiB safety cap
const ZIP_COPY_BUF_SIZE: usize = 256 * 1024;

fn session_write_lock() -> &'static Mutex<()> {
    static LOCK: OnceLock<Mutex<()>> = OnceLock::new();
    LOCK.get_or_init(|| Mutex::new(()))
}

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

fn is_unc_or_device_path(raw: &str) -> bool {
    let trimmed = raw.trim();
    trimmed.starts_with(r"\\") || trimmed.starts_with("//")
}

fn is_allowed_video_ext(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|e| matches!(e.to_ascii_lowercase().as_str(), "mp4" | "mov" | "mkv" | "webm"))
        .unwrap_or(false)
}

pub fn read_text_file(path: &str) -> Result<String, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("File path is required.".into());
    }
    if is_unc_or_device_path(trimmed) {
        return Err("Network/UNC paths are not permitted.".into());
    }
    let p = Path::new(trimmed);
    let ext_ok = p
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| matches!(e.to_ascii_lowercase().as_str(), "srt" | "vtt" | "txt"))
        .unwrap_or(false);
    if !ext_ok {
        return Err("Only .srt, .vtt, and .txt files can be read.".into());
    }

    let meta = fs::symlink_metadata(p).map_err(|e| format!("Failed inspecting file: {e}"))?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err("Refusing to read symlink or non-regular file.".into());
    }
    let canon = p.canonicalize().map_err(|e| format!("Failed resolving file: {e}"))?;
    let lower = canon.to_string_lossy().to_ascii_lowercase().replace('\\', "/");
    for denied in [
        "/.ssh/",
        "/.aws/",
        "/.gnupg/",
        "/.env",
        "/youtube_profiles/",
        "/larcclipperpro/runtime/",
    ] {
        if lower.contains(denied) {
            return Err("Access denied for sensitive path.".into());
        }
    }

    let file = File::open(&canon).map_err(|e| format!("Failed reading file: {e}"))?;
    let mut buf = Vec::new();
    let read_n = file
        .take(MAX_TEXT_READ_BYTES + 1)
        .read_to_end(&mut buf)
        .map_err(|e| format!("Failed reading file: {e}"))?;
    if (read_n as u64) > MAX_TEXT_READ_BYTES {
        return Err("Text file exceeds the 10 MB maximum size limit.".into());
    }
    String::from_utf8(buf).map_err(|_| "File is not valid UTF-8 text.".to_string())
}

pub fn export_clips_zip_in_root(
    clip_paths: &[String],
    dest_zip_path: &str,
    sessions_root: Option<&Path>,
) -> Result<usize, String> {
    if clip_paths.is_empty() {
        return Err("No clip files provided for ZIP export.".into());
    }
    let dest_trimmed = dest_zip_path.trim();
    if dest_trimmed.is_empty() || is_unc_or_device_path(dest_trimmed) {
        return Err("Invalid ZIP destination path.".into());
    }
    let out_path = Path::new(dest_trimmed);
    let is_zip = out_path
        .extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| e.eq_ignore_ascii_case("zip"));
    if !is_zip {
        return Err("Export destination must end with .zip.".into());
    }

    let canon_sessions_root = match sessions_root {
        Some(root) => Some(
            root.canonicalize()
                .map_err(|e| format!("Sessions directory unavailable: {e}"))?,
        ),
        None => None,
    };

    if sessions_root.is_some() {
        let app_data = crate::config_store::app_data_dir();
        if let (Ok(canon_app_data), Some(parent)) = (app_data.canonicalize(), out_path.parent()) {
            if let Ok(canon_parent) = parent.canonicalize() {
                let in_sessions = canon_sessions_root
                    .as_ref()
                    .is_some_and(|sr| canon_parent.starts_with(sr));
                if canon_parent.starts_with(&canon_app_data) && !in_sessions {
                    return Err("Refusing to write ZIP export inside internal application data folder.".into());
                }
            }
        }
    }

    let out_canon = out_path.canonicalize().ok();
    let mut valid_sources: Vec<PathBuf> = Vec::new();
    for raw in clip_paths {
        let trimmed = raw.trim();
        if trimmed.is_empty() || is_unc_or_device_path(trimmed) {
            continue;
        }
        let p = Path::new(trimmed);
        let Ok(sym_meta) = fs::symlink_metadata(p) else {
            continue;
        };
        if sym_meta.file_type().is_symlink() || !sym_meta.is_file() {
            continue;
        }
        if !is_allowed_video_ext(p) {
            continue;
        }
        let Ok(canon) = p.canonicalize() else {
            continue;
        };
        if let Some(ref sr) = canon_sessions_root {
            if !canon.starts_with(sr) {
                continue;
            }
        }
        if let Some(ref oc) = out_canon {
            if oc == &canon {
                continue;
            }
        }
        valid_sources.push(canon);
    }

    if valid_sources.is_empty() {
        return Err("None of the selected clip files existed on disk.".into());
    }

    if let Some(parent) = out_path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }

    let fname = out_path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("export.zip");
    let tmp_path = out_path.with_file_name(format!(
        ".{fname}.tmp.{}.{}",
        std::process::id(),
        uuid::Uuid::new_v4().simple()
    ));

    let write_res: Result<usize, String> = (|| {
        let file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&tmp_path)
            .map_err(|e| format!("Could not create ZIP: {e}"))?;
        let buffered = BufWriter::with_capacity(ZIP_COPY_BUF_SIZE, file);
        let mut zip = ZipWriter::new(buffered);
        let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);

        let mut written = 0usize;
        let mut used_names_lower = std::collections::HashSet::new();
        let mut copy_buf = vec![0u8; ZIP_COPY_BUF_SIZE];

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
            loop {
                let n = src.read(&mut copy_buf).map_err(|e| e.to_string())?;
                if n == 0 {
                    break;
                }
                zip.write_all(&copy_buf[..n]).map_err(|e| e.to_string())?;
            }
            written += 1;
        }

        let mut writer = zip.finish().map_err(|e| e.to_string())?;
        writer.flush().map_err(|e| e.to_string())?;
        Ok(written)
    })();

    match write_res {
        Ok(count) => {
            if let Err(err) = fs::rename(&tmp_path, out_path) {
                let _ = fs::remove_file(&tmp_path);
                return Err(format!("Could not finalize ZIP export: {err}"));
            }
            Ok(count)
        }
        Err(err) => {
            let _ = fs::remove_file(&tmp_path);
            Err(err)
        }
    }
}

pub fn export_clips_zip(clip_paths: &[String], dest_zip_path: &str) -> Result<usize, String> {
    export_clips_zip_in_root(clip_paths, dest_zip_path, None)
}

pub fn open_in_explorer_scoped(target_path: &str, allowed_roots: &[PathBuf]) -> Result<(), String> {
    let trimmed = target_path.trim();
    if trimmed.is_empty() || is_unc_or_device_path(trimmed) {
        return Err("Invalid or disallowed path.".into());
    }
    let p = Path::new(trimmed);
    let resolved = p
        .canonicalize()
        .map_err(|_| format!("Path does not exist: {trimmed}"))?;
    let resolved_str = resolved.to_string_lossy();
    if resolved_str.starts_with(r"\\?\UNC\") {
        return Err("Network/UNC paths cannot be opened.".into());
    }

    if !allowed_roots.is_empty() {
        let permitted = allowed_roots.iter().any(|root| {
            root.canonicalize()
                .map(|cr| resolved.starts_with(&cr))
                .unwrap_or(false)
        });
        if !permitted {
            return Err("Access denied: path is outside permitted LarcClipper Pro folders.".into());
        }
    }

    #[cfg(windows)]
    {
        let clean = resolved_str
            .strip_prefix(r"\\?\")
            .unwrap_or(&resolved_str)
            .trim_end_matches('\\');
        let sys_root = std::env::var_os("SystemRoot")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from(r"C:\Windows"));
        let explorer_exe = sys_root.join("explorer.exe");
        let mut cmd = Command::new(if explorer_exe.is_file() {
            explorer_exe
        } else {
            PathBuf::from("explorer.exe")
        });
        if resolved.is_file() {
            cmd.raw_arg(format!("/select,\"{clean}\""));
        } else {
            cmd.arg(clean);
        }
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd.spawn().map_err(|e| e.to_string())?;
        return Ok(());
    }

    #[cfg(target_os = "macos")]
    {
        let mut cmd = Command::new("open");
        if resolved.is_file() {
            cmd.arg("-R").arg(&resolved);
        } else {
            cmd.arg(&resolved);
        }
        cmd.spawn().map_err(|e| e.to_string())?;
        return Ok(());
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let dir = if resolved.is_file() {
            resolved.parent().unwrap_or(&resolved)
        } else {
            &resolved
        };
        Command::new("xdg-open")
            .arg(dir)
            .spawn()
            .map_err(|e| e.to_string())?;
        return Ok(());
    }
}

pub fn open_in_explorer(target_path: &str) -> Result<(), String> {
    open_in_explorer_scoped(target_path, &[])
}

fn round3(v: f64) -> f64 {
    (v * 1000.0).round() / 1000.0
}

fn resolve_session_inside_root(session_dir: &str, sessions_root: &Path) -> Result<(PathBuf, PathBuf), String> {
    let trimmed = session_dir.trim();
    if trimmed.is_empty() {
        return Err("session_dir is required.".into());
    }
    let canon_root = sessions_root
        .canonicalize()
        .map_err(|e| format!("Sessions directory unavailable: {e}"))?;
    let canon_target = Path::new(trimmed)
        .canonicalize()
        .map_err(|e| format!("Session directory not found '{trimmed}': {e}"))?;
    if !canon_target.starts_with(&canon_root) || canon_target == canon_root || !canon_target.is_dir() {
        return Err("Access denied: session_dir resolves outside configured sessions directory.".into());
    }
    Ok((canon_root, canon_target))
}

fn resolve_file_inside_root(raw_path: &str, canon_root: &Path) -> Option<PathBuf> {
    let trimmed = raw_path.trim();
    if trimmed.is_empty() {
        return None;
    }
    let canon = Path::new(trimmed).canonicalize().ok()?;
    if canon.starts_with(canon_root) && canon.is_file() {
        Some(canon)
    } else {
        None
    }
}

fn find_subtitle_file_in_session(canon_session: &Path, exts: &[&str]) -> Option<PathBuf> {
    for ext in exts {
        let direct = canon_session.join(format!("subtitles.{ext}"));
        if let Some(safe) = direct.to_str().and_then(|s| resolve_file_inside_root(s, canon_session))
        {
            return Some(safe);
        }
    }
    let subs_dir = canon_session.join("subtitles");
    if subs_dir.is_dir() {
        let mut matches: Vec<PathBuf> = Vec::new();
        if let Ok(entries) = fs::read_dir(&subs_dir) {
            for entry in entries.flatten() {
                if entry.file_type().map(|ft| ft.is_symlink()).unwrap_or(true) {
                    continue;
                }
                let p = entry.path();
                if let Some(file_ext) = p.extension().and_then(|e| e.to_str()) {
                    if exts.iter().any(|wanted| file_ext.eq_ignore_ascii_case(wanted)) {
                        if let Some(safe) = p
                            .to_str()
                            .and_then(|s| resolve_file_inside_root(s, canon_session))
                        {
                            matches.push(safe);
                        }
                    }
                }
            }
        }
        matches.sort();
        for ext in exts {
            if let Some(found) = matches.iter().find(|p| {
                p.extension()
                    .and_then(|e| e.to_str())
                    .map(|e| e.eq_ignore_ascii_case(ext))
                    .unwrap_or(false)
            }) {
                return Some(found.clone());
            }
        }
    }
    None
}

fn parse_timestamp_to_seconds(raw: &str) -> Option<f64> {
    let token = raw.split_whitespace().next()?.trim();
    if token.is_empty() {
        return None;
    }
    let norm = token.replace(',', ".");
    let parts: Vec<&str> = norm.split(':').collect();
    match parts.len() {
        2 => {
            let mins: f64 = parts[0].parse().ok()?;
            let secs: f64 = parts[1].parse().ok()?;
            Some(mins * 60.0 + secs)
        }
        3 => {
            let hrs: f64 = parts[0].parse().ok()?;
            let mins: f64 = parts[1].parse().ok()?;
            let secs: f64 = parts[2].parse().ok()?;
            Some(hrs * 3600.0 + mins * 60.0 + secs)
        }
        _ => None,
    }
}

fn format_srt_timestamp(seconds: f64) -> String {
    let total_ms = (seconds.max(0.0) * 1000.0).round() as u64;
    let hrs = total_ms / 3_600_000;
    let mins = (total_ms % 3_600_000) / 60_000;
    let secs = (total_ms % 60_000) / 1000;
    let ms = total_ms % 1000;
    format!("{hrs:02}:{mins:02}:{secs:02},{ms:03}")
}

fn strip_tags_and_ass(raw: &str) -> String {
    let mut out = if raw.contains('<') || raw.contains("{\\") {
        let mut buf = String::with_capacity(raw.len());
        let chars: Vec<char> = raw.chars().collect();
        let mut i = 0;
        while i < chars.len() {
            if chars[i] == '<' {
                if let Some(rel_end) = chars[i + 1..].iter().position(|&c| c == '>') {
                    i += rel_end + 2;
                    continue;
                }
            } else if chars[i] == '{' && i + 1 < chars.len() && chars[i + 1] == '\\' {
                if let Some(rel_end) = chars[i + 1..].iter().position(|&c| c == '}') {
                    i += rel_end + 2;
                    continue;
                }
            }
            buf.push(chars[i]);
            i += 1;
        }
        buf
    } else {
        raw.to_string()
    };
    if out.contains('&') {
        out = out
            .replace("&amp;", "&")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", "\"")
            .replace("&#39;", "'")
            .replace("&apos;", "'")
            .replace("&nbsp;", " ");
    }
    out
}

fn collapse_ws(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

#[derive(Serialize)]
struct SrtSegment {
    index: usize,
    start: f64,
    end: f64,
    start_time: String,
    end_time: String,
    text: String,
}

fn parse_srt_text(content: &str) -> Vec<Value> {
    let stripped = content.trim_start_matches('\u{feff}');
    if stripped.trim().is_empty() {
        return Vec::new();
    }

    let mut blocks: Vec<Vec<&str>> = Vec::new();
    let mut cur: Vec<&str> = Vec::new();
    for raw_line in stripped.split('\n') {
        let t = raw_line.trim_end_matches('\r').trim();
        if t.is_empty() {
            if !cur.is_empty() {
                blocks.push(std::mem::take(&mut cur));
            }
        } else {
            cur.push(t);
        }
    }
    if !cur.is_empty() {
        blocks.push(cur);
    }

    let mut segs: Vec<SrtSegment> = Vec::with_capacity(blocks.len());
    for block in blocks {
        let upper0 = block[0].to_ascii_uppercase();
        if upper0.starts_with("WEBVTT") || upper0.starts_with("NOTE") {
            continue;
        }
        let mut tc_idx: Option<usize> = None;
        let mut parsed_times: Option<(f64, f64)> = None;
        for (i, ln) in block.iter().take(3).enumerate() {
            if let Some((left, right)) = ln.split_once("-->") {
                if let (Some(s), Some(e)) = (
                    parse_timestamp_to_seconds(left),
                    parse_timestamp_to_seconds(right),
                ) {
                    tc_idx = Some(i);
                    parsed_times = Some((s, if e <= s { s + 0.25 } else { e }));
                    break;
                }
            }
        }
        let (Some(idx), Some((start, end))) = (tc_idx, parsed_times) else {
            continue;
        };

        let body_joined = block[idx + 1..].join(" ");
        let text = collapse_ws(&strip_tags_and_ass(&body_joined));
        if text.is_empty() {
            continue;
        }

        if let Some(last) = segs.last_mut() {
            if last.text == text && (last.end - start).abs() < 0.35 {
                let merged_end = round3(last.end.max(end));
                last.end = merged_end;
                last.end_time = format_srt_timestamp(merged_end);
                continue;
            }
        }

        let s_round = round3(start);
        let e_round = round3(end);
        segs.push(SrtSegment {
            index: segs.len() + 1,
            start: s_round,
            end: e_round,
            start_time: format_srt_timestamp(s_round),
            end_time: format_srt_timestamp(e_round),
            text,
        });
    }

    segs.into_iter()
        .filter_map(|s| serde_json::to_value(s).ok())
        .collect()
}

#[derive(Clone)]
struct RawWord {
    word: String,
    start: f64,
    end: f64,
}

fn is_music_glyph(c: char) -> bool {
    matches!(c, '♪' | '♫' | '♬' | '♩' | '♭' | '♯')
}

fn strip_music_glyphs(s: &str) -> String {
    s.chars().filter(|&c| !is_music_glyph(c)).collect::<String>().trim().to_string()
}

fn is_non_speech_cue(raw: &str) -> bool {
    let cleaned = strip_music_glyphs(raw);
    if cleaned.is_empty() {
        return true;
    }
    let trimmed = cleaned.trim_end_matches(|c: char| matches!(c, '.' | ',' | '!' | '?' | ';' | ':')).trim();
    let inner = if trimmed.starts_with('[') && trimmed.ends_with(']') && trimmed.len() >= 2 {
        &trimmed[1..trimmed.len() - 1]
    } else if trimmed.starts_with('(') && trimmed.ends_with(')') && trimmed.len() >= 2 {
        &trimmed[1..trimmed.len() - 1]
    } else {
        return false;
    };

    let norm = collapse_ws(&inner.to_ascii_lowercase());
    const CUES: &[&str] = &[
        "musik",
        "music",
        "applause",
        "tepuk tangan",
        "laughter",
        "tertawa",
        "cheering",
        "sorak",
        "sorak sorai",
        "silence",
        "hening",
        "singing",
        "bernyanyi",
        "nyanyi",
        "humming",
        "clapping",
        "gasp",
        "sigh",
        "groan",
        "cough",
        "snicker",
        "chuckle",
        "bell",
        "noise",
        "suara",
        "audio",
        "sound",
        "sfx",
        "bgm",
        "intro",
        "outro",
        "background music",
        "musik latar",
        "instrumental",
        "foreign",
        "inaudible",
        "unintelligible",
        "crosstalk",
        "cheering and applause",
        "music playing",
        "upbeat music",
    ];
    CUES.iter().any(|&cue| norm == cue)
}

fn clean_non_speech_words(words: Vec<RawWord>) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::with_capacity(words.len());
    let n = words.len();
    let mut i = 0;
    while i < n {
        let raw = words[i].word.trim();
        if raw.is_empty() || raw.chars().all(|c| c.is_whitespace() || is_music_glyph(c)) {
            i += 1;
            continue;
        }

        let opener = raw.chars().next();
        let closer = match opener {
            Some('[') => Some(']'),
            Some('(') => Some(')'),
            _ => None,
        };
        if let Some(cl) = closer {
            if !raw.contains(cl) {
                let mut matched_span = false;
                let mut parts = vec![raw.to_string()];
                let limit = n.min(i + 6);
                for j in (i + 1)..limit {
                    let nxt = words[j].word.trim();
                    parts.push(nxt.to_string());
                    if nxt.contains(cl) {
                        if is_non_speech_cue(&parts.join(" ")) {
                            i = j + 1;
                            matched_span = true;
                        }
                        break;
                    }
                }
                if matched_span {
                    continue;
                }
            }
        }

        if is_non_speech_cue(raw) {
            i += 1;
            continue;
        }

        let stripped = strip_music_glyphs(raw);
        if stripped.is_empty() || is_non_speech_cue(&stripped) {
            i += 1;
            continue;
        }

        out.push(json!({
            "word": stripped,
            "start": words[i].start,
            "end": words[i].end,
        }));
        i += 1;
    }
    out
}

fn parse_json3_data(payload: &Value) -> Vec<RawWord> {
    const MAX_WORD_DURATION: f64 = 0.85;
    let Some(events) = payload.get("events").and_then(|v| v.as_array()) else {
        return Vec::new();
    };

    let mut raw_words: Vec<RawWord> = Vec::new();
    for ev in events {
        let Some(t_start_ms) = ev.get("tStartMs").and_then(|v| v.as_f64()) else {
            continue;
        };
        let Some(segs) = ev.get("segs").and_then(|v| v.as_array()) else {
            continue;
        };
        if segs.is_empty() {
            continue;
        }
        let ev_start = t_start_ms / 1000.0;
        let ev_dur = ev.get("dDurationMs").and_then(|v| v.as_f64()).unwrap_or(0.0) / 1000.0;
        let ev_end = if ev_dur > 0.0 { ev_start + ev_dur } else { ev_start + 1.5 };

        let mut seg_entries: Vec<(f64, String)> = Vec::new();
        for seg in segs {
            let txt_raw = seg
                .get("utf8")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .replace('\n', " ");
            let txt = collapse_ws(&txt_raw);
            if txt.is_empty() {
                continue;
            }
            let offset = seg.get("tOffsetMs").and_then(|v| v.as_f64()).unwrap_or(0.0) / 1000.0;
            seg_entries.push((ev_start + offset, txt));
        }

        for (i, (w_start, chunk_text)) in seg_entries.iter().enumerate() {
            let next_start = seg_entries.get(i + 1).map(|e| e.0).unwrap_or(ev_end);
            let chunk_end = (w_start + 0.08).max(next_start.min(ev_end));
            let tokens: Vec<&str> = chunk_text.split_whitespace().collect();
            if tokens.is_empty() {
                continue;
            }
            let step = (chunk_end - w_start) / (tokens.len() as f64);
            for (j, tok) in tokens.iter().enumerate() {
                let ts = w_start + (j as f64) * step;
                let te = (ts + step).min(ts + MAX_WORD_DURATION);
                raw_words.push(RawWord {
                    word: (*tok).to_string(),
                    start: round3(ts),
                    end: round3((ts + 0.06).max(te)),
                });
            }
        }
    }

    raw_words.sort_by(|a, b| {
        a.start
            .total_cmp(&b.start)
            .then_with(|| a.end.total_cmp(&b.end))
    });

    let len = raw_words.len();
    for idx in 0..len {
        let s = raw_words[idx].start;
        let mut e = raw_words[idx].end.min(s + MAX_WORD_DURATION);
        if idx + 1 < len {
            let next_s = raw_words[idx + 1].start;
            if next_s > s && e > next_s {
                e = next_s;
            }
        }
        if e <= s {
            e = s + 0.08;
        }
        raw_words[idx].start = round3(s);
        raw_words[idx].end = round3(e);
    }
    raw_words
}

fn words_from_srt_segments(segments: &[Value]) -> Vec<RawWord> {
    const MAX_WORD_DURATION: f64 = 0.85;
    let mut words: Vec<RawWord> = Vec::new();
    for seg in segments {
        let text = seg.get("text").and_then(|v| v.as_str()).unwrap_or("");
        let tokens: Vec<&str> = text.split_whitespace().collect();
        if tokens.is_empty() {
            continue;
        }
        let start = seg.get("start").and_then(|v| v.as_f64()).unwrap_or(0.0);
        let end = (start + 0.15).max(seg.get("end").and_then(|v| v.as_f64()).unwrap_or(start));
        let total_weight: f64 = tokens.iter().map(|t| t.chars().count().max(1) as f64).sum();
        let mut cursor = start;
        for tok in tokens {
            let share = (end - start) * ((tok.chars().count().max(1) as f64) / total_weight);
            let w_end = (cursor + share).min(cursor + MAX_WORD_DURATION);
            words.push(RawWord {
                word: tok.to_string(),
                start: round3(cursor),
                end: round3((cursor + 0.06).max(w_end)),
            });
            cursor += share;
        }
    }
    words
}

fn normalize_session_urls(map: &mut Map<String, Value>) {
    let source_url = map
        .get("source_url")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .trim()
        .to_string();
    let url = map
        .get("url")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .trim()
        .to_string();
    if !source_url.is_empty() && url.is_empty() {
        map.insert("url".into(), Value::String(source_url));
    } else if !url.is_empty() && source_url.is_empty() {
        map.insert("source_url".into(), Value::String(url));
    }
}

pub fn load_session_fast(session_dir: &str, sessions_root: &Path) -> Result<Value, String> {
    let (_canon_root, canon_session) = resolve_session_inside_root(session_dir, sessions_root)?;
    let meta_path = canon_session
        .join("session_data.json")
        .to_str()
        .and_then(|s| resolve_file_inside_root(s, &canon_session))
        .ok_or_else(|| format!("Session not found: {session_dir}"))?;
    let raw_meta = fs::read_to_string(&meta_path)
        .map_err(|e| format!("Failed reading session_data.json: {e}"))?;
    let mut data_map: Map<String, Value> = serde_json::from_str(&raw_meta)
        .map_err(|e| format!("Invalid session_data.json: {e}"))?;
    normalize_session_urls(&mut data_map);
    if !data_map.contains_key("session_id") {
        if let Some(name) = canon_session.file_name().and_then(|s| s.to_str()) {
            data_map.insert("session_id".into(), Value::String(name.to_string()));
        }
    }
    if !data_map.contains_key("session_dir") {
        data_map.insert(
            "session_dir".into(),
            Value::String(session_dir.trim().to_string()),
        );
    }

    if let Some(pp) = data_map.get("proxy_path").and_then(|v| v.as_str()) {
        if !pp.trim().is_empty() && !Path::new(pp).is_file() {
            data_map.insert("proxy_path".into(), Value::Null);
        }
    }

    let srt_path = data_map
        .get("srt_path")
        .and_then(|v| v.as_str())
        .and_then(|p| resolve_file_inside_root(p, &canon_session))
        .or_else(|| find_subtitle_file_in_session(&canon_session, &["srt", "vtt"]));

    let segments = match srt_path {
        Some(ref p) => match fs::read_to_string(p) {
            Ok(txt) => parse_srt_text(&txt),
            Err(_) => Vec::new(),
        },
        None => Vec::new(),
    };

    let json3_path = data_map
        .get("json3_path")
        .and_then(|v| v.as_str())
        .and_then(|p| resolve_file_inside_root(p, &canon_session))
        .or_else(|| find_subtitle_file_in_session(&canon_session, &["json3"]));

    let mut raw_words = match json3_path {
        Some(ref p) => match fs::read_to_string(p)
            .ok()
            .and_then(|txt| serde_json::from_str::<Value>(&txt).ok())
        {
            Some(payload) => parse_json3_data(&payload),
            None => Vec::new(),
        },
        None => Vec::new(),
    };
    if raw_words.is_empty() && !segments.is_empty() {
        raw_words = words_from_srt_segments(&segments);
    }
    let words = clean_non_speech_words(raw_words);

    Ok(json!({
        "session": Value::Object(data_map),
        "segments": segments,
        "words": words,
    }))
}

pub fn save_session_highlights_fast(
    session_dir: &str,
    highlights: Vec<Value>,
    sessions_root: &Path,
) -> Result<Value, String> {
    let _guard = session_write_lock().lock().unwrap_or_else(|e| e.into_inner());
    let (_canon_root, canon_session) = resolve_session_inside_root(session_dir, sessions_root)?;
    let meta_path = canon_session
        .join("session_data.json")
        .to_str()
        .and_then(|s| resolve_file_inside_root(s, &canon_session))
        .ok_or_else(|| format!("Session not found: {session_dir}"))?;

    let raw_meta = fs::read_to_string(&meta_path)
        .map_err(|e| format!("Failed reading session_data.json: {e}"))?;
    let mut data_map: Map<String, Value> = serde_json::from_str(&raw_meta)
        .map_err(|e| format!("Invalid session_data.json: {e}"))?;
    normalize_session_urls(&mut data_map);

    if !data_map.contains_key("session_id") {
        if let Some(name) = canon_session.file_name().and_then(|s| s.to_str()) {
            data_map.insert("session_id".into(), Value::String(name.to_string()));
        }
    }
    if !data_map.contains_key("session_dir") {
        data_map.insert(
            "session_dir".into(),
            Value::String(session_dir.trim().to_string()),
        );
    }

    let now_secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let highlight_count = highlights.len();
    data_map.insert("highlights".into(), Value::Array(highlights));
    data_map.insert("updated_at".into(), Value::Number(now_secs.into()));
    if !data_map.contains_key("created_at") {
        data_map.insert("created_at".into(), Value::Number(now_secs.into()));
    }

    let saved_dir = data_map
        .get("session_dir")
        .and_then(|v| v.as_str())
        .unwrap_or(session_dir.trim())
        .to_string();

    let pretty = serde_json::to_string_pretty(&Value::Object(data_map))
        .map_err(|e| format!("Failed serializing session_data.json: {e}"))?;
    crate::config_store::atomic_write_text(&meta_path, &pretty)?;

    Ok(json!({
        "saved": true,
        "session_dir": saved_dir,
        "highlight_count": highlight_count,
        "updated_at": now_secs,
    }))
}

#[derive(Default, Deserialize)]
#[serde(default)]
struct SessionSummaryMeta {
    video_id: String,
    source_url: String,
    url: String,
    title: String,
    channel: String,
    thumbnail: String,
    duration: f64,
    proxy_path: Value,
    highlights: Vec<serde::de::IgnoredAny>,
    created_at: Option<u64>,
    updated_at: Option<u64>,
}

pub fn list_sessions_fast(sessions_root: &Path) -> Result<Value, String> {
    if !sessions_root.is_dir() {
        return Ok(json!({ "sessions": [] }));
    }

    let mut entries: Vec<(u64, PathBuf)> = fs::read_dir(sessions_root)
        .map_err(|e| format!("Failed reading sessions directory: {e}"))?
        .flatten()
        .filter_map(|e| {
            let ft = e.file_type().ok()?;
            if ft.is_symlink() || !ft.is_dir() {
                return None;
            }
            let mtime = e
                .metadata()
                .and_then(|m| m.modified())
                .ok()
                .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                .map(|d| d.as_secs())
                .unwrap_or(0);
            Some((mtime, e.path()))
        })
        .collect();

    entries.sort_by(|a, b| b.0.cmp(&a.0));

    let mut sessions: Vec<Value> = Vec::with_capacity(entries.len());
    for (dir_mtime, entry) in entries {
        let meta_path = entry.join("session_data.json");
        let Ok(raw_meta) = fs::read_to_string(&meta_path) else {
            continue;
        };
        let Ok(meta) = serde_json::from_str::<SessionSummaryMeta>(&raw_meta) else {
            continue;
        };

        let clips_dir = entry.join("clips");
        let clip_count = fs::read_dir(&clips_dir)
            .ok()
            .map(|rd| {
                rd.flatten()
                    .filter(|c| {
                        c.file_type()
                            .map(|ft| !ft.is_symlink() && ft.is_dir())
                            .unwrap_or(false)
                            && c.path().join("master.mp4").is_file()
                    })
                    .count()
            })
            .unwrap_or(0);

        let entry_name = entry
            .file_name()
            .and_then(|s| s.to_str())
            .unwrap_or("")
            .to_string();
        let source_url = if !meta.source_url.trim().is_empty() {
            meta.source_url
        } else {
            meta.url
        };
        let title = if !meta.title.trim().is_empty() {
            meta.title
        } else {
            entry_name.clone()
        };

        sessions.push(json!({
            "session_id": entry_name,
            "session_dir": entry.to_string_lossy(),
            "video_id": meta.video_id,
            "source_url": source_url,
            "title": title,
            "channel": meta.channel,
            "thumbnail": meta.thumbnail,
            "duration": meta.duration,
            "proxy_path": meta.proxy_path,
            "highlight_count": meta.highlights.len(),
            "clip_count": clip_count,
            "created_at": meta.created_at.unwrap_or(dir_mtime),
            "updated_at": meta.updated_at.unwrap_or(dir_mtime),
        }));
    }

    Ok(json!({ "sessions": sessions }))
}

pub fn list_clips_fast(sessions_root: &Path) -> Result<Value, String> {
    if !sessions_root.is_dir() {
        return Ok(json!({ "clips": [] }));
    }

    let mut clips: Vec<Map<String, Value>> = Vec::new();
    let session_dirs = fs::read_dir(sessions_root)
        .map_err(|e| format!("Failed reading sessions directory: {e}"))?;

    for s_entry in session_dirs.flatten() {
        if !s_entry
            .file_type()
            .map(|ft| !ft.is_symlink() && ft.is_dir())
            .unwrap_or(false)
        {
            continue;
        }
        let clips_dir = s_entry.path().join("clips");
        let Ok(clip_entries) = fs::read_dir(&clips_dir) else {
            continue;
        };
        for c_entry in clip_entries.flatten() {
            if !c_entry
                .file_type()
                .map(|ft| !ft.is_symlink() && ft.is_dir())
                .unwrap_or(false)
            {
                continue;
            }
            let cdir = c_entry.path();
            let master = cdir.join("master.mp4");
            let Ok(master_meta) = fs::metadata(&master) else {
                continue;
            };
            if !master_meta.is_file() {
                continue;
            }
            let meta_file = cdir.join("data.json");
            let Ok(raw_meta) = fs::read_to_string(&meta_file) else {
                continue;
            };
            let Ok(mut meta_map) = serde_json::from_str::<Map<String, Value>>(&raw_meta) else {
                continue;
            };
            meta_map.insert(
                "video_path".into(),
                Value::String(master.to_string_lossy().into_owned()),
            );
            meta_map.insert(
                "clip_dir".into(),
                Value::String(cdir.to_string_lossy().into_owned()),
            );
            meta_map.insert(
                "file_size_bytes".into(),
                Value::Number(master_meta.len().into()),
            );
            let thumb = cdir.join("thumb.jpg");
            meta_map.insert(
                "thumbnail_path".into(),
                if thumb.is_file() {
                    Value::String(thumb.to_string_lossy().into_owned())
                } else {
                    Value::Null
                },
            );
            clips.push(meta_map);
        }
    }

    clips.sort_by(|a, b| {
        let ca = a.get("created_at").and_then(|v| v.as_i64()).unwrap_or(0);
        let cb = b.get("created_at").and_then(|v| v.as_i64()).unwrap_or(0);
        cb.cmp(&ca)
    });

    Ok(json!({
        "clips": clips.into_iter().map(Value::Object).collect::<Vec<_>>()
    }))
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

    #[test]
    fn load_session_fast_reads_session_json_srt_and_json3_words_without_sidecar() {
        let tmp = std::env::temp_dir().join(format!("larc_sess_fast_{}", uuid::Uuid::new_v4()));
        let sessions_root = tmp.join("sessions");
        let sdir = sessions_root.join("20261208_vid123");
        let thumbs_dir = sdir.join("thumbs");
        fs::create_dir_all(&thumbs_dir).unwrap();

        let srt_path = sdir.join("subtitles.srt");
        fs::write(
            &srt_path,
            "1\n00:00:01,000 --> 00:00:03,500\nHalo dunia\n\n2\n00:00:04,000 --> 00:00:06,200\nIni tes cepat\n",
        )
        .unwrap();

        let json3_path = sdir.join("subtitles.json3");
        let json3_payload = serde_json::json!({
            "events": [
                {
                    "tStartMs": 200,
                    "dDurationMs": 500,
                    "segs": [{ "utf8": "[Musik]", "tOffsetMs": 0 }]
                },
                {
                    "tStartMs": 1000,
                    "dDurationMs": 2500,
                    "segs": [
                        { "utf8": "Halo", "tOffsetMs": 0 },
                        { "utf8": " [Music]", "tOffsetMs": 400 },
                        { "utf8": " dunia", "tOffsetMs": 800 },
                        { "utf8": " ♪", "tOffsetMs": 1200 }
                    ]
                },
                {
                    "tStartMs": 4000,
                    "dDurationMs": 2200,
                    "segs": [
                        { "utf8": "[Tepuk tangan]", "tOffsetMs": 0 },
                        { "utf8": " Ini", "tOffsetMs": 500 },
                        { "utf8": " tes", "tOffsetMs": 900 },
                        { "utf8": " cepat", "tOffsetMs": 1300 }
                    ]
                }
            ]
        });
        fs::write(&json3_path, serde_json::to_string(&json3_payload).unwrap()).unwrap();

        let proxy_path = sdir.join("proxy.mp4");
        fs::write(&proxy_path, b"proxy").unwrap();
        let thumb_path = thumbs_dir.join("thumb_01.jpg");
        fs::write(&thumb_path, b"jpg").unwrap();

        let session_json = serde_json::json!({
            "session_id": "20261208_vid123",
            "session_dir": sdir.to_string_lossy(),
            "video_id": "vid123",
            "source_type": "url",
            "source_url": "https://www.youtube.com/watch?v=vid123",
            "title": "Fast Session Demo",
            "channel": "Demo Channel",
            "duration": 180.0,
            "srt_path": srt_path.to_string_lossy(),
            "json3_path": json3_path.to_string_lossy(),
            "proxy_path": proxy_path.to_string_lossy(),
            "thumbs": [thumb_path.to_string_lossy()],
            "highlights": [
                {
                    "id": "hl_1",
                    "title": "Opening Hook",
                    "description": "Strong start",
                    "hook_text": "Wait for it",
                    "virality_score": 9,
                    "start_seconds": 1.0,
                    "end_seconds": 35.0,
                    "start_time": "00:00:01,000",
                    "end_time": "00:00:35,000"
                }
            ]
        });
        fs::write(
            sdir.join("session_data.json"),
            serde_json::to_string_pretty(&session_json).unwrap(),
        )
        .unwrap();

        let loaded = load_session_fast(&sdir.to_string_lossy(), &sessions_root).unwrap();
        assert_eq!(loaded["session"]["title"], "Fast Session Demo");
        assert_eq!(loaded["session"]["url"], "https://www.youtube.com/watch?v=vid123");
        assert_eq!(loaded["session"]["proxy_path"], proxy_path.to_string_lossy().as_ref());
        assert_eq!(loaded["session"]["thumbs"].as_array().unwrap().len(), 1);
        assert_eq!(loaded["session"]["highlights"].as_array().unwrap().len(), 1);
        assert_eq!(loaded["segments"].as_array().unwrap().len(), 2);
        assert_eq!(loaded["segments"][0]["text"], "Halo dunia");

        let words: Vec<&str> = loaded["words"]
            .as_array()
            .unwrap()
            .iter()
            .map(|w| w["word"].as_str().unwrap())
            .collect();
        assert_eq!(words, vec!["Halo", "dunia", "Ini", "tes", "cepat"]);

        // Security check: arbitrary directory outside sessions_root must be rejected
        let outside = tmp.join("outside_secret");
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("session_data.json"), "{}").unwrap();
        assert!(load_session_fast(&outside.to_string_lossy(), &sessions_root).is_err());

        // list_sessions_fast & list_clips_fast
        let clip_dir = sdir.join("clips").join("clip_01");
        fs::create_dir_all(&clip_dir).unwrap();
        fs::write(clip_dir.join("master.mp4"), b"mp4bytes").unwrap();
        fs::write(clip_dir.join("thumb.jpg"), b"jpgbytes").unwrap();
        fs::write(
            clip_dir.join("data.json"),
            serde_json::to_string(&serde_json::json!({
                "id": "20261208_vid123__clip_01",
                "session_id": "20261208_vid123",
                "title": "Opening Hook",
                "reframe_mode": "streamer_split",
                "created_at": 1700000000
            }))
            .unwrap(),
        )
        .unwrap();

        let listed_sessions = list_sessions_fast(&sessions_root).unwrap();
        assert_eq!(listed_sessions["sessions"].as_array().unwrap().len(), 1);
        assert_eq!(listed_sessions["sessions"][0]["clip_count"], 1);

        let listed_clips = list_clips_fast(&sessions_root).unwrap();
        assert_eq!(listed_clips["clips"].as_array().unwrap().len(), 1);
        assert_eq!(listed_clips["clips"][0]["reframe_mode"], "streamer_split");

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn save_session_highlights_fast_updates_atomically_preserves_metadata_and_rejects_outside_root() {
        let tmp = std::env::temp_dir().join(format!("larc_sess_save_{}", uuid::Uuid::new_v4()));
        let sessions_root = tmp.join("sessions");
        let sdir = sessions_root.join("20261208_trimfast");
        let thumbs_dir = sdir.join("thumbs");
        fs::create_dir_all(&thumbs_dir).unwrap();

        let srt_path = sdir.join("subtitles.srt");
        let json3_path = sdir.join("subtitles.json3");
        let proxy_path = sdir.join("proxy.mp4");
        let thumb_path = thumbs_dir.join("thumb_01.jpg");
        fs::write(&srt_path, "1\n00:00:01,000 --> 00:00:03,000\nHi\n").unwrap();
        fs::write(&json3_path, r#"{"events":[]}"#).unwrap();
        fs::write(&proxy_path, b"proxy").unwrap();
        fs::write(&thumb_path, b"jpg").unwrap();

        let initial_session = serde_json::json!({
            "session_id": "20261208_trimfast",
            "session_dir": sdir.to_string_lossy(),
            "video_id": "vid_fast_trim",
            "source_url": "https://www.youtube.com/watch?v=vid_fast_trim",
            "title": "Trim Fast Demo",
            "srt_path": srt_path.to_string_lossy(),
            "json3_path": json3_path.to_string_lossy(),
            "proxy_path": proxy_path.to_string_lossy(),
            "thumbs": [thumb_path.to_string_lossy()],
            "highlights": [
                {
                    "id": "hl_1",
                    "title": "Old",
                    "start_seconds": 10.0,
                    "end_seconds": 40.0
                }
            ]
        });
        fs::write(
            sdir.join("session_data.json"),
            serde_json::to_string_pretty(&initial_session).unwrap(),
        )
        .unwrap();

        let updated = vec![serde_json::json!({
            "id": "hl_1",
            "title": "Trimmed Hook",
            "start_seconds": 4.5,
            "end_seconds": 44.5,
            "ai_start_seconds": 10.0,
            "ai_end_seconds": 40.0,
            "selected": false
        })];

        let saved = save_session_highlights_fast(&sdir.to_string_lossy(), updated, &sessions_root)
            .unwrap();
        assert_eq!(saved["saved"], true);
        assert_eq!(saved["highlight_count"], 1);

        let reloaded = load_session_fast(&sdir.to_string_lossy(), &sessions_root).unwrap();
        assert_eq!(reloaded["session"]["video_id"], "vid_fast_trim");
        assert_eq!(reloaded["session"]["srt_path"], srt_path.to_string_lossy().as_ref());
        assert_eq!(reloaded["session"]["json3_path"], json3_path.to_string_lossy().as_ref());
        assert_eq!(reloaded["session"]["proxy_path"], proxy_path.to_string_lossy().as_ref());
        assert_eq!(reloaded["session"]["thumbs"].as_array().unwrap().len(), 1);
        assert_eq!(reloaded["session"]["highlights"][0]["title"], "Trimmed Hook");
        assert_eq!(reloaded["session"]["highlights"][0]["start_seconds"], 4.5);
        assert_eq!(reloaded["session"]["highlights"][0]["end_seconds"], 44.5);
        assert_eq!(reloaded["session"]["highlights"][0]["selected"], false);

        // No stray .tmp files left behind
        let has_tmp = fs::read_dir(&sdir)
            .unwrap()
            .flatten()
            .any(|e| e.file_name().to_string_lossy().contains(".tmp"));
        assert!(!has_tmp, "Stray temp file left in session directory");

        // Outside sessions_root must be rejected
        let outside = tmp.join("outside_write");
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("session_data.json"), r#"{"video_id":"x","highlights":[]}"#).unwrap();
        let err = save_session_highlights_fast(
            &outside.to_string_lossy(),
            vec![serde_json::json!({"id": "evil"})],
            &sessions_root,
        )
        .unwrap_err();
        assert!(err.to_lowercase().contains("access denied") || err.to_lowercase().contains("outside"));
        let outside_raw = fs::read_to_string(outside.join("session_data.json")).unwrap();
        assert!(outside_raw.contains(r#""highlights":[]"#));

        // sessions_root itself must also be rejected
        assert!(save_session_highlights_fast(
            &sessions_root.to_string_lossy(),
            vec![serde_json::json!({"id": "evil_root"})],
            &sessions_root,
        )
        .is_err());

        let _ = fs::remove_dir_all(&tmp);
    }
}
