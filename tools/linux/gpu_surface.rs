//! Optional X11 GPU surface for the single-window ACE player.
//! mpv owns its GPU renderer. The host retains input, sizing and the media contract.
use super::MpvEngine;
use raw_window_handle::RawWindowHandle;
use std::cell::Cell;
use std::error::Error;
use std::sync::Arc;
use x11rb::connection::Connection;
use x11rb::protocol::{shape, xproto::*};
use x11rb::rust_connection::RustConnection;

type Result<T> = std::result::Result<T, Box<dyn Error>>;

// Single-window ACE owns both the UI subscription and the mpv runtime
// on the same thread. A failed X11 setup leaves texture cadence untouched.
thread_local! {
    pub(crate) static ACTIVE: Cell<bool> = const { Cell::new(false) };
    pub(crate) static MODAL: Cell<bool> = const { Cell::new(false) };
}

impl Drop for Surface {
    fn drop(&mut self) {
        ACTIVE.set(false);
    }
}

pub(super) struct Surface {
    // Fields drop in order. Retain the native parent until the X11
    // connection is closed, after VideoRuntime releases its mpv handle.
    display: RustConnection,
    _parent: Arc<dyn iced_wgpu::graphics::compositor::Window>,
    source: Option<String>,
    retries: u8,
    started: bool,
    id: Window,
    bounds: Option<(i32, i32, u32, u32)>,
    pub(super) sample: Option<std::time::Instant>,
    pub(super) metrics: bool,
    api: &'static str,
    native_hint: bool,
}

impl Surface {
    pub(super) fn open() -> Result<(MpvEngine, Self)> {
        let owner = iced_wgpu::window::player_window().ok_or("no ACE render window")?;
        let parent = match owner.window_handle()?.as_raw() {
            RawWindowHandle::Xlib(handle) => u32::try_from(handle.window)?,
            RawWindowHandle::Xcb(handle) => handle.window.get(),
            _ => return Err("native display is not X11".into()),
        };
        // No EWMH lookup: the WM can publish _NET_CLIENT_LIST after
        // the first prepare, or manage several windows with the same PID.
        let (display, _) = x11rb::connect(None)?;
        let id = display.generate_id()?;
        display
            .create_window(
                x11rb::COPY_DEPTH_FROM_PARENT,
                id,
                parent,
                0,
                0,
                1,
                1,
                0,
                WindowClass::INPUT_OUTPUT,
                x11rb::COPY_FROM_PARENT,
                &CreateWindowAux::new().background_pixel(0),
            )?
            .check()?;
        // An empty input shape routes pointer events to the existing ACE widget.
        shape::rectangles(
            &display,
            shape::SO::SET,
            shape::SK::INPUT,
            ClipOrdering::UNSORTED,
            id,
            0,
            0,
            &[],
        )?
        .check()?;
        let requested = std::env::var("AUTO_VIDEO_HWDEC").unwrap_or_default();
        let native_hint = std::env::var("AUTO_VIDEO_NATIVE_HINT").as_deref() == Ok("1");
        let api = if native_hint || requested == "vulkan" || requested == "nvdec" {
            "vulkan"
        } else {
            "opengl"
        };
        let engine = Self::engine(id, api, &requested, native_hint)?;
        ACTIVE.set(true);
        Ok((
            engine,
            Self {
                display,
                _parent: owner,
                id,
                bounds: None,
                sample: None,
                metrics: std::env::var("AUTO_VIDEO_METRICS").as_deref() == Ok("1"),
                api,
                native_hint,
                started: false,
                source: None,
                retries: 0,
            },
        ))
    }

    fn engine(id: Window, api: &str, requested: &str, native_hint: bool) -> Result<MpvEngine> {
        let decode = match requested {
            // Pass decoded VkImages directly to gpu-next. Keep other codecs
            // playable through a readback decoder if Vulkan Video lacks them.
            "vulkan" => "vulkan,auto-copy",
            "no" | "nvdec" | "vaapi" | "nvdec-copy" | "vaapi-copy" | "vdpau-copy" | "auto-copy" => {
                requested
            }
            "auto" => "auto",
            _ => "auto-copy",
        };
        let window = id.to_string();
        let mut options = vec![
            (
                "vo",
                // On this Vulkan stack the legacy gpu VO can initialize
                // and then block on its first frame. Let gpu-next fail
                // explicitly so we can retry with a fresh device.
                if api == "vulkan" {
                    "gpu-next"
                } else {
                    "gpu-next,gpu"
                },
            ),
            ("wid", window.as_str()),
            ("gpu-api", api),
            ("hwdec", decode),
            ("framedrop", "vo"),
            ("video-sync", "audio"),
            (
                "terminal",
                if crate::ui::sched_diag::media_diag() {
                    "yes"
                } else {
                    "no"
                },
            ),
            ("msg-level", "all=warn"),
            ("input-terminal", "no"),
            ("input-default-bindings", "no"),
            ("osc", "no"),
        ];
        if api == "vulkan" {
            options.extend([
                ("gpu-context", "x11vk"),
                ("vulkan-async-compute", "no"),
                ("vulkan-async-transfer", "no"),
            ]);
            // With the display asleep some X11 drivers deliver a single
            // vblank per second. Keep this opt-in: immediate can tear on
            // an active display. Audio still clocks each video frame.
            if std::env::var("AUTO_VIDEO_SCREEN_OFF").as_deref() == Ok("1") {
                options.extend([
                    ("vulkan-swap-mode", "immediate"),
                    ("stop-screensaver", "no"),
                ]);
            }
        }
        if native_hint {
            // Let libplacebo signal the source colorspace on the Vulkan
            // swapchain. Never force PQ for SDR files in a mixed playlist.
            options.push(("target-colorspace-hint", "yes"));
        } else {
            options.extend([("target-prim", "bt.709"), ("target-trc", "srgb")]);
        }
        Ok(MpvEngine::new_with_options(&options)?)
    }

