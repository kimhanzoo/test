"""
Lõi của Scanner Bridge: nhận dữ liệu từ máy đọc mã (TCP/UDP/Serial)
và đưa dữ liệu vào một ô nhập liệu trên trang web qua Playwright.

Không phụ thuộc tkinter để có thể kiểm thử độc lập.
"""
from __future__ import annotations

import queue
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

StatusCb = Callable[[str], None]
MessageCb = Callable[[str, str], None]  # (text, nguồn)


# --------------------------------------------------------------------------
# Tách khung dữ liệu (một lần quét = một khung)
# --------------------------------------------------------------------------
DELIMITERS = {
    "Xuống dòng (CR / LF / CRLF)": b"\n",
    "Không có - tách theo thời gian nghỉ": None,
}


class Framer:
    """Gom luồng byte thành từng mã. Nếu bật tách theo xuống dòng thì mỗi CR, LF
    hoặc CRLF kết thúc một mã; phần còn dư (hoặc khi tắt) được đẩy ra khi luồng
    im lặng quá idle_timeout."""

    def __init__(self, delimiter: Optional[bytes], idle_timeout: float = 0.15):
        self.delimiter = delimiter
        self.idle_timeout = idle_timeout
        self.buf = bytearray()
        self.last = 0.0

    def feed(self, data: bytes) -> list[bytes]:
        self.buf.extend(data)
        self.last = time.monotonic()
        out = []
        if self.delimiter:
            while True:
                m = re.search(rb"[\r\n]+", self.buf)
                if not m:
                    break
                out.append(bytes(self.buf[: m.start()]))
                del self.buf[: m.end()]
        return [f for f in out if f.strip()]

    def flush_if_idle(self) -> list[bytes]:
        if self.buf and time.monotonic() - self.last >= self.idle_timeout:
            data = bytes(self.buf)
            self.buf.clear()
            return [data] if data.strip() else []
        return []


# --------------------------------------------------------------------------
# Xử lý nội dung mã
# --------------------------------------------------------------------------
@dataclass
class ProcessOptions:
    encoding: str = "utf-8"
    start_text: str = ""        # = "Output Start Text" đã cài trên thiết bị
    stop_text: str = ""         # = "Output Stop Text" đã cài trên thiết bị
    strip_spaces: bool = True
    ignore_texts: list[str] = field(default_factory=lambda: ["NoRead", "heartbeat"])
    dedupe_seconds: float = 0.0  # bỏ qua mã trùng trong N giây (0 = tắt)


class Processor:
    def __init__(self, opts: ProcessOptions):
        self.opts = opts
        self._last_text = None
        self._last_time = 0.0

    def process(self, raw: bytes) -> Optional[str]:
        o = self.opts
        try:
            text = raw.decode(o.encoding, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        text = text.replace("\x00", "")
        if o.strip_spaces:
            text = text.strip()
        if o.start_text and text.startswith(o.start_text):
            text = text[len(o.start_text):]
        if o.stop_text and text.endswith(o.stop_text):
            text = text[: -len(o.stop_text)]
        if o.strip_spaces:
            text = text.strip()
        text = text.strip("\r\n")
        if not text:
            return None
        if any(text.lower() == t.strip().lower() for t in o.ignore_texts if t.strip()):
            return None
        now = time.monotonic()
        if o.dedupe_seconds > 0 and text == self._last_text \
                and now - self._last_time < o.dedupe_seconds:
            return None
        self._last_text, self._last_time = text, now
        return text


# --------------------------------------------------------------------------
# Các bộ nhận dữ liệu
# --------------------------------------------------------------------------
class Receiver(threading.Thread):
    def __init__(self, on_data: Callable[[bytes, str], None], on_status: StatusCb,
                 delimiter: Optional[bytes], idle_timeout: float = 0.15):
        super().__init__(daemon=True)
        self.on_data = on_data
        self.on_status = on_status
        self.delimiter = delimiter
        self.idle_timeout = idle_timeout
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    @property
    def stopped(self):
        return self._stop.is_set()

    def _pump_socket(self, sock: socket.socket, source: str):
        framer = Framer(self.delimiter, self.idle_timeout)
        sock.settimeout(0.05)
        while not self.stopped:
            try:
                data = sock.recv(4096)
                if not data:
                    break
                frames = framer.feed(data)
            except socket.timeout:
                frames = []
            except OSError:
                break
            frames += framer.flush_if_idle()
            for f in frames:
                self.on_data(f, source)
        if framer.buf.strip():
            self.on_data(bytes(framer.buf), source)


class TcpServerReceiver(Receiver):
    """PC lắng nghe. Trên thiết bị chọn giao thức 'TCP Client',
    TCP Dst Addr = IP của PC, TCP Dst Port = cổng này."""

    def __init__(self, host: str, port: int, **kw):
        super().__init__(**kw)
        self.host, self.port = host or "0.0.0.0", port

    def run(self):
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self.host, self.port))
            srv.listen(5)
            srv.settimeout(0.5)
        except OSError as e:
            self.on_status(f"Lỗi mở cổng TCP {self.host}:{self.port}: {e}")
            return
        self.on_status(f"Đang chờ thiết bị kết nối tới TCP {self.host}:{self.port}")
        try:
            while not self.stopped:
                try:
                    conn, addr = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._client, args=(conn, addr), daemon=True).start()
        finally:
            srv.close()
        self.on_status("Đã dừng TCP Server")

    def _client(self, conn, addr):
        src = f"{addr[0]}:{addr[1]}"
        self.on_status(f"Thiết bị đã kết nối: {src}")
        with conn:
            self._pump_socket(conn, src)
        if not self.stopped:
            self.on_status(f"Thiết bị ngắt kết nối: {src}")


