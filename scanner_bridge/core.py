"""
Lõi của Scanner Bridge: nhận dữ liệu từ máy đọc mã (TCP / UDP / RS-232),
tách từng mã và làm sạch nội dung. Không phụ thuộc giao diện.
"""
from __future__ import annotations

import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

StatusCb = Callable[[str], None]
DataCb = Callable[[bytes, str], None]          # (dữ liệu, nguồn)
ConnCb = Callable[[bool, str], None]           # (đã kết nối?, nguồn)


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
# Làm sạch nội dung mã
# --------------------------------------------------------------------------
@dataclass
class ProcessOptions:
    encoding: str = "utf-8"
    start_text: str = ""        # = "Output Start Text" đã cài trên thiết bị
    stop_text: str = ""         # = "Output Stop Text" đã cài trên thiết bị
    strip_spaces: bool = True
    strip_control: bool = True  # bỏ ký tự điều khiển vô hình (STX, ETX, TAB...)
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
            text = raw.decode(o.encoding or "utf-8", errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        text = text.replace("\x00", "")
        if o.strip_control:
            text = "".join(ch for ch in text if ch.isprintable() or ch in "\r\n")
        if o.strip_spaces:
            text = text.strip()
        if o.start_text and text.startswith(o.start_text):
            text = text[len(o.start_text):]
        if o.stop_text and text.endswith(o.stop_text):
            text = text[: -len(o.stop_text)]
        text = text.strip() if o.strip_spaces else text.strip("\r\n")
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
# Các bộ nhận dữ liệu (mỗi bộ là một luồng riêng)
# --------------------------------------------------------------------------
class Receiver(threading.Thread):
    def __init__(self, on_data: DataCb, on_status: StatusCb,
                 delimiter: Optional[bytes], idle_timeout: float = 0.15,
                 on_conn: Optional[ConnCb] = None):
        super().__init__(daemon=True)
        self.on_data = on_data
        self.on_status = on_status
        self.on_conn = on_conn or (lambda ok, src: None)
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
    """PC lắng nghe. Trên thiết bị bật 'TCP Client Protocol',
    TCP Dest. Address = IP của PC, TCP Dest. Port = cổng này."""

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
        self.on_conn(True, src)
        with conn:
            self._pump_socket(conn, src)
        self.on_conn(False, src)
        if not self.stopped:
            self.on_status(f"Thiết bị ngắt kết nối: {src}")


class TcpClientReceiver(Receiver):
    """PC kết nối tới thiết bị. Trên thiết bị bật 'TCP Server Protocol'."""

    def __init__(self, host: str, port: int, reconnect: float = 3.0, **kw):
        super().__init__(**kw)
        self.host, self.port, self.reconnect = host, port, reconnect

    def run(self):
        src = f"{self.host}:{self.port}"
        while not self.stopped:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=3)
            except OSError as e:
                self.on_status(f"Không kết nối được {src} ({e}). "
                               f"Thử lại sau {self.reconnect:.0f}s")
                self._stop.wait(self.reconnect)
                continue
            self.on_status(f"Đã kết nối tới thiết bị {src}")
            self.on_conn(True, src)
            with sock:
                self._pump_socket(sock, src)
            self.on_conn(False, src)
            if not self.stopped:
                self.on_status("Mất kết nối, đang kết nối lại...")
                self._stop.wait(1)
        self.on_status("Đã dừng TCP Client")


class UdpReceiver(Receiver):
    """PC lắng nghe UDP. Trên thiết bị bật UDP, UDP Dst Ip = IP của PC."""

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
        seen = set()
        with sock:
            while not self.stopped:
                try:
                    data, addr = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                except OSError:
                    break
                src = f"{addr[0]}:{addr[1]}"
                if addr[0] not in seen:
                    seen.add(addr[0])
                    self.on_status(f"Nhận dữ liệu UDP từ {addr[0]}")
                    self.on_conn(True, src)
                if self.delimiter:
                    framer = Framer(self.delimiter, 0)
                    frames = framer.feed(data) + ([bytes(framer.buf)] if framer.buf.strip() else [])
                else:
                    frames = [data]
                for f in frames:
                    self.on_data(f, src)
        self.on_status("Đã dừng UDP")


class SerialReceiver(Receiver):
    """Cổng RS-232. Trên thiết bị bật Serial Protocol với cùng thông số."""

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
            self.on_conn(True, self.port)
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
                self.on_conn(False, self.port)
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
    ips.discard("127.0.0.1")
    return sorted(ips)


# --------------------------------------------------------------------------
# JavaScript chạy trong trang web
# --------------------------------------------------------------------------
# Chế độ chọn ô: người dùng bấm vào một phần tử, kết quả (CSS selector) được
# ghi vào window.__sbPicked ('' nếu huỷ) để app đọc lại.
PICKER_JS = r"""
(() => {
  if (window.__sbPickerActive) return;
  window.__sbPickerActive = true;
  window.__sbPicked = undefined;
  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;' +
    'border:2px solid #2563eb;background:rgba(37,99,235,.12);border-radius:4px;transition:all .06s';
  const tip = document.createElement('div');
  tip.textContent = 'Bấm vào ô nhập liệu cần điền mã  •  Esc để huỷ';
  tip.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:2147483647;' +
    'background:#1e293b;color:#fff;padding:9px 16px;border-radius:999px;font:600 13px Segoe UI,sans-serif;' +
    'box-shadow:0 6px 20px rgba(0,0,0,.25);pointer-events:none';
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
    window.__sbPicked = val;
  }
  function block(e) { e.preventDefault(); e.stopPropagation(); }
  function onClick(e) { block(e); done(selectorFor(e.target)); }
  function onKey(e) { if (e.key === 'Escape') { block(e); done(''); } }
  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
  document.addEventListener('mousedown', block, true);
  document.addEventListener('keydown', onKey, true);
})();
"""

PICKER_CANCEL_JS = r"""
(() => { if (window.__sbPickerActive) document.dispatchEvent(
  new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); })();
"""

# Điền giá trị (tương thích React/Vue/Angular), đặt focus để phím Enter thật
# đi vào đúng ô, và nháy viền xanh để dễ nhìn. Trả về 'ok' hoặc 'notfound'.
FILL_JS = r"""
((sel, text, clear) => {
  let el;
  try { el = document.querySelector(sel); } catch (e) { return 'badselector'; }
  if (!el) return 'notfound';
  el.scrollIntoView({block: 'center', inline: 'nearest'});
  el.focus();
  const isTA = el instanceof HTMLTextAreaElement;
  const val = clear ? text : ((el.isContentEditable ? el.textContent : el.value) || '') + text;
  if (el.isContentEditable) el.textContent = val;
  else {
    const proto = isTA ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) setter.call(el, val); else el.value = val;
  }
  el.dispatchEvent(new Event('input', {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  const o = el.style.outline, t = el.style.transition;
  el.style.transition = 'outline-color .4s'; el.style.outline = '3px solid #22c55e';
  setTimeout(() => { el.style.outline = o; el.style.transition = t; }, 600);
  return 'ok';
})
"""

# Dự phòng: giả lập Enter bằng JavaScript (+ submit form nếu có)
JS_ENTER = r"""
((sel) => {
  const el = document.querySelector(sel);
  if (!el) return 'notfound';
  for (const t of ['keydown', 'keypress', 'keyup'])
    el.dispatchEvent(new KeyboardEvent(t, {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true}));
  if (el.form) { if (el.form.requestSubmit) el.form.requestSubmit(); else el.form.submit(); }
  return 'ok';
})
"""
