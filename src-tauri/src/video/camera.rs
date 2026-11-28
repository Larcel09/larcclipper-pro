/// Pure Rust Virtual Camera Smoother for Active Speaker Reframing.
/// Eliminates Python/OpenCV sidecar overhead while supporting:
/// - EMA virtual camera smoothing (`smoothing: 0..=100`)
/// - Anti-jitter deadzone so small head micro-movements never drift the crop
/// - Instant scene-cut snap (no sluggish panning across hard editorial cuts)
/// - Manual speaker override presets (`a`, `b`, `dual`)
/// - Automatic 2-speaker split detection (`auto_split_2`)

#[derive(Debug, Clone)]
pub struct CameraSample {
    pub time_sec: f64,
    /// Normalized horizontal speaker center in `0.0..=1.0` (`0.25` = left, `0.5` = center, `0.75` = right).
    pub focus_x: f64,
    /// Number of active detected faces/speakers in the frame.
    pub speaker_count: u8,
    /// Hard scene cut detected at this timestamp -> snap immediately instead of EMA easing.
    pub scene_cut: bool,
}

#[derive(Debug, Clone)]
pub struct SpeakerOverride {
    pub start_sec: f64,
    pub end_sec: f64,
    /// `"a"` (left), `"b"` (right), `"dual"` (2-up split), or `"auto"`.
    pub preset: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct CameraFrame {
    pub time_sec: f64,
    pub focus_x: f64,
    pub split_screen: bool,
}

pub struct CameraSmoother {
    /// EMA factor in `0.08..=1.0`. Lower = smoother camera inertia.
    alpha: f64,
    /// Normalized horizontal delta below which the camera holds rock-steady.
    deadzone: f64,
}

impl CameraSmoother {
    pub fn new(smoothing: u8) -> Self {
        let s = (smoothing.min(100) as f64) / 100.0;
        let alpha = (1.0 - s * 0.88).clamp(0.08, 1.0);
        let deadzone = 0.015 + s * 0.035;
        Self { alpha, deadzone }
    }

    pub fn preset_focus_x(preset: &str) -> f64 {
        match preset {
            "a" | "left" => 0.26,
            "b" | "right" => 0.74,
            _ => 0.50,
        }
    }

    pub fn solve(
        &self,
        samples: &[CameraSample],
        overrides: &[SpeakerOverride],
        auto_split_2: bool,
    ) -> Vec<CameraFrame> {
        let mut out = Vec::with_capacity(samples.len());
        let mut current_x: Option<f64> = None;

        for sample in samples {
            let active_override = overrides
                .iter()
                .find(|ov| sample.time_sec >= ov.start_sec && sample.time_sec <= ov.end_sec);

            let (target_x, split_screen, force_snap) = if let Some(ov) = active_override {
                match ov.preset.as_str() {
                    "a" | "left" => (0.26, false, false),
                    "b" | "right" => (0.74, false, false),
                    "dual" | "split" => (0.50, true, true),
                    _ => (
                        sample.focus_x.clamp(0.0, 1.0),
                        auto_split_2 && sample.speaker_count >= 2,
                        sample.scene_cut,
                    ),
                }
            } else {
                (
                    sample.focus_x.clamp(0.0, 1.0),
                    auto_split_2 && sample.speaker_count >= 2,
                    sample.scene_cut,
                )
            };

            let next_x = match current_x {
                None => target_x,
                Some(_prev) if force_snap => target_x,
                Some(prev) => {
                    let delta = target_x - prev;
                    if delta.abs() <= self.deadzone {
                        prev
                    } else {
                        (prev + self.alpha * delta).clamp(0.0, 1.0)
                    }
                }
            };

            current_x = Some(next_x);
            out.push(CameraFrame {
                time_sec: sample.time_sec,
                focus_x: next_x,
                split_screen,
            });
        }

        out
    }
}

/// Converts a normalized focus center (`0.0..=1.0`) into an FFmpeg crop `x` expression
/// clamped cleanly within `[0, iw - ow]`.
pub fn crop_x_expr_for_focus(focus_x: f64) -> String {
    let clamped = focus_x.clamp(0.0, 1.0);
    format!("min(max(iw*{clamped:.4}-ow/2,0),iw-ow)")
}

/// Generates a piecewise-linear FFmpeg `crop` `x` expression across solved camera keyframes,
/// falling back to a single clean expression when the camera stays constant.
pub fn build_ffmpeg_crop_x_expr(frames: &[CameraFrame]) -> String {
    if frames.is_empty() {
        return crop_x_expr_for_focus(0.5);
    }
    let first_x = frames[0].focus_x;
    let is_constant = frames
        .iter()
        .all(|f| (f.focus_x - first_x).abs() < 0.005);
    if is_constant || frames.len() == 1 {
        return crop_x_expr_for_focus(first_x);
    }

    // Build compact nested if(lt(t, T1), X0, ...) over sampled segments (cap at 12 segments for FFmpeg parser speed)
    let step = (frames.len() / 12).max(1);
    let reduced: Vec<&CameraFrame> = frames.iter().step_by(step).collect();
    let mut expr = crop_x_expr_for_focus(reduced.last().unwrap().focus_x);
    for pair in reduced.windows(2).rev() {
        let a = pair[0];
        let b = pair[1];
        let seg_x = crop_x_expr_for_focus(a.focus_x);
        expr = format!("if(lt(t,{:.2}),{seg_x},{expr})", b.time_sec);
    }
    expr
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn deadzone_suppresses_jitter_and_scene_cut_snaps_instantly() {
        let smoother = CameraSmoother::new(80);
        let samples = vec![
            CameraSample { time_sec: 0.0, focus_x: 0.26, speaker_count: 1, scene_cut: false },
            // Tiny micro-jitter (+0.01) must stay locked at 0.26
            CameraSample { time_sec: 0.5, focus_x: 0.27, speaker_count: 1, scene_cut: false },
            // Larger movement eases smoothly (does not jump straight to 0.74)
            CameraSample { time_sec: 1.0, focus_x: 0.74, speaker_count: 1, scene_cut: false },
            // Hard scene cut snaps straight to 0.78
            CameraSample { time_sec: 2.0, focus_x: 0.78, speaker_count: 1, scene_cut: true },
        ];

        let solved = smoother.solve(&samples, &[], true);
        assert!((solved[1].focus_x - 0.26).abs() < 1e-6, "micro-jitter must be suppressed");
        assert!(solved[2].focus_x > 0.26 && solved[2].focus_x < 0.74, "normal pan should ease smoothly");
        assert!((solved[3].focus_x - 0.78).abs() < 1e-6, "scene cut must snap immediately");
    }

    #[test]
    fn manual_speaker_override_and_auto_split_work_as_expected() {
        let smoother = CameraSmoother::new(60);
        let samples = vec![
            CameraSample { time_sec: 0.0, focus_x: 0.25, speaker_count: 1, scene_cut: false },
            CameraSample { time_sec: 3.0, focus_x: 0.25, speaker_count: 2, scene_cut: false },
            CameraSample { time_sec: 6.0, focus_x: 0.25, speaker_count: 1, scene_cut: false },
        ];
        let overrides = vec![SpeakerOverride {
            start_sec: 5.0,
            end_sec: 8.0,
            preset: "dual".into(),
        }];

        let solved = smoother.solve(&samples, &overrides, true);
        assert!(!solved[0].split_screen);
        assert!(solved[1].split_screen, "2 speakers with auto_split_2 should trigger split");
        assert!(solved[2].split_screen, "manual dual override should force split");
    }
}