    pub(super) fn new_source(&mut self, src: &Option<String>) {
        // A retry replaces the MediaContract, but it must not reset its
        // retry budget when the same source is applied to the new engine.
        if &self.source == src {
            return;
        }
        self.source.clone_from(src);
        self.started = false;
        self.retries = 0;
    }

    // Only for a confirmed video output initialization error before presentation.
    // Never replay mid-file errors, unsupported media or user stops.
    pub(super) fn recover_output(&mut self) -> Result<Option<MpvEngine>> {
        if self.started || self.api != "vulkan" || self.retries >= 2 {
            return Ok(None);
        }
        self.retries += 1;
        let mut requested = std::env::var("AUTO_VIDEO_HWDEC").unwrap_or_default();
        let mut hint = self.native_hint;
        let mut api = self.api;
        if self.retries == 2 {
            api = "opengl";
            hint = false;
            if matches!(requested.as_str(), "nvdec" | "vulkan" | "auto") {
                requested = "auto-copy".into();
            }
        }
        eprintln!(
            "[auto-video] VO init failed, retry={} api={api} hwdec={requested} hdr={hint}",
            self.retries
        );
        let engine = Self::engine(self.id, api, &requested, hint)?;
        self.native_hint = hint;
        self.api = api;
        Ok(Some(engine))
    }

    pub(super) fn position(
        &mut self,
        area: &iced::Rectangle,
        scale: f32,
        visible: bool,
    ) -> Result<()> {
        if !visible || MODAL.get() {
            if self.bounds.take().is_some() {
                self.display.unmap_window(self.id)?;
                self.display.flush()?;
            }
            return Ok(());
        }
        let (x, y, w, h) = (
            (area.x * scale).round() as i32,
            (area.y * scale).round() as i32,
            (area.width * scale).round().max(1.) as u32,
            (area.height * scale).round().max(1.) as u32,
        );
        if self.bounds != Some((x, y, w, h)) {
            self.display.configure_window(
                self.id,
                &ConfigureWindowAux::new().x(x).y(y).width(w).height(h),
            )?;
            if self.bounds.is_none() {
                self.display.map_window(self.id)?;
            }
            if self.bounds.is_none() {
                // mpv uses a separate display connection. Ensure that
                // creation, sizing and mapping have reached X before loadfile.
                self.display.get_geometry(self.id)?.reply()?;
            } else {
                self.display.flush()?;
            }
            self.bounds = Some((x, y, w, h));
        }
        Ok(())
    }

    pub(super) fn observe(&mut self, engine: &MpvEngine, current_file: bool) {
        let Some((_, _, w, h)) = self.bounds else {
            return;
        };
        if current_file
            && !self.started
            && engine.get_string("video-out-params/pixelformat").is_some()
        {
            self.started = true;
        }
        let now = std::time::Instant::now();
        if self.metrics
            && self
                .sample
                .is_none_or(|t| now.duration_since(t).as_millis() >= 500)
        {
            self.sample = Some(now);
            let hwdec = engine.get_string("hwdec-current");
            let output = engine.get_string("video-out-params/pixelformat");
            let renderer = engine.get_string("current-vo");
            let direct = hwdec.as_deref() == Some("vulkan")
                && output.as_deref() == Some("vulkan")
                && renderer.as_deref() == Some("gpu-next");
            let info = serde_json::json!({
                "time": engine.get_f64("time-pos"), "avsync": engine.get_f64("avsync"),
                "audio": engine.get_string("current-ao"), "hwdec": hwdec,
                "video_format": engine.get_string("video-params/pixelformat"),
                "out_format": output, "vulkan_direct": direct,
                "hw_format": engine.get_string("video-out-params/hw-pixelformat"),
                "interop": engine.get_string("hwdec-interop"),
                "vo_retries": self.retries,
                "swap_mode": engine.get_string("options/vulkan-swap-mode"),
                "gpu_api": self.api, "hdr_requested": self.native_hint,
                "target_hint": engine.get_string("target-colorspace-hint"),
                "target_transfer": engine.get_string("video-target-params/gamma"),
                "controls_idle": crate::ui::ace_node_desktop::video_controls_idle(),
                "gamma": engine.get_string("video-params/gamma"), "primaries": engine.get_string("video-params/primaries"),
                "renderer": renderer, "surface": [w, h],
                "dropped": engine.get_f64("frame-drop-count"), "decoder_dropped": engine.get_f64("decoder-frame-drop-count"),
                "vo_delayed": engine.get_f64("vo-delayed-frame-count"),
            });
            eprintln!("[auto-video] {info}");
        }
    }
}
