#[cfg(not(test))]
use serde_json::{json, Value};
#[cfg(not(test))]
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
#[cfg(not(test))]
use std::process::{Command, Stdio};
#[cfg(not(test))]
use tauri::{AppHandle, Emitter};

#[cfg(all(windows, not(test)))]
use std::os::windows::process::CommandExt;

#[cfg(all(windows, not(test)))]
const CREATE_NO_WINDOW: u32 = 0x08000000;

#[derive(Debug, Clone)]
pub enum SidecarTarget {
    FrozenBinary(PathBuf),
    PythonModule { python: String, workdir: PathBuf },
}

/// Resolve frozen sidecar next to executable first (`sidecar/larcclipper-sidecar.exe`
/// or `larcclipper-sidecar.exe`), falling back to `python -m larcclipper_core.sidecar` in dev.
pub fn resolve_sidecar_target() -> SidecarTarget {
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidates = [
                dir.join("sidecar").join(sidecar_exe_name()),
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

    // Walk up from current dir / exe dir to locate repo root containing `larcclipper_core/`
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
                    python: std::env::var("LARCCLIPPER_PYTHON").unwrap_or_else(|_| "python".into()),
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

pub fn sidecar_mode_label() -> String {
    match resolve_sidecar_target() {
        SidecarTarget::FrozenBinary(p) => format!("frozen ({})", p.display()),
        SidecarTarget::PythonModule { python, .. } => format!("python ({python})"),
    }
}

fn sidecar_exe_name() -> &'static str {
    if cfg!(windows) {
        "larcclipper-sidecar.exe"
    } else {
        "larcclipper-sidecar"
    }
}

/// Execute a Python sidecar command synchronously on a blocking thread, forwarding
/// streaming events (`log`, `progress`, `dependency_progress`, `clip_progress`) to Tauri.
#[cfg(not(test))]
pub fn call_sidecar_blocking(
    app: Option<&AppHandle>,
    command: &str,
    params: Value,
) -> Result<Value, String> {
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
    };

    cmd.stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONUTF8", "1");

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child = cmd
        .spawn()
        .map_err(|e| format!("Failed to start Python sidecar ({command}): {e}"))?;

    let req_id = uuid::Uuid::new_v4().to_string();
    let req_payload = json!({
        "id": req_id,
        "command": command,
        "params": params,
    });

    if let Some(mut stdin) = child.stdin.take() {
        let line = serde_json::to_string(&req_payload).map_err(|e| e.to_string())?;
        stdin
            .write_all(line.as_bytes())
            .and_then(|_| stdin.write_all(b"\n"))
            .and_then(|_| stdin.flush())
            .map_err(|e| format!("Failed writing request to sidecar: {e}"))?;
        // Dropping stdin closes EOF so sidecar exits cleanly right after responding.
    }

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "Sidecar stdout pipe unavailable".to_string())?;
    let stderr = child.stderr.take();

    let stderr_handle = std::thread::spawn(move || {
        let mut buf = String::new();
        if let Some(se) = stderr {
            let mut reader = BufReader::new(se);
            let _ = std::io::Read::read_to_string(&mut reader, &mut buf);
        }
        buf
    });

    let mut final_result: Option<Result<Value, String>> = None;
    let reader = BufReader::new(stdout);
    for line_res in reader.lines() {
        let line = match line_res {
            Ok(l) => l,
            Err(_) => break,
        };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let parsed: Value = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(_) => {
                if let Some(handle) = app {
                    let _ = handle.emit("sidecar:log", json!({ "message": trimmed }));
                }
                continue;
            }
        };

        let msg_type = parsed.get("type").and_then(|v| v.as_str()).unwrap_or("");
        if msg_type == "event" {
            let ev_name = parsed.get("event").and_then(|v| v.as_str()).unwrap_or("log");
            let data = parsed.get("data").cloned().unwrap_or_else(|| json!({}));
            if let Some(handle) = app {
                let channel = match ev_name {
                    "log" => "sidecar:log",
                    "progress" => "sidecar:progress",
                    "dependency_progress" => "dependency:progress",
                    "clip_progress" => "render:progress",
                    _ => "sidecar:event",
                };
                let _ = handle.emit(channel, data);
            }
        } else if msg_type == "response" {
            let ok = parsed.get("ok").and_then(|v| v.as_bool()).unwrap_or(false);
            if ok {
                final_result = Some(Ok(parsed.get("data").cloned().unwrap_or_else(|| json!({}))));
            } else {
                let err = parsed
                    .get("error")
                    .and_then(|v| v.as_str())
                    .unwrap_or("Sidecar command failed")
                    .to_string();
                final_result = Some(Err(err));
            }
        }
    }

    let status = child.wait().map_err(|e| e.to_string())?;
    let stderr_text = stderr_handle.join().unwrap_or_default();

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
