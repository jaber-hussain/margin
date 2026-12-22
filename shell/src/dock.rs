//! Places the pad on screen.
//!
//! Placement "top" (default): a small island at the top-centre that drops open as a card.
//! Nothing is reserved, so other windows never move.
//! Placement "right" / "left": docked to the screen edge as a Windows "app bar", so maximised
//! windows make room for it.
//!
//! Modes:
//!   strip   collapsed: the island, or the thin edge bar (whose width is reserved)
//!   tucked  island auto-hide: only a thin line at the top edge; touching it brings the island back
//!   peek    pad open over other windows
//!   docked  pinned open (on an edge, the full pad width is reserved)
//!   hidden  out of the way (also automatic while a fullscreen game/video is in front)

use std::mem::size_of;
use windows_sys::Win32::Foundation::{CloseHandle, HWND, RECT};
use windows_sys::Win32::System::Threading::{OpenProcess, QueryFullProcessImageNameW, PROCESS_QUERY_LIMITED_INFORMATION};
use windows_sys::Win32::Graphics::Dwm::{
    DwmSetWindowAttribute, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND, DWMWCP_ROUND,
};
use windows_sys::Win32::Graphics::Gdi::{GetMonitorInfoW, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTOPRIMARY};
use windows_sys::Win32::UI::HiDpi::GetDpiForWindow;
use windows_sys::Win32::UI::Shell::{
    SHAppBarMessage, ABE_BOTTOM, ABE_LEFT, ABE_RIGHT, ABE_TOP, ABM_GETTASKBARPOS, ABM_NEW, ABM_QUERYPOS, ABM_REMOVE,
    ABM_SETPOS, APPBARDATA,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    GetClassNameW, GetForegroundWindow, GetWindowLongPtrW, GetWindowRect, GetWindowThreadProcessId, IsZoomed,
    SetWindowLongPtrW, SetWindowPos, ShowWindow,
    GWL_EXSTYLE, GWL_STYLE, WS_CAPTION, HWND_TOPMOST, SWP_FRAMECHANGED, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW, SW_HIDE,
    SW_SHOWNOACTIVATE, WM_USER, WS_EX_APPWINDOW, WS_EX_TOOLWINDOW,
};

pub struct Dock {
    hwnd: isize,
    right: bool,
    pub top: bool,
    pub strip: i32,
    pub open: i32,
    /// Board open: the pad is drawn wide (WIDE_W) until it goes back.
    pub wide: bool,
    pub mode: String,
    registered: bool,
    pub fullscreen_hidden: bool,
    fullscreen_ticks: u8,
    last_monitor: (i32, i32, i32, i32, i32, i32),
}

/// Island and drop-down card sizes (CSS px).
const ISLAND_W: i32 = 240;
const WIDE_W: i32 = 760; // Tasks › Board needs three columns
const ISLAND_H: i32 = 30;
const CARD_H: i32 = 720;
const TUCK_H: i32 = 5;

/// Ticks (~1.5 s each) a window must stay fullscreen before the pad hides.
/// Quick overlays (Alt+Tab, Win+Tab, Start) never last that long.
const FULLSCREEN_TICKS: u8 = 2;

fn h(v: isize) -> HWND {
    v as HWND
}

impl Dock {
    pub fn new(hwnd: isize, placement: &str, strip: i32, open: i32) -> Self {
        Dock { hwnd, right: placement != "left", top: placement != "left" && placement != "right", strip, open, wide: false, mode: "strip".into(), registered: false, fullscreen_hidden: false, fullscreen_ticks: 0, last_monitor: (0, 0, 0, 0, 0, 0) }
    }

    fn abd(&self) -> APPBARDATA {
        let mut abd: APPBARDATA = unsafe { std::mem::zeroed() };
        abd.cbSize = size_of::<APPBARDATA>() as u32;
        abd.hWnd = h(self.hwnd);
        abd.uEdge = if self.right { ABE_RIGHT } else { ABE_LEFT };
        abd
    }