class TcpClientReceiver(Receiver):
    """PC kết nối tới thiết bị. Trên thiết bị chọn giao thức 'TCP Server'."""

    def __init__(self, host: str, port: int, reconnect: float = 3.0, **kw):
        super().__init__(**kw)
        self.host, self.port, self.reconnect = host, port, reconnect

    def run(self):
        while not self.stopped:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=3)
            except OSError as e:
                self.on_status(f"Không kết nối được {self.host}:{self.port} ({e}). "
                               f"Thử lại sau {self.reconnect:.0f}s")
                self._stop.wait(self.reconnect)
                continue
            self.on_status(f"Đã kết nối tới thiết bị {self.host}:{self.port}")
            with sock:
                self._pump_socket(sock, f"{self.host}:{self.port}")
            if not self.stopped:
                self.on_status("Mất kết nối, đang kết nối lại...")
                self._stop.wait(1)
        self.on_status("Đã dừng TCP Client")


class UdpReceiver(Receiver):
    """PC lắng nghe UDP. Trên thiết bị chọn 'UDP', UDP Dst Ip = IP PC."""

    def __init__(self, host: str, port: int, **kw):
        super().__init__(**kw)
        self.host, self.port = host or "0.0.0.0", port

    def run(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.settimeout(0.5)
        except OSError as e:
            self.on_status(f"Lỗi mở cổng UDP {self.host}:{self.port}: {e}")
            return
        self.on_status(f"Đang nghe UDP {self.host}:{self.port}")
        with sock:
            while not self.stopped:
                try:
                    data, addr = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                except OSError:
                    break
                src = f"{addr[0]}:{addr[1]}"
                if self.delimiter:
                    framer = Framer(self.delimiter, 0)
                    frames = framer.feed(data) + ([bytes(framer.buf)] if framer.buf.strip() else [])
                else:
                    frames = [data]
                for f in frames:
                    self.on_data(f, src)
        self.on_status("Đã dừng UDP")


class SerialReceiver(Receiver):
    """Cổng RS-232. Trên thiết bị chọn 'Serial' với cùng baudrate/data bits/parity/stop bits."""

    def __init__(self, port: str, baudrate: int, bytesize: int, parity: str,
                 stopbits: float, **kw):
        super().__init__(**kw)
        self.port, self.baudrate, self.bytesize = port, baudrate, bytesize
        self.parity, self.stopbits = parity, stopbits

    def run(self):
        try:
            import serial  # pyserial
        except ImportError:
            self.on_status("Thiếu thư viện pyserial: pip install pyserial")
            return
        while not self.stopped:
            try:
                ser = serial.Serial(self.port, self.baudrate, bytesize=self.bytesize,
                                    parity=self.parity, stopbits=self.stopbits, timeout=0.05)
            except Exception as e:  # noqa: BLE001
                self.on_status(f"Không mở được {self.port}: {e}. Thử lại sau 3s")
                self._stop.wait(3)
                continue
            self.on_status(f"Đã mở {self.port} @ {self.baudrate}")
            framer = Framer(self.delimiter, self.idle_timeout)
            try:
                while not self.stopped:
                    data = ser.read(ser.in_waiting or 1)
                    frames = framer.feed(data) if data else []
                    frames += framer.flush_if_idle()
                    for f in frames:
                        self.on_data(f, self.port)
            except Exception as e:  # noqa: BLE001
                self.on_status(f"Lỗi cổng {self.port}: {e}")
            finally:
                ser.close()
        self.on_status(f"Đã đóng {self.port}")


def list_serial_ports() -> list[str]:
    try:
        from serial.tools import list_ports
        return [p.device for p in list_ports.comports()]
    except Exception:  # noqa: BLE001
        return []


def local_ips() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ips)


