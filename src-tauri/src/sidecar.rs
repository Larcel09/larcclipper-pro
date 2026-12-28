use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::BufRead;
#[cfg(not(test))]
use std::io::{BufReader, Read, Write};
use std::path::PathBuf;
#[cfg(not(test))]
use std::process::{Command, Stdio};
use std::sync::{Mutex, OnceLock};
#[cfg(not(test))]
use tauri::{AppHandle, Emitter};

#[cfg(all(windows, not(test)))]
use std::os::windows::io::AsRawHandle;
#[cfg(all(windows, not(test)))]
use std::os::windows::process::CommandExt;

#[cfg(all(windows, not(test)))]
const CREATE_NO_WINDOW: u32 = 0x08000000;

/// Map sidecar RPC command names to cancellation job groups.
pub fn command_job_tag(command: &str) -> &'static str {
    match command.trim().to_ascii_lowercase().as_str() {
        "analyze_video" | "get_subtitles" => "analyze",
        "process_selected_highlights" => "render",
        "download_proxy" => "proxy",
        "download_dependency" => "dependency",
        "youtube_upload_clip" | "youtube_confirm_login" => "youtube",
        _ => "general",
    }
}

/// Map sidecar streaming event names to Tauri IPC event channels.
pub fn map_sidecar_event_channel(event_name: &str) -> &'static str {
    match event_name {
        "log" => "sidecar:log",
        "progress" => "sidecar:progress",
        "dependency_progress" => "dependency:progress",
        "clip_progress" => "render:progress",
        "youtube_progress" => "youtube:progress",
        _ => "sidecar:event",
    }
}

fn active_pids_map() -> &'static Mutex<HashMap<u32, String>> {
    static MAP: OnceLock<Mutex<HashMap<u32, String>>> = OnceLock::new();
    MAP.get_or_init(|| Mutex::new(HashMap::new()))
}

pub fn register_active_pid(pid: u32, tag: &str) {
    if let Ok(mut guard) = active_pids_map().lock() {
        guard.insert(pid, tag.to_string());
    }
}

pub fn unregister_active_pid(pid: u32) {
    if let Ok(mut guard) = active_pids_map().lock() {
        guard.remove(&pid);
    }
}

pub fn take_matching_pids(tag: Option<&str>) -> Vec<u32> {
    let filter = tag.map(|s| s.trim()).filter(|s| !s.is_empty());
    let mut guard = match active_pids_map().lock() {
        Ok(g) => g,
        Err(poisoned) => poisoned.into_inner(),
    };
    let pids: Vec<u32> = guard
        .iter()
        .filter(|(_, t)| match filter {
            Some(f) => t.as_str() == f,
            None => true,
        })
        .map(|(&pid, _)| pid)
        .collect();
    for pid in &pids {
        guard.remove(pid);
    }
    pids
}

#[cfg(windows)]
mod win_job {
    #[cfg(not(test))]
    use std::ffi::c_void;

    #[repr(C)]
    #[derive(Default)]
    pub struct JobObjectBasicLimitInformation {
        pub per_process_user_time_limit: i64,
        pub per_job_user_time_limit: i64,
        pub limit_flags: u32,
        pub minimum_working_set_size: usize,
        pub maximum_working_set_size: usize,
        pub active_process_limit: u32,
        pub affinity: usize,
        pub priority_class: u32,
        pub scheduling_class: u32,
    }

    #[repr(C)]
    #[derive(Default)]
    pub struct IoCounters {
        pub read_operation_count: u64,
        pub write_operation_count: u64,
        pub other_operation_count: u64,
        pub read_transfer_count: u64,
        pub write_transfer_count: u64,
        pub other_transfer_count: u64,
    }

    #[repr(C)]
    #[derive(Default)]
    pub struct JobObjectExtendedLimitInformation {
        pub basic_limit_information: JobObjectBasicLimitInformation,
        pub io_info: IoCounters,
        pub process_memory_limit: usize,
        pub job_memory_limit: usize,
        pub peak_process_memory_used: usize,
        pub peak_job_memory_used: usize,
    }

