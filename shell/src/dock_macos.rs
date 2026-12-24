//! Places the pad on screen on macOS using Tauri's cross-platform window APIs.
//!
//! macOS has no Win32 "app bar" API to reserve screen edge space from other windows,
//! so both the top island and left/right strips float cleanly above other windows
//! inside the monitor's usable work area (excluding the menu bar, notch, and Dock).

use tauri::{PhysicalPosition, PhysicalSize, WebviewWindow};

const ISLAND_W: i32 = 240;
const WIDE_W: i32 = 760;
const ISLAND_H: i32 = 30;
const CARD_H: i32 = 720;
const TUCK_H: i32 = 5;

pub struct Dock {
    window: WebviewWindow,
    right: bool,
    pub top: bool,
    pub strip: i32,
    pub open: i32,
    pub wide: bool,
    pub mode: String,
    last_monitor: (i32, i32, i32, i32, i32, i32),
}

impl Dock {
    pub fn new(window: WebviewWindow, placement: &str, strip: i32, open: i32) -> Self {
        Dock {
            window,
            right: placement != "left",
            top: placement != "left" && placement != "right",
            strip,
            open,
            wide: false,
            mode: "strip".into(),
            last_monitor: (0, 0, 0, 0, 0, 0),
        }
    }

    pub fn tool_window(&self) {
        let _ = self.window.set_always_on_top(true);
        let _ = self.window.set_visible_on_all_workspaces(true);
    }

    pub fn unregister(&mut self) {}

    fn monitor(&self) -> (f64, i32, i32, i32, i32, i32, i32) {
        let m = self
            .window
            .current_monitor()
            .ok()
            .flatten()
            .or_else(|| self.window.primary_monitor().ok().flatten());
        match m {
            Some(mon) => {
                let s = mon.scale_factor();
                let pos = mon.position();
                let sz = mon.size();
                let wa = mon.work_area();
                (
                    s,
                    pos.x,
                    pos.x + sz.width as i32,
                    wa.position.x,
                    wa.position.y,
                    wa.position.x + wa.size.width as i32,
                    wa.position.y + wa.size.height as i32,
                )
            }
            None => (2.0, 0, 1440, 0, 25, 1440, 900),
        }
    }

    fn layout_key(&self) -> (i32, i32, i32, i32, i32, i32) {
        let (_, ml, mr, wl, wt, wr, wb) = self.monitor();
        (ml, mr, wl, wt, wr, wb)
    }

    fn open_w(&self) -> i32 {
        if self.wide {
            self.open.max(WIDE_W)
        } else {
            self.open
        }
    }

    fn set_bounds(&self, x: i32, y: i32, w: i32, h: i32) {
        let _ = self.window.set_size(PhysicalSize::new(w.max(1) as u32, h.max(1) as u32));
        let _ = self.window.set_position(PhysicalPosition::new(x, y));
        let _ = self.window.set_always_on_top(true);
        let _ = self.window.show();
    }

    fn place_side(&mut self, width_css: i32) {
        let (s, _, _, wl, wt, wr, wb) = self.monitor();
        self.last_monitor = self.layout_key();
        let w = (width_css as f64 * s).round() as i32;
        let h = wb - wt;
        let x = if self.right { wr - w } else { wl };
        self.set_bounds(x, wt, w, h);
    }

    fn place_top(&mut self, open: bool, tucked: bool) {
        let (s, ml, mr, _, wt, _, wb) = self.monitor();
        self.last_monitor = self.layout_key();
        let cx = (ml + mr) / 2;
        let (w, h, y) = if open {
            let w = (self.open_w() as f64 * s).round() as i32;
            let max_h = wb - wt - (16.0 * s) as i32;
            (w, ((CARD_H as f64 * s) as i32).min(max_h), wt + (6.0 * s) as i32)
        } else {
            let hh = if tucked { TUCK_H } else { ISLAND_H };
            (
                (ISLAND_W as f64 * s).round() as i32,
                ((hh as f64 * s).round() as i32).max(3),
                wt,
            )
        };
        self.set_bounds(cx - w / 2, y, w, h);
    }

    pub fn set_placement(&mut self, placement: &str) -> Result<(), String> {
        if !matches!(placement, "top" | "right" | "left") {
            return Err(format!("bad placement {placement}"));
        }
        self.top = placement == "top";
        self.right = placement != "left";
        let m = if self.mode == "hidden" {
            "strip".to_string()
        } else {
            self.mode.clone()
        };
        self.set_mode(&m)
    }

    pub fn set_mode(&mut self, mode: &str) -> Result<(), String> {
        if self.top && mode != "hidden" {
            if !matches!(mode, "strip" | "tucked" | "peek" | "docked") {
                return Err(format!("bad mode {mode}"));
            }
            self.place_top(mode == "peek" || mode == "docked", mode == "tucked");
            self.mode = mode.to_string();
            return Ok(());
        }
        let mode = if mode == "tucked" { "strip" } else { mode };
        match mode {
            "hidden" => {
                let _ = self.window.hide();
            }
            "strip" => self.place_side(self.strip),
            "peek" | "docked" => self.place_side(self.open_w()),
            other => return Err(format!("bad mode {other}")),
        }
        self.mode = mode.to_string();
        Ok(())
    }

    pub fn tick(&mut self) -> bool {
        if self.mode == "hidden" {
            return false;
        }
        if self.layout_key() != self.last_monitor {
            let m = self.mode.clone();
            let _ = self.set_mode(&m);
            return true;
        }
        false
    }
}