    pub fn tool_window(&self) {
        unsafe {
            let ex = GetWindowLongPtrW(h(self.hwnd), GWL_EXSTYLE);
            let ex = (ex | WS_EX_TOOLWINDOW as isize) & !(WS_EX_APPWINDOW as isize);
            SetWindowLongPtrW(h(self.hwnd), GWL_EXSTYLE, ex);
            SetWindowPos(h(self.hwnd), HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED);
        }
    }

    pub fn register(&mut self) {
        if self.registered {
            return;
        }
        let mut abd = self.abd();
        abd.uCallbackMessage = WM_USER + 0x101;
        self.registered = unsafe { SHAppBarMessage(ABM_NEW, &mut abd) } != 0;
    }

    pub fn unregister(&mut self) {
        if self.registered {
            let mut abd = self.abd();
            unsafe { SHAppBarMessage(ABM_REMOVE, &mut abd) };
            self.registered = false;
        }
    }

    fn scale(&self) -> f64 {
        let dpi = unsafe { GetDpiForWindow(h(self.hwnd)) };
        if dpi == 0 { 1.0 } else { dpi as f64 / 96.0 }
    }

    /// (whole monitor, usable area). The usable area excludes the taskbar even when it auto-hides,
    /// so the pad never sits on top of the taskbar's clock and tray when it slides up.
    pub fn monitor(&self) -> (RECT, RECT) {
        unsafe {
            let mon = MonitorFromWindow(h(self.hwnd), MONITOR_DEFAULTTOPRIMARY);
            let mut mi: MONITORINFO = std::mem::zeroed();
            mi.cbSize = size_of::<MONITORINFO>() as u32;
            GetMonitorInfoW(mon, &mut mi);
            let (m, mut work) = (mi.rcMonitor, mi.rcWork);
            let mut tb: APPBARDATA = std::mem::zeroed();
            tb.cbSize = size_of::<APPBARDATA>() as u32;
            if SHAppBarMessage(ABM_GETTASKBARPOS, &mut tb) != 0 {
                let r = tb.rc;
                let on_this_monitor = r.left < m.right && r.right > m.left && r.top < m.bottom && r.bottom > m.top;
                if on_this_monitor && tb.uEdge == ABE_BOTTOM {
                    work.bottom = work.bottom.min(r.top);
                } else if on_this_monitor && tb.uEdge == ABE_TOP {
                    work.top = work.top.max(r.bottom);
                }
            }
            (m, work)
        }
    }

    fn layout_key(&self) -> (i32, i32, i32, i32, i32, i32) {
        let (m, w) = self.monitor();
        (m.left, m.top, m.right, m.bottom, w.top, w.bottom)
    }

    /// Width of the open pad: wider while the Board is open (the screen edge it reserves stays the same).
    fn open_w(&self) -> i32 {
        if self.wide { self.open.max(WIDE_W) } else { self.open }
    }

    /// Reserve `reserve` CSS px of the screen edge and size the window `width` CSS px wide.
    fn place(&mut self, reserve: i32, width: i32) {
        let s = self.scale();
        let reserve = (reserve as f64 * s).round() as i32;
        let width = (width as f64 * s).round() as i32;
        let (mon, work) = self.monitor();
        self.last_monitor = self.layout_key();
        let mut abd = self.abd();
        // Full height of the screen minus the taskbar (top/bottom come from the work area),
        // so the strip never covers the taskbar's clock and tray.
        abd.rc = RECT { left: mon.left, top: work.top, right: mon.right, bottom: work.bottom };
        let fix = |rc: &mut RECT, right: bool| {
            if right { rc.left = rc.right - reserve } else { rc.right = rc.left + reserve }
        };
        fix(&mut abd.rc, self.right);
        if self.registered {
            unsafe {
                SHAppBarMessage(ABM_QUERYPOS, &mut abd);
                fix(&mut abd.rc, self.right);
                SHAppBarMessage(ABM_SETPOS, &mut abd);
            }
        }
        let rc = abd.rc;
        let left = if self.right { rc.right - width } else { rc.left };
        unsafe {
            SetWindowPos(h(self.hwnd), HWND_TOPMOST, left, rc.top, width, rc.bottom - rc.top, SWP_NOACTIVATE | SWP_SHOWWINDOW);
        }
    }