    #[cfg(target_pointer_width = "64")]
    const _: () = assert!(std::mem::size_of::<JobObjectExtendedLimitInformation>() == 144);

    #[cfg(not(test))]
    const JOB_OBJECT_EXTENDED_LIMIT_INFO_CLASS: u32 = 9;
    #[cfg(not(test))]
    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x0000_2000;

    #[cfg(not(test))]
    #[link(name = "kernel32")]
    extern "system" {
        fn CreateJobObjectW(lp_job_attributes: *mut c_void, lp_name: *const u16) -> *mut c_void;
        fn SetInformationJobObject(
            h_job: *mut c_void,
            job_object_info_class: u32,
            lp_job_object_info: *const c_void,
            cb_job_object_info_length: u32,
        ) -> i32;
        fn AssignProcessToJobObject(h_job: *mut c_void, h_process: *mut c_void) -> i32;
        fn CloseHandle(h_object: *mut c_void) -> i32;
    }

    #[cfg(not(test))]
    struct JobHandle(usize);

    #[cfg(not(test))]
    fn global_job_handle() -> Option<*mut c_void> {
        static JOB: std::sync::OnceLock<Option<JobHandle>> = std::sync::OnceLock::new();
        let stored = JOB.get_or_init(|| unsafe {
            let h = CreateJobObjectW(std::ptr::null_mut(), std::ptr::null());
            if h.is_null() {
                return None;
            }
            let mut info = JobObjectExtendedLimitInformation::default();
            info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let ok = SetInformationJobObject(
                h,
                JOB_OBJECT_EXTENDED_LIMIT_INFO_CLASS,
                (&info as *const JobObjectExtendedLimitInformation).cast::<c_void>(),
                std::mem::size_of::<JobObjectExtendedLimitInformation>() as u32,
            );
            if ok == 0 {
                CloseHandle(h);
                return None;
            }
            Some(JobHandle(h as usize))
        });
        stored.as_ref().map(|j| j.0 as *mut c_void)
    }

    #[cfg(not(test))]
    pub fn assign_process(raw_handle: *mut c_void) {
        if let Some(job) = global_job_handle() {
            unsafe {
                let _ = AssignProcessToJobObject(job, raw_handle);
            }
        }
    }
}

#[cfg(all(windows, not(test)))]
fn system32_exe(name: &str) -> PathBuf {
    let sys_root = std::env::var_os("SystemRoot")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(r"C:\Windows"));
    let full = sys_root.join("System32").join(name);
    if full.is_file() {
        full
    } else {
        PathBuf::from(name)
    }
}

/// Terminate active Python sidecar processes (and their child FFmpeg/yt-dlp trees) matching `tag`.
#[cfg(not(test))]
pub fn cancel_sidecar_jobs(tag: Option<&str>) -> usize {
    let pids = take_matching_pids(tag);
    for &pid in &pids {
        #[cfg(windows)]
        {
            let mut killer = Command::new(system32_exe("taskkill.exe"));
            killer.args(["/F", "/T", "/PID", &pid.to_string()]);
            killer.creation_flags(CREATE_NO_WINDOW);
            let _ = killer.status();
        }
        #[cfg(unix)]
        {
            let _ = Command::new("kill")
                .args(["-TERM", &pid.to_string()])
                .status();
        }
    }
    pids.len()
}

#[derive(Debug, Clone)]
pub enum SidecarTarget {
    FrozenBinary(PathBuf),
    PythonModule { python: String, workdir: PathBuf },
    MissingFrozen(PathBuf),
}