# --------------------------------------------------------------------------
# Điều khiển trình duyệt
# --------------------------------------------------------------------------
PICKER_JS = r"""
() => new Promise((resolve) => {
  if (window.__sbPickerActive) return;
  window.__sbPickerActive = true;
  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;' +
    'border:3px solid #e11d48;background:rgba(225,29,72,.12);border-radius:3px;transition:all .05s';
  const tip = document.createElement('div');
  tip.textContent = 'Scanner Bridge: bấm vào ô nhập liệu cần điền (Esc để huỷ)';
  tip.style.cssText = 'position:fixed;top:8px;left:50%;transform:translateX(-50%);z-index:2147483647;' +
    'background:#111;color:#fff;padding:8px 14px;border-radius:6px;font:14px sans-serif;pointer-events:none';
  document.documentElement.append(box, tip);
  const esc = (s) => (window.CSS && CSS.escape) ? CSS.escape(s) : s.replace(/[^a-zA-Z0-9_-]/g, '\\$&');
  const uniq = (sel) => { try { return document.querySelectorAll(sel).length === 1; } catch (e) { return false; } };
  function selectorFor(el) {
    if (el.id && uniq('#' + esc(el.id))) return '#' + esc(el.id);
    const tag = el.tagName.toLowerCase();
    for (const a of ['name', 'data-testid', 'data-test', 'aria-label', 'placeholder', 'formcontrolname']) {
      const v = el.getAttribute(a);
      if (v) { const s = `${tag}[${a}="${v.replace(/"/g, '\\"')}"]`; if (uniq(s)) return s; }
    }
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur !== document.documentElement) {
      let part = cur.tagName.toLowerCase();
      if (cur.id && uniq('#' + esc(cur.id))) { parts.unshift('#' + esc(cur.id)); break; }
      const parent = cur.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
        if (same.length > 1) part += `:nth-of-type(${same.indexOf(cur) + 1})`;
      }
      parts.unshift(part);
      if (uniq(parts.join(' > '))) break;
      cur = parent;
    }
    return parts.join(' > ');
  }
  function onMove(e) {
    const r = e.target.getBoundingClientRect();
    Object.assign(box.style, {left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px'});
  }
  function done(val) {
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('mousedown', block, true);
    document.removeEventListener('keydown', onKey, true);
    box.remove(); tip.remove();
    window.__sbPickerActive = false;
    resolve(val);
  }
  function block(e) { e.preventDefault(); e.stopPropagation(); }
  function onClick(e) { block(e); done(selectorFor(e.target)); }
  function onKey(e) { if (e.key === 'Escape') { block(e); done(null); } }
  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
  document.addEventListener('mousedown', block, true);
  document.addEventListener('keydown', onKey, true);
})
"""

# Dự phòng khi locator.fill/press không dùng được: đặt value theo kiểu
# tương thích React/Vue/Angular, phát sự kiện input/change rồi giả lập Enter.
JS_FILL = r"""
(el, [text, enter]) => {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  if (el.isContentEditable) el.textContent = text;
  else if (setter) setter.call(el, text); else el.value = text;
  el.dispatchEvent(new Event('input', {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  if (enter) {
    for (const t of ['keydown', 'keypress', 'keyup'])
      el.dispatchEvent(new KeyboardEvent(t, {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true}));
    if (el.form) { if (el.form.requestSubmit) el.form.requestSubmit(); else el.form.submit(); }
  }
}
"""

BROWSER_ARGS = [
    # giữ trang chạy bình thường kể cả khi cửa sổ bị thu nhỏ/che khuất
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=CalculateNativeWinOcclusion",
]


@dataclass
class WebOptions:
    url: str = ""
    selector: str = ""
    browser: str = "msedge"        # msedge | chrome | chromium
    profile_dir: str = ""
    clear_before: bool = True
    press_enter: bool = True
    delay_after_ms: int = 300
    timeout_ms: int = 5000
    headless: bool = False
    executable_path: str = ""      # tuỳ chọn: đường dẫn file chrome.exe/msedge.exe


