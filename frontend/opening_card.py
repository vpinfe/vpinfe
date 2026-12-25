"""A frame on the Score View screen, for setting which part of it a bezel shows.

The frame is a page served from this process, as the rotation test card is (`screen_card`),
so it moves without a new window. Black outside it, a bright edge and a grid inside it, and
its numbers in a corner. The Manager moves it with `move`; on the device itself the arrow
keys move it, Shift with an arrow sizes it, a mouse drags it and sizes it from its corners
and edges, Enter keeps it and Escape leaves it as it was. Either side's change is the next
thing the other reads from `state`.

The pointer is hidden until a mouse moves, and hidden again `IDLE` after it stops, so it
does not sit over the bezel being lined up. The handles on the corners and edges show with it.

`state` is also the Manager saying the frame is still wanted: a frame left for `HOLD` with
no one asking closes itself, so a Manager that goes away takes the frame with it. `HOLD`
has to stay above how often the Manager page asks. The page closes itself once nothing
answers for `GIVE_UP`.

A key pressed with a modifier held (Alt+Tab, Cmd+Tab) is left alone so the window can still
be switched away from, and the page ignores keys for `GRACE` after it loads and after each
time its window takes focus, since the compositor can place it long after it loads.

The rectangle is in the units the screen's listed size is in, so what the page draws and
what the Manager draws agree whatever the display scaling.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from common.values import fit_rect
from frontend import screen_numbers, webkit_manager
from frontend.chromium_manager import ChromiumManager

logger = logging.getLogger("vpinfe.frontend.opening_card")

POLL = 0.3
GIVE_UP = 6.0
HOLD = 8.0
GRACE = 1.0
IDLE = 3.0
GRIPS = ("nw", "ne", "sw", "se", "n", "s", "w", "e")

KEPT = "kept"
LEFT = "left"

_STYLE = (
    "html,body{margin:0;height:100%;background:#000;overflow:hidden;"
    "font-family:system-ui,sans-serif}"
    "body,.frame,.grip{cursor:none}"
    ".frame{position:fixed;box-sizing:border-box;box-shadow:inset 0 0 0 2px #ff8a1f;"
    "background-color:rgba(255,138,31,.1);"
    "background-image:linear-gradient(rgba(255,138,31,.35) 1px,transparent 1px),"
    "linear-gradient(90deg,rgba(255,138,31,.35) 1px,transparent 1px);"
    "background-size:100px 100px;overflow:hidden;touch-action:none;user-select:none}"
    ".numbers{position:absolute;left:2px;top:2px;padding:.6vmin 1.4vmin;background:#ff8a1f;"
    "color:#0f0722;font:700 3vmin ui-monospace,Menlo,monospace;white-space:nowrap;"
    "pointer-events:none}"
    # A grip is a strip along an edge or a square on a corner, a fraction of the frame's own size
    # so a small frame keeps a middle to move it by. The mark is drawn only while a mouse is in use.
    ".grip{position:absolute;--g:min(4vmin,30%)}"
    ".grip::after{content:'';position:absolute;width:1.8vmin;height:1.8vmin;"
    "background:#ff8a1f;box-shadow:0 0 0 2px #0f0722;display:none}"
    "body.mouse .grip::after{display:block}"
    ".nw,.ne,.sw,.se{width:var(--g);height:var(--g)}"
    ".n,.s{left:var(--g);right:var(--g);height:var(--g)}"
    ".w,.e{top:var(--g);bottom:var(--g);width:var(--g)}"
    ".nw,.n,.ne{top:0}.sw,.s,.se{bottom:0}.nw,.w,.sw{left:0}.ne,.e,.se{right:0}"
    ".nw::after,.n::after,.ne::after{top:0}.sw::after,.s::after,.se::after{bottom:0}"
    ".nw::after,.w::after,.sw::after{left:0}.ne::after,.e::after,.se::after{right:0}"
    ".n::after,.s::after{left:50%;margin-left:-.9vmin}"
    ".w::after,.e::after{top:50%;margin-top:-.9vmin}"
    "body.mouse .frame{cursor:move}"
    "body.mouse .nw,body.mouse .se{cursor:nwse-resize}"
    "body.mouse .ne,body.mouse .sw{cursor:nesw-resize}"
    "body.mouse .n,body.mouse .s{cursor:ns-resize}"
    "body.mouse .w,body.mouse .e{cursor:ew-resize}")

# The step grows to 10 once an arrow has been held for a while. A drag is worked out from where
# the pointer started, as a fraction of the window, so it is in the screen's own units whatever the
# scaling; what it makes is shown at once and sent on, one message at a time with the latest in it.
_SCRIPT = (
    "let rect=null,size=null,failing=0,born=Date.now(),held=0,drag=null,gen=0,"
    "queued=null,flying=false,hide=null;"
    "const frame=document.getElementById('frame'),numbers=document.getElementById('numbers');"
    "function show(state){rect=state.rect;size=state.size;"
    "frame.style.left=rect[0]/size[0]*100+'%';frame.style.top=rect[1]/size[1]*100+'%';"
    "frame.style.width=rect[2]/size[0]*100+'%';frame.style.height=rect[3]/size[1]*100+'%';"
    "numbers.textContent=rect[0]+', '+rect[1]+' \\u00b7 '+rect[2]+' \\u00d7 '+rect[3];}"
    "async function ask(){const was=gen;try{"
    "const answer=await fetch('/state',{cache:'no-store'});const state=await answer.json();"
    "if(!drag&&!flying&&was===gen)show(state);failing=0;"
    "}catch(e){failing=failing||Date.now();"
    "if(Date.now()-failing>GIVE_UP)window.close();}}"
    "async function send(path,body){try{"
    "const answer=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},"
    "body:JSON.stringify(body)});if(answer.ok&&path==='/nudge')show(await answer.json());"
    "else if(answer.ok&&path==='/set'){const state=await answer.json();"
    "if(!drag&&!queued)show(state);}"
    "}catch(e){}}"
    "async function put(one){queued=one;if(flying)return;flying=true;"
    "while(queued){const next=queued;queued=null;await send('/set',{rect:next});}"
    "flying=false;gen++;}"
    "ask();setInterval(ask,POLL);"
    "addEventListener('focus',()=>{born=Date.now();});"
    "const ARROWS={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};"
    "addEventListener('keyup',()=>{held=0;});"
    "addEventListener('keydown',(e)=>{"
    "if(e.ctrlKey||e.altKey||e.metaKey||Date.now()-born<GRACE)return;"
    "if(ARROWS[e.key]){e.preventDefault();held=e.repeat?held+1:0;"
    "const step=held>12?10:1,by=ARROWS[e.key];"
    "send('/nudge',{dx:by[0]*step,dy:by[1]*step,size:e.shiftKey});}"
    "else if(e.key==='Enter'||e.key==='Escape'){e.preventDefault();"
    "send('/finish',{how:e.key==='Enter'?'kept':'left'});}});"
    "function wake(){document.body.classList.add('mouse');clearTimeout(hide);"
    "hide=setTimeout(()=>{if(!drag)document.body.classList.remove('mouse');},IDLE);}"
    "addEventListener('pointermove',(e)=>{if(e.pointerType==='mouse')wake();});"
    "function dragged(e){"
    "const from=drag.from,grip=drag.grip,across=size[0],down=size[1];"
    "const dx=(e.clientX-drag.x)/innerWidth*across,dy=(e.clientY-drag.y)/innerHeight*down;"
    "const least=Math.max(1,Math.round(Math.min(across,down)*0.02));"
    "const clamp=(v,lo,hi)=>Math.round(Math.min(Math.max(lo,hi),Math.max(lo,v)));"
    "let x=from[0],y=from[1],w=from[2],h=from[3];const right=x+w,bottom=y+h;"
    "if(grip==='move'){x=clamp(x+dx,0,across-w);y=clamp(y+dy,0,down-h);}"
    "else{"
    "if(grip.includes('w')){x=clamp(x+dx,0,right-least);w=right-x;}"
    "if(grip.includes('e'))w=clamp(w+dx,least,across-x);"
    "if(grip.includes('n')){y=clamp(y+dy,0,bottom-least);h=bottom-y;}"
    "if(grip.includes('s'))h=clamp(h+dy,least,down-y);}"
    "return [x,y,w,h];}"
    "frame.addEventListener('pointerdown',(e)=>{"
    "if(e.button||!rect)return;e.preventDefault();"
    "const grip=e.target.dataset&&e.target.dataset.grip||'move';"
    "drag={grip,x:e.clientX,y:e.clientY,from:rect.slice(),now:null};gen++;"
    "if(e.pointerType==='mouse')wake();"
    "try{frame.setPointerCapture(e.pointerId);}catch(_){}});"
    "frame.addEventListener('pointermove',(e)=>{if(!drag)return;"
    "if(!e.buttons){release();return;}"
    "drag.now=dragged(e);show({rect:drag.now,size});put(drag.now);});"
    "function release(){if(!drag)return;const last=drag.now;drag=null;gen++;"
    "if(last)put(last);if(document.body.classList.contains('mouse'))wake();}"
    "frame.addEventListener('pointerup',release);"
    "frame.addEventListener('pointercancel',release);"
    "frame.addEventListener('lostpointercapture',release);"
    "addEventListener('blur',release);")


def page() -> str:
    # Each word is replaced wherever it appears, so no other name in the script may contain one.
    script = _SCRIPT.replace("GIVE_UP", str(int(GIVE_UP * 1000))).replace(
        "POLL", str(int(POLL * 1000))).replace("GRACE", str(int(GRACE * 1000))).replace(
        "IDLE", str(int(IDLE * 1000)))
    grips = "".join(f'<div class="grip {one}" data-grip="{one}"></div>' for one in GRIPS)
    return (
        '<!doctype html><html><head><meta charset=utf-8><title>VPinFE</title>'
        f"<style>{_STYLE}</style></head><body>"
        '<div class="frame" id="frame"><div class="numbers" id="numbers"></div>'
        f"{grips}</div>"
        f"<script>{script}</script></body></html>")


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, size: tuple[int, int], rect: Sequence[int]) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.size = size
        self.rect = fit_rect(rect, *size)
        self.done = ""
        self.held = threading.Lock()

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"

    def seen(self) -> dict[str, Any]:
        with self.held:
            return {"rect": list(self.rect), "size": list(self.size)}

    def answer(self) -> dict[str, Any]:
        """The frame's place and how it was left, which is forgotten once read."""
        with self.held:
            done, self.done = self.done, ""
            return {"rect": list(self.rect), "done": done}

    def put(self, rect: Sequence[int]) -> None:
        with self.held:
            self.rect = fit_rect(rect, *self.size)
            self.done = ""

    def nudge(self, dx: int, dy: int, sizing: bool) -> dict[str, Any]:
        with self.held:
            x, y, width, height = self.rect
            self.rect = fit_rect([x, y, width + dx, height + dy] if sizing
                                 else [x + dx, y + dy, width, height], *self.size)
        return self.seen()


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        route = self.path.split("?", 1)[0]
        if route == "/":
            self._send("text/html; charset=utf-8", page().encode())
        elif route == "/state":
            self._send("application/json", json.dumps(self.server.seen()).encode())
        else:
            self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
        route = self.path.split("?", 1)[0]
        origin = self.headers.get("Origin")
        if route not in ("/nudge", "/set", "/finish") or (
                origin is not None and origin != self.server.address.rstrip("/")):
            self.send_error(403 if route in ("/nudge", "/set", "/finish") else 404)
            return
        try:
            said = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            if route == "/nudge":
                answer = self.server.nudge(int(said["dx"]), int(said["dy"]), bool(said["size"]))
                self._send("application/json", json.dumps(answer).encode())
            elif route == "/set":
                rect = [int(one) for one in said["rect"]]
                if len(rect) != 4:
                    raise ValueError("a rectangle is four numbers")
                self.server.put(rect)
                self._send("application/json", json.dumps(self.server.seen()).encode())
            else:
                with self.server.held:
                    self.server.done = KEPT if said.get("how") == "kept" else LEFT
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
        except (ValueError, KeyError, TypeError):
            self.send_error(400)

    def _send(self, kind: str, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - http.server's
        logger.debug(format, *args)


class _Open:
    def __init__(self, server: _Server, number: int, manager: ChromiumManager, compositor: Any,
                 focus: str | None, opened: list[screen_numbers.Opened]) -> None:
        self.kept = time.monotonic()
        self.server = server
        self.number = number
        self.manager = manager
        self.compositor = compositor
        self.focus = focus
        self.opened = opened

    def showing(self) -> bool:
        return any(proc.poll() is None for _screen, proc, _errors in self.opened)


_lock = threading.RLock()
_card: _Open | None = None


def is_open() -> bool:
    with _lock:
        return _card is not None and _card.showing()


def _watch(held: _Open) -> None:
    while True:
        time.sleep(1.0)
        with _lock:
            if _card is not held:
                return
            if not held.showing() or time.monotonic() - held.kept > HOLD:
                close()
                return


def state() -> dict[str, Any]:
    """Where the frame is and how it was left, saying it is still wanted.

    `up` is whether the window is still showing; `done` is `KEPT` or `LEFT` once Enter or
    Escape was pressed on the device, and empty until then. It is given once, so a caller
    that could not act on it does not see it again.
    """
    with _lock:
        if _card is None:
            return {"up": False, "rect": [], "done": ""}
        _card.kept = time.monotonic()
        return {"up": _card.showing(), **_card.server.answer()}


def move(rect: Sequence[int]) -> None:
    """Put the open frame at `rect`. Nothing happens where none is open."""
    with _lock:
        if _card is not None:
            _card.server.put(rect)


def show(screen: Any, rect: Sequence[int]) -> None:
    """Open the frame on `screen` at `rect`, or move the one already open there.

    Blocking while the compositor places the window. Raises what stopped a window opening
    at all; a window that opened and then closed shows as `is_open()` being False.
    """
    global _card
    with _lock:
        if (_card is not None and _card.showing() and _card.number == screen.number
                and _card.server.size == (int(screen.width), int(screen.height))):
            _card.server.put(rect)
            state()
            return
        close()
        server = _Server((int(screen.width), int(screen.height)), rect)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()
        try:
            manager = webkit_manager.make_manager()
            compositor = screen_numbers.window_commands()
            held = _card = _Open(server, screen.number, manager, compositor,
                                 screen_numbers.focused(compositor), [])
            held.opened.append(
                screen_numbers.launch(manager, screen, server.address, keys=True))
            if compositor is not None:
                screen_numbers.place_all(manager, compositor, held.opened,
                                         lambda _screen: server.address)
                screen_numbers.take_focus(compositor, held.opened)
        except BaseException:
            if _card is None:
                _stop_serving(server)
            else:
                close()
            raise
        threading.Thread(target=_watch, args=(held,), daemon=True).start()


def _stop_serving(server: _Server) -> None:
    server.shutdown()
    server.server_close()


def close() -> None:
    """Close the frame. Nothing happens where none is open."""
    global _card
    with _lock:
        held, _card = _card, None
        if held is None:
            return
        try:
            for one in held.opened:
                try:
                    screen_numbers.report(*one)
                except Exception:  # noqa: BLE001 - the window is still closed below
                    logger.debug("Reading the frame window's output failed", exc_info=True)
            held.manager.terminate_all()
            screen_numbers.refocus(held.compositor, held.focus)
        finally:
            _stop_serving(held.server)