fn compute_sidecar_target() -> SidecarTarget {
    let mut expected_frozen = PathBuf::from(sidecar_exe_name());
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            expected_frozen = dir.join("sidecar").join(sidecar_exe_name());
            let candidates = [
                expected_frozen.clone(),
                dir.join(sidecar_exe_name()),
                dir.join("binaries").join(sidecar_exe_name()),
            ];
            for cand in candidates {
                if cand.is_file() {
                    return SidecarTarget::FrozenBinary(cand);
                }
            }
        }
    }

    // Production release builds fail closed instead of executing arbitrary PATH `python`.
    #[cfg(all(not(debug_assertions), not(test)))]
    {
        return SidecarTarget::MissingFrozen(expected_frozen);
    }

    // Walk up from current dir / exe dir to locate repo root containing `larcclipper_core/`
    #[cfg(any(debug_assertions, test))]
    {
        let _ = expected_frozen;
        let mut search_roots = Vec::new();
        if let Ok(cwd) = std::env::current_dir() {
            search_roots.push(cwd);
        }
        if let Ok(exe) = std::env::current_exe() {
            if let Some(parent) = exe.parent() {
                search_roots.push(parent.to_path_buf());
            }
        }

        for root in search_roots {
            let mut cursor = Some(root.as_path());
            while let Some(dir) = cursor {
                if dir.join("larcclipper_core").join("sidecar.py").is_file() {
                    return SidecarTarget::PythonModule {
                        python: std::env::var("LARCCLIPPER_PYTHON")
                            .unwrap_or_else(|_| "python".into()),
                        workdir: dir.to_path_buf(),
                    };
                }
                cursor = dir.parent();
            }
        }

        SidecarTarget::PythonModule {
            python: std::env::var("LARCCLIPPER_PYTHON").unwrap_or_else(|_| "python".into()),
            workdir: std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")),
        }
    }
}

/// Resolve frozen sidecar next to executable first (`sidecar/larcclipper-sidecar.exe`
/// or `larcclipper-sidecar.exe`), falling back to `python -m larcclipper_core.sidecar` in dev.
pub fn resolve_sidecar_target() -> SidecarTarget {
    static CACHED: OnceLock<SidecarTarget> = OnceLock::new();
    CACHED.get_or_init(compute_sidecar_target).clone()
}

pub fn sidecar_mode_label() -> String {
    match resolve_sidecar_target() {
        SidecarTarget::FrozenBinary(p) => format!("frozen ({})", p.display()),
        SidecarTarget::PythonModule { python, .. } => format!("python ({python})"),
        SidecarTarget::MissingFrozen(p) => format!("missing ({})", p.display()),
    }
}

fn sidecar_exe_name() -> &'static str {
    if cfg!(windows) {
        "larcclipper-sidecar.exe"
    } else {
        "larcclipper-sidecar"
    }
}

#[derive(Debug, PartialEq)]
pub enum SidecarMessage {
    Event { name: String, data: Value },
    Response { id: Option<String>, result: Result<Value, String> },
    RawLog(String),
}

pub fn parse_sidecar_line(line: &str) -> Option<SidecarMessage> {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return None;
    }
    let parsed: Value = match serde_json::from_str(trimmed) {
        Ok(v) => v,
        Err(_) => return Some(SidecarMessage::RawLog(trimmed.to_string())),
    };
    let Value::Object(mut map) = parsed else {
        return None;
    };
    let msg_type = map
        .get("type")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    if msg_type == "event" {
        let ev_name = map
            .remove("event")
            .and_then(|v| v.as_str().map(str::to_string))
            .unwrap_or_else(|| "log".to_string());
        let data = map.remove("data").unwrap_or_else(|| json!({}));
        return Some(SidecarMessage::Event { name: ev_name, data });
    }
    if msg_type == "response" {
        let id = map
            .remove("id")
            .and_then(|v| v.as_str().map(str::to_string));
        let ok = map.get("ok").and_then(|v| v.as_bool()).unwrap_or(false);
        let result = if ok {
            Ok(map.remove("data").unwrap_or_else(|| json!({})))
        } else {
            let err = map
                .remove("error")
                .and_then(|v| v.as_str().map(str::to_string))
                .unwrap_or_else(|| "Sidecar command failed".to_string());
            Err(err)
        };
        return Some(SidecarMessage::Response { id, result });
    }
    None
}

pub fn redact_secrets_in_text(text: &str, secrets: &[String]) -> String {
    let mut out = text.to_string();
    for secret in secrets {
        if secret.len() >= 6 && out.contains(secret.as_str()) {
            out = out.replace(secret.as_str(), "[REDACTED]");
        }
    }
    out
}