    /// "top", "right" or "left"; re-applies the current mode at the new place.
    pub fn set_placement(&mut self, placement: &str) -> Result<(), String> {
        if !matches!(placement, "top" | "right" | "left") {
            return Err(format!("bad placement {placement}"));
        }
        self.unregister();
        self.top = placement == "top";
        self.right = placement != "left";
        let m = if self.mode == "hidden" { "strip".to_string() } else { self.mode.clone() };
        self.set_mode(&m)
    }

    fn corners(&self, round: bool) {
        let pref = if round { DWMWCP_ROUND } else { DWMWCP_DONOTROUND };
        unsafe {
            DwmSetWindowAttribute(
                h(self.hwnd),
                DWMWA_WINDOW_CORNER_PREFERENCE as u32,
                &pref as *const _ as *const core::ffi::c_void,
                size_of::<i32>() as u32,
            );
        }
    }

    /// Top placement: island (collapsed) or a card dropping down from the top centre (open).
    fn place_top(&mut self, open: bool, tucked: bool) {
        self.unregister();
        let s = self.scale();
        let (mon, work) = self.monitor();
        self.last_monitor = self.layout_key();
        let cx = (mon.left + mon.right) / 2;
        let (w, hgt, y) = if open {
            let w = (self.open_w() as f64 * s).round() as i32;
            let max_h = work.bottom - work.top - (16.0 * s) as i32;
            (w, ((CARD_H as f64 * s) as i32).min(max_h), work.top + (6.0 * s) as i32)
        } else {
            let hh = if tucked { TUCK_H } else { ISLAND_H };
            ((ISLAND_W as f64 * s).round() as i32, ((hh as f64 * s).round() as i32).max(3), work.top)
        };
        self.corners(open); // the island draws its own notch shape
        unsafe {
            SetWindowPos(h(self.hwnd), HWND_TOPMOST, cx - w / 2, y, w, hgt, SWP_NOACTIVATE | SWP_SHOWWINDOW);
        }
    }

    pub fn set_mode(&mut self, mode: &str) -> Result<(), String> {
        if self.top && mode != "hidden" {
            if !matches!(mode, "strip" | "tucked" | "peek" | "docked") {
                return Err(format!("bad mode {mode}"));
            }
            self.place_top(mode == "peek" || mode == "docked", mode == "tucked");
            if self.fullscreen_hidden {
                unsafe { ShowWindow(h(self.hwnd), SW_HIDE) };
            }
            self.mode = mode.to_string();
            return Ok(());
        }
        if !self.top {
            self.corners(false);
        }
        let mode = if mode == "tucked" { "strip" } else { mode }; // auto-hide is for the island only
        match mode {
            "hidden" => {
                self.unregister();
                unsafe { ShowWindow(h(self.hwnd), SW_HIDE) };
            }
            "strip" | "peek" | "docked" => {
                self.register();
                let (reserve, width) = match mode {
                    "strip" => (self.strip, self.strip),
                    "peek" => (self.strip, self.open_w()),
                    _ => (self.open, self.open_w()),
                };
                self.place(reserve, width);
                if self.fullscreen_hidden {
                    unsafe { ShowWindow(h(self.hwnd), SW_HIDE) };
                }
            }
            other => return Err(format!("bad mode {other}")),
        }
        self.mode = mode.to_string();
        Ok(())
    }

