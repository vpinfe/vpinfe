"""One frontend window on a Mac, drawn with the WebKit that comes with macOS.

Run as its own process, one per window, so a window that fails stays one window:
`python -m frontend.webkit_host --url URL --frame X,Y,W,H [--muted] [--name NAME]`, or
`--webkit-host` in front of the same arguments in the frozen build. `WebKitManager` starts
it and speaks to it on stdin, one JSON line each: `{"play": <pid>}` when a table is up and
`{"back": true}` when it has exited.

The window is borderless, covers its screen at level 25 (one above the menu bar) and never
makes a Space. It hides the menu bar and Dock while its app is in front, and does nothing
that outlives it. When a program that is not VPinFE or its table takes the front, the window
drops to the normal level so that program's windows show, and goes back to 25 when VPinFE
or its table is in front again. The helper that takes the keyboard is an ordinary app, so
Command-Tab and the Dock lead back to it; the others have no Dock icon. A link a page opens
in a new window goes to the system's browser.

It ends when stdin closes, on SIGTERM, on Command-Q and when the page closes.
Command-Q is read by a key monitor before the page sees it, so it works while the page is
black, unconnected or stuck.

Only the functions above `run` are importable off a Mac.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import signal
import sys
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, NamedTuple

logger = logging.getLogger("vpinfe.frontend.webkit_host")

APP_NAME = "VPinFE"
ICON_FILE = Path(__file__).resolve().parent.parent / "packaging" / "VPinFE.icns"

# The menu bar's own level is 24; VPX's windows take 25 with its topmost option.
FRONT_LEVEL = 25
NORMAL_LEVEL = 0

# How the table's windows are read after something changes: every 100 ms for 2 s.
FOLLOW_EVERY = 0.1
FOLLOW_FOR = 2.0
# Activation is not finished when it is asked for, so the windows are ordered again.
REORDER_AFTER = (0.15, 0.5)
# A table's exit makes macOS activate some other app just after the frontend asked for the
# front; for this long that is not a reason to step aside.
SETTLE_FOR = 1.0
# Python gets no turn while the run loop sleeps, so signals are looked at on this beat.
SIGNAL_BEAT = 0.25
# A stick sends a report for every step; the page gets the latest state this often.
PAD_PUSH_EVERY = 0.008

MESSAGE_HANDLER = "vpinfe"

# NSEventModifierFlagCommand and NSEventModifierFlagDeviceIndependentFlagsMask, the numbers
# AppKit gives them, so the key rule below is the same off a Mac.
COMMAND_FLAG = 1 << 20
MODIFIER_MASK = 0xFFFF0000

# `window.close()` only works in WebKit for a window a script opened; the screen card closes
# itself this way, so it asks the helper instead.
CLOSE_SCRIPT = (
    "window.close = function () {"
    f" window.webkit.messageHandlers.{MESSAGE_HANDLER}.postMessage('close'); }};")

# Tells the page that VPinFE reads the pads while a table runs, so it does not answer them too
# (`common/host/pad_reader.py`). Set whether or not the helper lends pads to the page.
HOST_READS_PADS_SCRIPT = "window.__vpinfeHostReadsPads = true;"

# Chromium's --mute-audio. Media is muted whatever the page sets, and audio contexts never
# run: the core plays sound only in the controller, so this covers a theme's own.
MUTE_SCRIPT = """
(function () {
  Object.defineProperty(HTMLMediaElement.prototype, 'muted', {
    configurable: true, get: function () { return true; }, set: function () {} });
  Object.defineProperty(HTMLMediaElement.prototype, 'volume', {
    configurable: true, get: function () { return 0; }, set: function () {} });
  var quiet = function () { return Promise.resolve(); };
  ['AudioContext', 'webkitAudioContext'].forEach(function (name) {
    if (window[name]) { window[name].prototype.resume = quiet; }
  });
})();
"""

# WebKit's page lists only the pads Apple's GameController knows. The pads the helper reads
# itself (`common/host/hid_pads.py`) are pushed in as `window.__vpinfePads([...])` and added to
# `navigator.getGamepads()` in the first free slots, with an empty `mapping` as Chrome gives them.
# A system pad's buttons past the standard seventeen (`system_pads.EXTRAS`: Share, paddles, the
# touchpad click) are added after them, from `window.__vpinfeExtras([...])`: one list of
# true or false for each system pad, in the order the page lists them, empty for a pad with none.
PADS_SCRIPT = """
(function () {
  var extra = [];
  var seen = {};
  var native = navigator.getGamepads ? navigator.getGamepads.bind(navigator)
                                     : function () { return []; };
  function build(entry, index) {
    return {
      id: entry.id, index: index, connected: true, mapping: '', timestamp: performance.now(),
      axes: entry.axes,
      buttons: entry.buttons.map(function (down) {
        return { pressed: down, touched: down, value: down ? 1 : 0 }; })
    };
  }
  var extras = [];
  function reindexed(pad, index, more) {
    var buttons = Array.prototype.slice.call(pad.buttons);
    if (more && more.length) {
      if (pad.mapping === 'standard') { buttons = buttons.slice(0, 17); }
      more.forEach(function (down) {
        buttons.push({ pressed: down, touched: down, value: down ? 1 : 0 });
      });
    }
    return {
      id: pad.id, index: index, connected: pad.connected, mapping: pad.mapping,
      timestamp: pad.timestamp, axes: Array.prototype.slice.call(pad.axes), buttons: buttons
    };
  }
  navigator.getGamepads = function () {
    var out = extra.map(build);
    var n = 0;
    Array.prototype.slice.call(native()).forEach(function (pad) {
      if (pad) { out.push(reindexed(pad, out.length, extras[n++])); }
    });
    return out;
  };
  window.__vpinfeExtras = function (list) { extras = list; };
  window.__vpinfePads = function (list) {
    var before = seen;
    seen = {};
    extra = list;
    list.forEach(function (entry, n) {
      seen[entry.id + '#' + n] = entry;
      if (!before[entry.id + '#' + n]) {
        var event = new Event('gamepadconnected');
        event.gamepad = build(entry, n);
        window.dispatchEvent(event);
      }
    });
    Object.keys(before).forEach(function (key) {
      if (!seen[key]) {
        var gone = new Event('gamepaddisconnected');
        gone.gamepad = build(before[key], 0);
        window.dispatchEvent(gone);
      }
    });
  };
})();
"""


class Rect(NamedTuple):
    x: float
    y: float
    width: float
    height: float

    def contains_center_of(self, other: Rect) -> bool:
        cx, cy = other.x + other.width / 2, other.y + other.height / 2
        return self.x <= cx < self.x + self.width and self.y <= cy < self.y + self.height


class TableWindow(NamedTuple):
    """One of the table's windows as the system's window list gives it."""

    number: int
    layer: int
    bounds: Rect


def parse_frame(text: str) -> Rect:
    """`x,y,w,h` in VPinFE's top-left origin."""
    parts = [float(piece) for piece in text.split(",")]
    if len(parts) != 4:
        raise ValueError(f"a frame is x,y,width,height, not {text!r}")
    return Rect(*parts)