#[cfg(not(test))]
fn collect_param_secrets(params: &Value) -> Vec<String> {
    let mut out = Vec::new();
    if let Value::Object(map) = params {
        for key in ["api_key", "elevenlabs_api_key"] {
            if let Some(s) = map.get(key).and_then(|v| v.as_str()) {
                let trimmed = s.trim();
                if trimmed.len() >= 6 {
                    out.push(trimmed.to_string());
                }
            }
        }
    }
    out
}

/// Read lines using lossy UTF-8 decoding so non-UTF8 bytes from native C/C++ libraries
/// (OpenCV, MediaPipe, TFLite) never abort the stdout pipe loop early.
pub fn read_lossy_lines<R: BufRead>(mut reader: R, mut on_line: impl FnMut(&str)) {
    let mut raw = Vec::with_capacity(512);
    loop {
        raw.clear();
        match reader.read_until(b'\n', &mut raw) {
            Ok(0) => break,
            Ok(_) => {
                let line = String::from_utf8_lossy(&raw);
                on_line(&line);
            }
            Err(_) => break,
        }
    }
}

/// Execute a Python sidecar command synchronously on a blocking thread, forwarding
/// streaming events (`log`, `progress`, `dependency_progress`, `clip_progress`, `youtube_progress`) to Tauri.
#[cfg(not(test))]
pub fn call_sidecar_blocking(
    app: Option<&AppHandle>,
    command: &str,
    params: Value,
) -> Result<Value, String> {
    let secrets = collect_param_secrets(&params);
    let target = resolve_sidecar_target();
    let mut cmd = match target {
        SidecarTarget::FrozenBinary(ref path) => Command::new(path),
        SidecarTarget::PythonModule {
            ref python,
            ref workdir,
        } => {
            let mut c = Command::new(python);
            c.args(["-m", "larcclipper_core.sidecar"]);
            c.current_dir(workdir);
            c
        }
        SidecarTarget::MissingFrozen(ref expected) => {
            return Err(format!(
                "Frozen Python sidecar is missing at '{}'. Please reinstall or update LarcClipper Pro.",
                expected.display()
            ));
        }
    };

    cmd.stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONUTF8", "1")
        .env("LARCCLIPPER_BIN_DIR", crate::config_store::default_binaries_dir());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child = cmd
        .spawn()
        .map_err(|e| format!("Failed to start Python sidecar ({command}): {e}"))?;

    #[cfg(windows)]
    win_job::assign_process(child.as_raw_handle());

    let child_pid = child.id();
    let job_tag = command_job_tag(command);
    register_active_pid(child_pid, job_tag);

    let req_id = uuid::Uuid::new_v4().to_string();
    let req_payload = json!({
        "id": req_id,
        "command": command,
        "params": params,
    });

    if let Some(mut stdin) = child.stdin.take() {
        let write_res = serde_json::to_writer(&mut stdin, &req_payload)
            .map_err(|e| format!("Failed serializing request to sidecar: {e}"))
            .and_then(|_| {
                stdin
                    .write_all(b"\n")
                    .and_then(|_| stdin.flush())
                    .map_err(|e| format!("Failed writing request to sidecar: {e}"))
            });
        drop(stdin);
        if let Err(err) = write_res {
            unregister_active_pid(child_pid);
            let _ = child.kill();
            let _ = child.wait();
            return Err(redact_secrets_in_text(&err, &secrets));
        }
    }

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "Sidecar stdout pipe unavailable".to_string())?;
    let stderr = child.stderr.take();

    // Capture up to 64 KB of stderr AND keep draining to EOF so native libs (MediaPipe/OpenCV)
    // never crash with BrokenPipeError when emitting verbose warnings on long renders.
    let stderr_handle = std::thread::spawn(move || {
        let mut raw = Vec::new();
        if let Some(mut se) = stderr {
            let mut limited = (&mut se).take(65_536);
            let _ = limited.read_to_end(&mut raw);
            let _ = std::io::copy(&mut se, &mut std::io::sink());
        }
        String::from_utf8_lossy(&raw).into_owned()
    });

    let mut final_result: Option<Result<Value, String>> = None;
    let reader = BufReader::with_capacity(64 * 1024, stdout);
    read_lossy_lines(reader, |line| match parse_sidecar_line(line) {
        Some(SidecarMessage::RawLog(trimmed)) => {
            if let Some(handle) = app {
                let safe_msg = redact_secrets_in_text(&trimmed, &secrets);
                let _ = handle.emit("sidecar:log", json!({ "message": safe_msg }));
            }
        }
        Some(SidecarMessage::Event { name, mut data }) => {
            if !secrets.is_empty() {
                if let Some(msg) = data.get("message").and_then(|v| v.as_str()) {
                    let safe_msg = redact_secrets_in_text(msg, &secrets);
                    if let Some(obj) = data.as_object_mut() {
                        obj.insert("message".into(), Value::String(safe_msg));
                    }
                }
            }
            if let Some(handle) = app {
                let channel = map_sidecar_event_channel(name.as_str());
                let _ = handle.emit(channel, data);
            }
        }
        Some(SidecarMessage::Response { id, result }) => {
            if id.is_none() || id.as_deref() == Some(req_id.as_str()) {
                final_result = Some(result.map_err(|e| redact_secrets_in_text(&e, &secrets)));
            }
        }
        None => {}
    });

    let status = child.wait().map_err(|e| {
        unregister_active_pid(child_pid);
        e.to_string()
    })?;
    unregister_active_pid(child_pid);
    let stderr_text = redact_secrets_in_text(&stderr_handle.join().unwrap_or_default(), &secrets);

    if let Some(res) = final_result {
        return res;
    }

    Err(format!(
        "Python sidecar exited without response (code {:?}): {}",
        status.code(),
        stderr_text.trim()
    ))
}