    /// Called every ~1.5 s: hide during fullscreen apps, re-dock after a resolution or taskbar change.
    /// Returns true when the mode had to be re-applied.
    pub fn tick(&mut self) -> bool {
        if self.mode == "hidden" {
            return false;
        }
        let fs = foreground_is_fullscreen(self.hwnd);
        self.fullscreen_ticks = if fs { self.fullscreen_ticks.saturating_add(1) } else { 0 };
        if self.fullscreen_ticks >= FULLSCREEN_TICKS && !self.fullscreen_hidden {
            self.fullscreen_hidden = true;
            unsafe { ShowWindow(h(self.hwnd), SW_HIDE) };
        } else if !fs && self.fullscreen_hidden {
            self.fullscreen_hidden = false;
            unsafe { ShowWindow(h(self.hwnd), SW_SHOWNOACTIVATE) };
        }
        if self.layout_key() != self.last_monitor {
            let m = self.mode.clone();
            let _ = self.set_mode(&m);
            return true;
        }
        false
    }
}

pub fn foreground_is_fullscreen(own: isize) -> bool {
    unsafe {
        let fg = GetForegroundWindow();
        if fg.is_null() || fg as isize == own {
            return false;
        }
        let mut buf = [0u16; 128];
        let n = GetClassNameW(fg, buf.as_mut_ptr(), 128);
        let class = String::from_utf16_lossy(&buf[..n.max(0) as usize]);
        if matches!(
            class.as_str(),
            "Progman" | "WorkerW" | "Shell_TrayWnd" | "Shell_SecondaryTrayWnd"
                | "XamlExplorerHostIslandWindow" | "MultitaskingViewFrame" | "TaskSwitcherWnd"
                | "TaskSwitcherOverlayWnd" | "ForegroundStaging" | "Windows.UI.Core.CoreWindow"
        ) {
            return false; // desktop, taskbar, Alt+Tab, Task View, Start, Search
        }
        if is_shell_process(fg) {
            return false;
        }
        // A maximized window with a title bar is just a big normal window. With an auto-hiding taskbar it
        // covers the whole screen, but it isn't a game or video. Real fullscreen drops the title bar.
        let style = GetWindowLongPtrW(fg, GWL_STYLE) as u32;
        if IsZoomed(fg) != 0 && (style & WS_CAPTION) == WS_CAPTION {
            return false;
        }
        let mut r: RECT = std::mem::zeroed();
        GetWindowRect(fg, &mut r);
        let mon = MonitorFromWindow(fg, MONITOR_DEFAULTTOPRIMARY);
        let mut mi: MONITORINFO = std::mem::zeroed();
        mi.cbSize = size_of::<MONITORINFO>() as u32;
        GetMonitorInfoW(mon, &mut mi);
        let m = mi.rcMonitor;
        r.left <= m.left && r.top <= m.top && r.right >= m.right && r.bottom >= m.bottom
    }
}

/// Windows' own shell surfaces (Alt+Tab, Task View, Start, Search, lock screen) are not "fullscreen apps".
fn is_shell_process(hwnd: HWND) -> bool {
    unsafe {
        let mut pid = 0u32;
        GetWindowThreadProcessId(hwnd, &mut pid);
        if pid == 0 {
            return false;
        }
        let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if h.is_null() {
            return false;
        }
        let mut buf = [0u16; 512];
        let mut len = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(h, 0, buf.as_mut_ptr(), &mut len) != 0;
        CloseHandle(h);
        if !ok {
            return false;
        }
        let path = String::from_utf16_lossy(&buf[..len as usize]).to_lowercase();
        let exe = path.rsplit('\\').next().unwrap_or("");
        matches!(
            exe,
            "explorer.exe" | "shellexperiencehost.exe" | "startmenuexperiencehost.exe" | "searchhost.exe"
                | "searchapp.exe" | "lockapp.exe" | "textinputhost.exe" | "shellhost.exe"
        )
    }
}