class BrowserWorker(threading.Thread):
    """Mọi lệnh Playwright chạy trong MỘT luồng duy nhất (Playwright sync không thread-safe)."""

    def __init__(self, opts: WebOptions, on_status: StatusCb,
                 on_picked: Callable[[Optional[str]], None] = lambda s: None,
                 on_result: Callable[[str, bool, str], None] = lambda t, ok, m: None):
        super().__init__(daemon=True)
        self.opts = opts
        self.on_status = on_status
        self.on_picked = on_picked
        self.on_result = on_result
        self.cmds: "queue.Queue[tuple]" = queue.Queue()
        self._pw = None
        self.ctx = None
        self.page = None

    # ---- API gọi từ luồng khác ----
    def open(self):
        self.cmds.put(("open",))

    def pick(self):
        self.cmds.put(("pick",))

    def inject(self, text: str):
        self.cmds.put(("inject", text))

    def shutdown(self):
        self.cmds.put(("quit",))

    # ---- luồng làm việc ----
    def run(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.on_status("Thiếu thư viện playwright: pip install playwright")
            return
        self._pw = sync_playwright().start()
        try:
            while True:
                cmd = self.cmds.get()
                try:
                    if cmd[0] == "quit":
                        break
                    if cmd[0] == "open":
                        self._ensure_page(navigate=True)
                    elif cmd[0] == "pick":
                        self._do_pick()
                    elif cmd[0] == "inject":
                        self._do_inject(cmd[1])
                except Exception as e:  # noqa: BLE001
                    msg = str(e).splitlines()[0] if str(e) else repr(e)
                    if cmd[0] == "inject":
                        self.on_result(cmd[1], False, msg)
                    else:
                        self.on_status(f"Lỗi trình duyệt: {msg}")
        finally:
            try:
                if self.ctx:
                    self.ctx.close()
            except Exception:  # noqa: BLE001
                pass
            self._pw.stop()

    def _launch(self):
        o = self.opts
        kwargs = dict(headless=o.headless, args=BROWSER_ARGS, no_viewport=True)
        if o.executable_path:
            kwargs["executable_path"] = o.executable_path
        elif o.browser in ("msedge", "chrome"):
            kwargs["channel"] = o.browser
        if o.profile_dir:
            self.ctx = self._pw.chromium.launch_persistent_context(o.profile_dir, **kwargs)
        else:
            browser = self._pw.chromium.launch(**{k: v for k, v in kwargs.items() if k != "no_viewport"})
            self.ctx = browser.new_context(no_viewport=True)
        self.ctx.on("close", lambda *_: setattr(self, "ctx", None))
        self.on_status(f"Đã mở trình duyệt ({o.browser})")

    def _ctx_alive(self) -> bool:
        if not self.ctx:
            return False
        try:
            _ = self.ctx.pages
            return True
        except Exception:  # noqa: BLE001
            return False

    def _ensure_page(self, navigate=False):
        if not self._ctx_alive():
            self.ctx = None
            self.page = None
            self._launch()
        if self.page is None or self.page.is_closed():
            pages = [p for p in self.ctx.pages if not p.is_closed()]
            # ưu tiên tab đang mở đúng trang đã cấu hình
            host = self.opts.url.split("//")[-1].split("/")[0] if self.opts.url else ""
            match = [p for p in pages if host and host in p.url]
            self.page = (match or pages or [None])[-1] or self.ctx.new_page()
            if not match:
                navigate = True
        if navigate and self.opts.url:
            if not self.page.url.startswith(self.opts.url):
                self.page.goto(self.opts.url, wait_until="domcontentloaded")
            self.on_status(f"Trang: {self.page.url}")
        return self.page

    def _do_pick(self):
        page = self._ensure_page()
        try:
            page.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        self.on_status("Hãy bấm vào ô nhập liệu trên trang web...")
        sel = page.evaluate(PICKER_JS)
        self.on_picked(sel)

    def _do_inject(self, text: str):
        o = self.opts
        if not o.selector:
            raise RuntimeError("Chưa chọn ô nhập liệu (CSS selector)")
        page = self._ensure_page()
        loc = page.locator(o.selector).first
        loc.wait_for(state="attached", timeout=o.timeout_ms)
        method = "fill"
        try:
            if o.clear_before:
                loc.fill(text, timeout=o.timeout_ms)
            else:
                loc.press("End", timeout=o.timeout_ms)
                loc.press_sequentially(text, timeout=o.timeout_ms)
            if o.press_enter:
                loc.press("Enter", timeout=o.timeout_ms)
        except Exception:  # noqa: BLE001
            method = "js"
            if not o.clear_before:
                text = (loc.input_value() if loc.count() else "") + text
            loc.evaluate(JS_FILL, [text, o.press_enter], timeout=o.timeout_ms)
        if o.delay_after_ms:
            page.wait_for_timeout(o.delay_after_ms)
        self.on_result(text, True, method)