#[cfg(not(test))]
pub async fn call_sidecar(
    app: AppHandle,
    command: String,
    params: Value,
) -> Result<Value, String> {
    tokio::task::spawn_blocking(move || call_sidecar_blocking(Some(&app), &command, params))
        .await
        .map_err(|e| format!("Sidecar task join error: {e}"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn lossy_reader_survives_non_utf8_bytes_and_parses_final_response() {
        let mut raw = Vec::new();
        raw.extend_from_slice(b"cv2 warn: C:\\Users\\Ren\xe9\\video.mp4\n");
        raw.extend_from_slice(
            br#"{"type":"event","id":"r1","event":"log","data":{"message":"ok"}}"#,
        );
        raw.push(b'\n');
        raw.extend_from_slice(
            br#"{"type":"response","id":"r1","ok":true,"data":{"status":"ok"}}"#,
        );
        raw.push(b'\n');

        let mut logs = 0usize;
        let mut events = 0usize;
        let mut response: Option<Result<Value, String>> = None;

        read_lossy_lines(Cursor::new(raw), |line| match parse_sidecar_line(line) {
            Some(SidecarMessage::RawLog(_)) => logs += 1,
            Some(SidecarMessage::Event { .. }) => events += 1,
            Some(SidecarMessage::Response { result, .. }) => response = Some(result),
            None => {}
        });

        assert_eq!(logs, 1);
        assert_eq!(events, 1);
        assert_eq!(
            response.unwrap().unwrap().get("status").and_then(|v| v.as_str()),
            Some("ok")
        );
    }

    #[test]
    fn active_pid_registry_tracks_and_filters_by_job_tag() {
        assert_eq!(command_job_tag("analyze_video"), "analyze");
        assert_eq!(command_job_tag("process_selected_highlights"), "render");
        assert_eq!(command_job_tag("download_proxy"), "proxy");
        assert_eq!(command_job_tag("youtube_upload_clip"), "youtube");
        assert_eq!(command_job_tag("youtube_confirm_login"), "youtube");
        assert_eq!(map_sidecar_event_channel("youtube_progress"), "youtube:progress");

        register_active_pid(90001, "render");
        register_active_pid(90002, "analyze");

        let render_pids = take_matching_pids(Some("render"));
        assert!(render_pids.contains(&90001));
        assert!(!render_pids.contains(&90002));

        let remaining = take_matching_pids(Some("analyze"));
        assert!(remaining.contains(&90002));
        unregister_active_pid(90002);
    }
}