def appkit_frame(frame: Rect, primary_top: float) -> Rect:
    """VPinFE's top-left origin turned back into AppKit's bottom-left one, given the top
    edge of the primary screen in AppKit's terms."""
    return Rect(frame.x, primary_top - frame.y - frame.height, frame.width, frame.height)


def is_quit_key(modifiers: int, characters: str) -> bool:
    """Whether a key press is Command-Q, with no other modifier held."""
    return modifiers & MODIFIER_MASK == COMMAND_FLAG and characters.lower() == "q"


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """The helper's arguments. Unknown ones are left alone: `-AppleLanguages (xx)` is read
    by the system from the process's own arguments, not by this."""
    parser = argparse.ArgumentParser(prog="webkit_host")
    parser.add_argument("--url", required=True)
    parser.add_argument("--frame", required=True, type=parse_frame)
    parser.add_argument("--muted", action="store_true")
    parser.add_argument("--name", default="frontend")
    parser.add_argument("--no-pads", action="store_true")
    parser.add_argument("--no-keyboard", action="store_true")
    parsed, _ignored = parser.parse_known_args(argv)
    return parsed


def set_display_name(name: str) -> bool:
    """The name Command-Tab and the Dock show for this process. The call is LaunchServices'
    private one; where it is missing the name stays as it was and nothing is raised."""
    try:
        services = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        core.CFStringCreateWithCString.restype = ctypes.c_void_p
        core.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                                   ctypes.c_uint32]
        services._LSGetCurrentApplicationASN.restype = ctypes.c_void_p
        services._LSSetApplicationInformationItem.restype = ctypes.c_int
        services._LSSetApplicationInformationItem.argtypes = [
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        key = ctypes.c_void_p.in_dll(services, "_kLSDisplayNameKey")
        value = core.CFStringCreateWithCString(None, name.encode("utf-8"), 0x08000100)
        # -2 is kLSDefaultSessionID.
        return services._LSSetApplicationInformationItem(
            -2, services._LSGetCurrentApplicationASN(), key, value, None) == 0
    except (AttributeError, OSError, ValueError):
        logger.debug("the process keeps its program's name: LaunchServices has no such call")
        return False


def present_as_app(appkit: Any, app: Any) -> None:
    """The name and icon for a process outside an app bundle (a source run). A release is
    inside one and keeps what its Info.plist says."""
    if appkit.NSBundle.mainBundle().bundleIdentifier() is not None:
        return
    set_display_name(APP_NAME)
    icon = appkit.NSImage.alloc().initWithContentsOfFile_(str(ICON_FILE))
    if icon is not None:
        app.setApplicationIconImage_(icon)


def parse_order(line: str) -> dict[str, Any] | None:
    """One line from stdin, or None when it is not an order."""
    try:
        order = json.loads(line)
    except ValueError:
        return None
    return order if isinstance(order, dict) else None


def follow_step(table: Iterable[TableWindow], screen: Rect,
                lowered: bool) -> tuple[str, int] | None:
    """What this window does about the table's windows on its own screen: `("lower", n)` to
    go under window n, `("raise", n)` to go back to the front level just under it, or None.

    A table window sitting below the front level is a windowed backglass, or one SDL dropped
    because another program took the front; staying over it would hide it.
    """
    mine = [one for one in table if screen.contains_center_of(one.bounds)]
    if not mine:
        return None
    lowest = min(mine, key=lambda one: one.layer)
    if lowest.layer < FRONT_LEVEL and not lowered:
        return "lower", lowest.number
    if lowest.layer >= FRONT_LEVEL and lowered:
        return "raise", lowest.number
    return None


def steps_aside(front_pid: int, ours: Iterable[int]) -> bool:
    """Whether the frontend's windows give way to the app now in front: it is neither this
    helper, nor another part of VPinFE, nor the table."""
    return front_pid not in set(ours)


def run(argv: Sequence[str] | None = None) -> int:
    """Open the window and serve it until it is told to stop."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(name)s: %(message)s")
    import AppKit
    import Foundation
    import Quartz
    import WebKit
    from PyObjCTools import AppHelper

    class HostWindow(AppKit.NSWindow):
        # A borderless window refuses the keyboard unless it says otherwise.
        def canBecomeKeyWindow(self) -> bool:
            return True

        def canBecomeMainWindow(self) -> bool:
            return True

    class Delegate(Foundation.NSObject):
        host: Any = None

        def userContentController_didReceiveScriptMessage_(self, _controller: Any,
                                                           message: Any) -> None:
            if str(message.body()) == "close":
                self.host.quit("the page closed itself")

        def webView_didFinishNavigation_(self, _view: Any, _navigation: Any) -> None:
            self.host.push_pads()
            if self.host.extras_on:
                self.host.push_extras()

        def webViewWebContentProcessDidTerminate_(self, view: Any) -> None:
            logger.warning("the page's process ended; reloading")
            view.reload()

        def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
                self, _view: Any, _configuration: Any, action: Any, _features: Any) -> Any:
            # A link meant for a new window, such as the Manager in the menu, has no window
            # here to open in, so the system's browser takes it.
            url = action.request().URL()
            if url is not None and str(url.scheme()) in ("http", "https"):
                AppKit.NSWorkspace.sharedWorkspace().openURL_(url)
            return None

    class Host:
        def __init__(self) -> None:
            self.app = AppKit.NSApplication.sharedApplication()
            # The window that takes the keyboard is an ordinary app, so Command-Tab and the
            # Dock lead back to the frontend from another app; the rest have no Dock icon.
            self.app.setActivationPolicy_(
                AppKit.NSApplicationActivationPolicyAccessory if args.no_keyboard
                else AppKit.NSApplicationActivationPolicyRegular)
            if not args.no_keyboard:
                present_as_app(AppKit, self.app)
            self.workspace = AppKit.NSWorkspace.sharedWorkspace()
            screens = AppKit.NSScreen.screens()
            primary = screens[0].frame()
            top = primary.origin.y + primary.size.height
            frame = appkit_frame(args.frame, top)
            self.frame = frame
            self.screen = args.frame
            self.table_pid = 0
            self.lowered = False
            self.away = False
            self.settled_at = 0.0
            self.follow_until = 0.0
            self.follow_timer: Any = None
            self.stop_requested = False

            self.window = HostWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                ((frame.x, frame.y), (frame.width, frame.height)),
                AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
            self.window.setFrame_display_(
                ((frame.x, frame.y), (frame.width, frame.height)), False)
            self.window.setReleasedWhenClosed_(False)
            self.window.setBackgroundColor_(AppKit.NSColor.blackColor())
            self.window.setOpaque_(True)
            self.window.setHasShadow_(False)
            self.window.setHidesOnDeactivate_(False)
            self.window.setTitle_("VPinFE " + args.name)
            self.window.setLevel_(FRONT_LEVEL)

            # A page's WKWebView takes Command keys as key equivalents ahead of the window,
            # so only a monitor sees Command-Q while the page is stuck.
            self.quit_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
                AppKit.NSEventMaskKeyDown, self.read_key)

            self.delegate = Delegate.alloc().init()
            self.delegate.host = self
            controller = WebKit.WKUserContentController.alloc().init()
            controller.addScriptMessageHandler_name_(self.delegate, MESSAGE_HANDLER)
            scripts = ([CLOSE_SCRIPT, HOST_READS_PADS_SCRIPT]
                       + ([MUTE_SCRIPT] if args.muted else [])
                       + ([] if args.no_pads else [PADS_SCRIPT]))
            for source in scripts:
                controller.addUserScript_(
                    WebKit.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
                        source, WebKit.WKUserScriptInjectionTimeAtDocumentStart, True))
            configuration = WebKit.WKWebViewConfiguration.alloc().init()
            configuration.setUserContentController_(controller)
            configuration.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.nonPersistentDataStore())
            configuration.setMediaTypesRequiringUserActionForPlayback_(
                WebKit.WKAudiovisualMediaTypeNone)
            self.view = WebKit.WKWebView.alloc().initWithFrame_configuration_(
                ((0, 0), (frame.width, frame.height)), configuration)
            self.view.setAutoresizingMask_(AppKit.NSViewWidthSizable
                                           | AppKit.NSViewHeightSizable)
            self.view.setNavigationDelegate_(self.delegate)
            self.view.setUIDelegate_(self.delegate)
            try:
                # Black while loading, not white.
                self.view.setValue_forKey_(False, "drawsBackground")
            except Exception:  # noqa: BLE001 - a private key; the page just loads on white
                logger.debug("drawsBackground not taken", exc_info=True)
            self.window.setContentView_(self.view)

            self.pads: Any = None
            self.pad_state: list[dict[str, Any]] = []
            self.pad_push_due = False
            self.extras_watched: list[Any] = []
            self.extras_on = False
            if not args.no_pads:
                from common.host import hid_pads
                self.pads = hid_pads.HidPads(self.pads_changed)

            watcher = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
            watcher.addObserver_selector_name_object_(
                self.delegate, "activated:",
                AppKit.NSWorkspaceDidActivateApplicationNotification, None)

        def pads_changed(self, state: list[dict[str, Any]]) -> None:
            self.pad_state = state
            if not self.pad_push_due:
                self.pad_push_due = True
                Foundation.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
                    PAD_PUSH_EVERY, False, lambda _timer: self.push_pads())

        def push_pads(self) -> None:
            self.pad_push_due = False
            self.view.evaluateJavaScript_completionHandler_(
                f"window.__vpinfePads && window.__vpinfePads({json.dumps(self.pad_state)})",
                None)

        def push_extras(self, *_args: Any) -> None:
            import GameController

            from common.host import system_pads

            state = []
            for one in GameController.GCController.controllers():
                if one.extendedGamepad() is None:
                    continue
                held = system_pads.extras_of(one)
                for element in held:
                    if element is not None and not any(element is seen
                                                       for seen in self.extras_watched):
                        self.extras_watched.append(element)
                        element.setValueChangedHandler_(self.push_extras)
                state.append(system_pads.pressed_extras(held))
            self.view.evaluateJavaScript_completionHandler_(
                f"window.__vpinfeExtras && window.__vpinfeExtras({json.dumps(state)})", None)

        def watch_extras(self) -> None:
            import GameController

            center = Foundation.NSNotificationCenter.defaultCenter()
            for name in (GameController.GCControllerDidConnectNotification,
                         GameController.GCControllerDidDisconnectNotification):
                center.addObserverForName_object_queue_usingBlock_(
                    name, None, None, self.push_extras)

        def open(self) -> None:
            if self.pads is not None:
                self.pads.start()
                try:
                    self.watch_extras()
                    self.extras_on = True
                except ImportError:
                    logger.info("GameController is not here, so no extra pad buttons are passed on")
            self.view.loadRequest_(Foundation.NSURLRequest.requestWithURL_(
                Foundation.NSURL.URLWithString_(args.url)))
            self.app.setPresentationOptions_(AppKit.NSApplicationPresentationHideDock
                                             | AppKit.NSApplicationPresentationHideMenuBar)
            self.bring_back("open")
            logger.info("window '%s' at %s level %d", args.name, tuple(self.frame),
                        FRONT_LEVEL)

        def bring_back(self, why: str) -> None:
            self.away = False
            self.settled_at = time.monotonic() + SETTLE_FOR
            if self.lowered:
                self.window.setLevel_(FRONT_LEVEL)
                self.lowered = False
            self.window.setLevel_(FRONT_LEVEL)
            self.window.setIgnoresMouseEvents_(False)
            self.table_pid = 0
            self.take_front()
            for delay in REORDER_AFTER:
                Foundation.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
                    delay, False, lambda _timer: self.take_front())
            logger.info("back on top (%s)", why)

        def take_front(self) -> None:
            if args.no_keyboard:
                self.window.orderFront_(None)
                return
            self.app.activateIgnoringOtherApps_(True)
            self.window.makeKeyAndOrderFront_(None)
            self.window.makeFirstResponder_(self.view)

        def ours(self) -> set[int]:
            """This process, VPinFE that started it with its other windows, and the table."""
            import psutil

            found = {os.getpid()}
            for pid in (os.getppid(), self.table_pid):
                if not pid:
                    continue
                try:
                    root = psutil.Process(pid)
                    found.update(child.pid for child in root.children(recursive=True))
                    found.add(root.pid)
                except psutil.Error:
                    continue
            return found

        def front_changed(self, pid: int) -> None:
            """Another app took the front: the windows give way to it, and come back to the
            front level when VPinFE or the table has it again."""
            if steps_aside(pid, self.ours()):
                if not self.away and time.monotonic() > self.settled_at:
                    self.away = True
                    self.window.setLevel_(NORMAL_LEVEL)
                    self.window.orderBack_(None)
                    logger.info("another app (pid %d) is in front; stepping aside", pid)
                return
            if self.away:
                self.away = False
                self.come_back()
                logger.info("VPinFE or its table is in front again; back on top")
            elif self.table_pid and not self.lowered:
                self.go_under_table()
            if self.table_pid:
                self.follow_now()

        def table_here(self) -> list[TableWindow]:
            return [one for one in self.table_windows()
                    if self.screen.contains_center_of(one.bounds)] if self.table_pid else []

        def come_back(self) -> None:
            """Back from level 0. With a table window on this screen the window stays down
            and `follow_step` raises it just under that window once it is at the front
            level; with none it goes straight up."""
            if self.table_here():
                self.lowered = True
                return
            self.lowered = False
            self.window.setLevel_(FRONT_LEVEL)
            self.window.orderFront_(None)

        def go_under_table(self) -> None:
            """Activating this window orders it to the front of its level, over a table
            window that is also at the front level."""
            here = self.table_here()
            if here and min(one.layer for one in here) >= FRONT_LEVEL:
                self.window.orderWindow_relativeTo_(
                    AppKit.NSWindowBelow, min(here, key=lambda one: one.layer).number)

        def play(self, pid: int) -> None:
            self.table_pid = pid
            self.window.setIgnoresMouseEvents_(True)
            logger.info("a table is up (pid %d); clicks go through", pid)
            if self.away:
                front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
                if front is not None:
                    self.front_changed(int(front.processIdentifier()))
            self.follow_now()

        def table_windows(self) -> list[TableWindow]:
            if not self.table_pid:
                return []
            import psutil

            try:
                tree = {self.table_pid, *(child.pid for child in psutil.Process(
                    self.table_pid).children(recursive=True))}
            except psutil.Error:
                tree = {self.table_pid}
            found = []
            listing = Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or ()
            for info in listing:
                if int(info.get("kCGWindowOwnerPID", -1)) not in tree:
                    continue
                bounds = info["kCGWindowBounds"]
                if bounds["Width"] < 64 or bounds["Height"] < 64:
                    continue
                found.append(TableWindow(
                    int(info["kCGWindowNumber"]), int(info.get("kCGWindowLayer", 0)),
                    Rect(bounds["X"], bounds["Y"], bounds["Width"], bounds["Height"])))
            return found

        def follow_now(self) -> None:
            """Read the table's windows, and go under one that sits below the front level;
            for the next 2 s, read again every 100 ms."""
            self.follow_until = time.monotonic() + FOLLOW_FOR
            if self.follow_timer is None:
                self.follow_timer = (
                    Foundation.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
                        FOLLOW_EVERY, True, lambda _timer: self.follow_tick()))
            self.follow_step_once()

        def follow_tick(self) -> None:
            if not self.table_pid or time.monotonic() > self.follow_until:
                if self.follow_timer is not None:
                    self.follow_timer.invalidate()
                    self.follow_timer = None
                return
            self.follow_step_once()

        def follow_step_once(self) -> None:
            if not self.table_pid or self.away:
                return
            step = follow_step(self.table_windows(), self.screen, self.lowered)
            if step is None:
                return
            action, number = step
            if action == "lower":
                self.window.setLevel_(NORMAL_LEVEL)
                self.window.orderWindow_relativeTo_(AppKit.NSWindowBelow, number)
                self.lowered = True
                logger.info("table window %d is below the front level; under it", number)
            else:
                self.window.setLevel_(FRONT_LEVEL)
                self.window.orderWindow_relativeTo_(AppKit.NSWindowBelow, number)
                self.lowered = False
                logger.info("table window %d is back at the front level; just under it",
                            number)

        def order(self, order: dict[str, Any]) -> None:
            if "play" in order:
                self.play(int(order["play"]))
            elif order.get("back"):
                self.bring_back("the table has exited")

        def read_key(self, event: Any) -> Any:
            if is_quit_key(int(event.modifierFlags()),
                           str(event.charactersIgnoringModifiers() or "")):
                self.quit("Command-Q")
                return None
            return event

        def quit(self, why: str) -> None:
            if self.stop_requested:
                return
            self.stop_requested = True
            logger.info("ending: %s", why)
            self.app.terminate_(None)

    host = Host()

    def activated(_self: Any, note: Any) -> None:
        host.front_changed(
            int(note.userInfo()[AppKit.NSWorkspaceApplicationKey].processIdentifier()))

    Delegate.activated_ = activated

    stopped = []
    signal.signal(signal.SIGTERM, lambda *_: stopped.append(True))

    def beat(_timer: Any) -> None:
        if stopped:
            host.quit("SIGTERM")

    Foundation.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
        SIGNAL_BEAT, True, beat)

    def read_orders() -> None:
        for line in sys.stdin:
            order = parse_order(line)
            if order is not None:
                AppHelper.callAfter(host.order, order)
        AppHelper.callAfter(host.quit, "stdin closed")

    import threading

    threading.Thread(target=read_orders, daemon=True, name="orders").start()
    host.open()
    host.app.run()
    return 0


if __name__ == "__main__":
    os._exit(run())
