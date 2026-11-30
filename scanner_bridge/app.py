"""
Scanner Bridge - chuyển mã đọc được từ máy đọc mã công nghiệp (Hikrobot ID3000...)
vào một ô nhập liệu trên trang web rồi nhấn Enter, kể cả khi trình duyệt
đang bị thu nhỏ hoặc bạn đang làm việc ở phần mềm khác.

Chạy:  python app.py
"""
from __future__ import annotations

import json
import os
import queue
import sys
import time
import tkinter as tk
from tkinter import messagebox, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import (DELIMITERS, BrowserWorker, ProcessOptions, Processor,  # noqa: E402
                  SerialReceiver, TcpClientReceiver, TcpServerReceiver,
                  UdpReceiver, WebOptions, list_serial_ports, local_ips)

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
DEFAULT_PROFILE = os.path.join(APP_DIR, "browser_profile")

MODES = {
    "tcp_server": "TCP Server trên PC  (thiết bị đặt: TCP Client)",
    "tcp_client": "TCP Client trên PC  (thiết bị đặt: TCP Server)",
    "udp": "UDP  (thiết bị đặt: UDP)",
    "serial": "Serial RS-232  (thiết bị đặt: Serial)",
}
PARITY = {"None": "N", "Even": "E", "Odd": "O", "Mark": "M", "Space": "S"}

DEFAULTS = {
    "mode": "tcp_server",
    "host": "0.0.0.0",
    "port": 9000,
    "device_ip": "192.168.1.10",
    "serial_port": "",
    "baudrate": 115200,
    "bytesize": 8,
    "parity": "None",
    "stopbits": "1",
    "delimiter": list(DELIMITERS)[0],
    "idle_ms": 150,
    "encoding": "utf-8",
    "start_text": "",
    "stop_text": "",
    "ignore_texts": "NoRead, heartbeat",
    "dedupe_seconds": 0.0,
    "url": "",
    "selector": "",
    "browser": "msedge",
    "use_profile": True,
    "clear_before": True,
    "press_enter": True,
    "delay_after_ms": 300,
    "autostart": False,
    "executable_path": "",  # tuỳ chọn, sửa trong config.json nếu cần
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.receiver = None
        self.browser: BrowserWorker | None = None
        self.processor: Processor | None = None
        self.count_ok = 0
        self.count_err = 0

        root.title("Scanner Bridge - Máy đọc mã → Ô nhập web")
        root.geometry("820x720")
        root.minsize(700, 600)
        self.v = {}
        self._build()
        self._on_mode_change()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.after(100, self._poll_events)
        if self.cfg.get("autostart"):
            root.after(500, self.start)

    # ------------------------------------------------------------------ UI
    def _var(self, key, kind=tk.StringVar):
        val = self.cfg.get(key, DEFAULTS.get(key))
        var = kind(value=val)
        self.v[key] = var
        return var

    def _build(self):
        pad = dict(padx=6, pady=3)
        main = ttk.Frame(self.root, padding=8)
        main.pack(fill="both", expand=True)

        # --- Kết nối thiết bị
        conn = ttk.LabelFrame(main, text="1. Kết nối máy đọc mã", padding=6)
        conn.pack(fill="x")
        ttk.Label(conn, text="Kiểu kết nối:").grid(row=0, column=0, sticky="w", **pad)
        self.mode_cb = ttk.Combobox(conn, state="readonly", width=48, values=list(MODES.values()))
        self.mode_cb.set(MODES.get(self.cfg["mode"], MODES["tcp_server"]))
        self.mode_cb.grid(row=0, column=1, columnspan=4, sticky="w", **pad)
        self.mode_cb.bind("<<ComboboxSelected>>", lambda e: self._on_mode_change())

        # mạng
        self.net = ttk.Frame(conn)
        self.net.grid(row=1, column=0, columnspan=6, sticky="w")
        self.lbl_host = ttk.Label(self.net, text="IP lắng nghe:")
        self.lbl_host.grid(row=0, column=0, sticky="w", **pad)
        self.ent_host = ttk.Entry(self.net, width=18, textvariable=self._var("host"))
        self.ent_host.grid(row=0, column=1, **pad)
        self._var("device_ip")
        ttk.Label(self.net, text="Cổng:").grid(row=0, column=2, sticky="w", **pad)
        ttk.Entry(self.net, width=8, textvariable=self._var("port", tk.IntVar)).grid(row=0, column=3, **pad)
        self.lbl_ips = ttk.Label(self.net, foreground="#555",
                                 text="IP của PC này: " + (", ".join(local_ips()) or "?"))
        self.lbl_ips.grid(row=1, column=0, columnspan=6, sticky="w", **pad)

        # serial
        self.ser = ttk.Frame(conn)
        self.ser.grid(row=2, column=0, columnspan=6, sticky="w")
        ttk.Label(self.ser, text="Cổng COM:").grid(row=0, column=0, sticky="w", **pad)
        self.port_cb = ttk.Combobox(self.ser, width=12, textvariable=self._var("serial_port"))
        self.port_cb.grid(row=0, column=1, **pad)
        ttk.Button(self.ser, text="Làm mới", command=self._refresh_ports).grid(row=0, column=2, **pad)
        ttk.Label(self.ser, text="Baudrate:").grid(row=0, column=3, sticky="w", **pad)
        ttk.Combobox(self.ser, width=8, textvariable=self._var("baudrate", tk.IntVar),
                     values=[9600, 19200, 38400, 57600, 115200]).grid(row=0, column=4, **pad)
        ttk.Label(self.ser, text="Data bits:").grid(row=1, column=0, sticky="w", **pad)
        ttk.Combobox(self.ser, width=5, state="readonly", textvariable=self._var("bytesize", tk.IntVar),
                     values=[7, 8]).grid(row=1, column=1, sticky="w", **pad)
        ttk.Label(self.ser, text="Parity:").grid(row=1, column=2, sticky="e", **pad)
        ttk.Combobox(self.ser, width=7, state="readonly", textvariable=self._var("parity"),
                     values=list(PARITY)).grid(row=1, column=3, sticky="w", **pad)
        ttk.Label(self.ser, text="Stop bits:").grid(row=1, column=4, sticky="e", **pad)
        ttk.Combobox(self.ser, width=5, state="readonly", textvariable=self._var("stopbits"),
                     values=["1", "1.5", "2"]).grid(row=1, column=5, sticky="w", **pad)
        self._refresh_ports()

        # khung dữ liệu
        fr = ttk.Frame(conn)
        fr.grid(row=3, column=0, columnspan=6, sticky="w")
        ttk.Label(fr, text="Kết thúc mã:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Combobox(fr, width=34, state="readonly", textvariable=self._var("delimiter"),
                     values=list(DELIMITERS)).grid(row=0, column=1, **pad)
        ttk.Label(fr, text="Nghỉ (ms):").grid(row=0, column=2, **pad)
        ttk.Entry(fr, width=6, textvariable=self._var("idle_ms", tk.IntVar)).grid(row=0, column=3, **pad)
        ttk.Label(fr, text="Mã hoá:").grid(row=0, column=4, **pad)
        ttk.Combobox(fr, width=9, textvariable=self._var("encoding"),
                     values=["utf-8", "gbk", "latin-1", "ascii"]).grid(row=0, column=5, **pad)

        # --- Xử lý dữ liệu
        proc = ttk.LabelFrame(main, text="2. Xử lý dữ liệu", padding=6)
        proc.pack(fill="x", pady=(8, 0))
        ttk.Label(proc, text="Bỏ tiền tố:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(proc, width=12, textvariable=self._var("start_text")).grid(row=0, column=1, **pad)
        ttk.Label(proc, text="Bỏ hậu tố:").grid(row=0, column=2, sticky="w", **pad)
        ttk.Entry(proc, width=12, textvariable=self._var("stop_text")).grid(row=0, column=3, **pad)
        ttk.Label(proc, text="Bỏ qua mã trùng trong (giây, 0 = tắt):").grid(row=0, column=4, sticky="w", **pad)
        ttk.Entry(proc, width=6, textvariable=self._var("dedupe_seconds", tk.DoubleVar)).grid(row=0, column=5, **pad)
        ttk.Label(proc, text="Bỏ qua các chuỗi (cách nhau dấu phẩy):").grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        ttk.Entry(proc, width=40, textvariable=self._var("ignore_texts")).grid(row=1, column=2, columnspan=4, sticky="w", **pad)

        # --- Web
        web = ttk.LabelFrame(main, text="3. Trang web và ô nhập liệu", padding=6)
        web.pack(fill="x", pady=(8, 0))
        web.columnconfigure(1, weight=1)
        ttk.Label(web, text="Link web:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(web, textvariable=self._var("url")).grid(row=0, column=1, columnspan=3, sticky="we", **pad)
        ttk.Button(web, text="Mở trình duyệt", command=self.open_browser).grid(row=0, column=4, **pad)
        ttk.Label(web, text="Ô nhập (CSS):").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(web, textvariable=self._var("selector")).grid(row=1, column=1, columnspan=3, sticky="we", **pad)
        ttk.Button(web, text="Chọn ô trên trang", command=self.pick).grid(row=1, column=4, **pad)
        opt = ttk.Frame(web)
        opt.grid(row=2, column=0, columnspan=5, sticky="w")
        ttk.Label(opt, text="Trình duyệt:").pack(side="left", padx=6)
        ttk.Combobox(opt, width=9, state="readonly", textvariable=self._var("browser"),
                     values=["msedge", "chrome", "chromium"]).pack(side="left")
        ttk.Checkbutton(opt, text="Giữ đăng nhập", variable=self._var("use_profile", tk.BooleanVar)).pack(side="left", padx=6)
        ttk.Checkbutton(opt, text="Xoá ô trước khi nhập", variable=self._var("clear_before", tk.BooleanVar)).pack(side="left", padx=6)
        ttk.Checkbutton(opt, text="Nhấn Enter", variable=self._var("press_enter", tk.BooleanVar)).pack(side="left", padx=6)
        ttk.Label(opt, text="Chờ sau Enter (ms):").pack(side="left", padx=(6, 2))
        ttk.Entry(opt, width=6, textvariable=self._var("delay_after_ms", tk.IntVar)).pack(side="left")
        test = ttk.Frame(web)
        test.grid(row=3, column=0, columnspan=5, sticky="w")
        ttk.Label(test, text="Gửi thử:").pack(side="left", padx=6)
        self.test_text = tk.StringVar(value="TEST123")
        ttk.Entry(test, width=24, textvariable=self.test_text).pack(side="left")
        ttk.Button(test, text="Gửi vào ô", command=self.send_test).pack(side="left", padx=6)

        # --- Điều khiển
        ctl = ttk.Frame(main)
        ctl.pack(fill="x", pady=8)
        self.btn_start = ttk.Button(ctl, text="▶ Bắt đầu", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(ctl, text="■ Dừng", command=self.stop, state="disabled")
        self.btn_stop.pack(side="left", padx=6)
        ttk.Button(ctl, text="Lưu cài đặt", command=self.save_config).pack(side="left", padx=6)
        ttk.Checkbutton(ctl, text="Tự chạy khi mở app", variable=self._var("autostart", tk.BooleanVar)).pack(side="left", padx=6)
        self.lbl_count = ttk.Label(ctl, text="Đã nhập: 0   Lỗi: 0")
        self.lbl_count.pack(side="right")

        self.status = tk.StringVar(value="Sẵn sàng")
        ttk.Label(main, textvariable=self.status, foreground="#0a58ca").pack(fill="x")

        # --- Log
        logf = ttk.LabelFrame(main, text="Nhật ký", padding=4)
        logf.pack(fill="both", expand=True, pady=(4, 0))
        self.log_box = tk.Text(logf, height=10, wrap="word", state="disabled")
        sb = ttk.Scrollbar(logf, command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=sb.set)
        self.log_box.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.log_box.tag_configure("ok", foreground="#15803d")
        self.log_box.tag_configure("err", foreground="#b91c1c")

    def _mode_key(self):
        label = self.mode_cb.get()
        return next(k for k, v in MODES.items() if v == label)

    def _on_mode_change(self):
        m = self._mode_key()
        if m == "serial":
            self.net.grid_remove()
            self.ser.grid()
        else:
            self.ser.grid_remove()
            self.net.grid()
            if m == "tcp_client":
                self.lbl_host.configure(text="IP thiết bị:")
                self.ent_host.configure(textvariable=self.v["device_ip"])
            else:
                self.lbl_host.configure(text="IP lắng nghe:")
                self.ent_host.configure(textvariable=self.v["host"])

    def _refresh_ports(self):
        ports = list_serial_ports()
        self.port_cb.configure(values=ports)
        if ports and not self.v["serial_port"].get():
            self.v["serial_port"].set(ports[0])

    # ------------------------------------------------------------ config
    def collect(self) -> dict:
        cfg = dict(self.cfg)
        for k, var in self.v.items():
            try:
                cfg[k] = var.get()
            except tk.TclError:
                cfg[k] = DEFAULTS.get(k)
        cfg["mode"] = self._mode_key()
        return cfg

    def save_config(self, quiet=False):
        self.cfg = self.collect()
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            if not quiet:
                self.log(f"Đã lưu cài đặt vào {CONFIG_PATH}")
        except OSError as e:
            self.log(f"Không lưu được cài đặt: {e}", "err")
        self._apply_runtime()

    def _web_options(self, cfg) -> WebOptions:
        return WebOptions(url=cfg["url"].strip(), selector=cfg["selector"].strip(),
                          browser=cfg["browser"],
                          profile_dir=DEFAULT_PROFILE if cfg["use_profile"] else "",
                          clear_before=cfg["clear_before"], press_enter=cfg["press_enter"],
                          delay_after_ms=int(cfg["delay_after_ms"]),
                          executable_path=cfg.get("executable_path", ""))

    def _proc_options(self, cfg) -> ProcessOptions:
        return ProcessOptions(encoding=cfg["encoding"] or "utf-8", start_text=cfg["start_text"],
                              stop_text=cfg["stop_text"],
                              ignore_texts=[t for t in cfg["ignore_texts"].split(",") if t.strip()],
                              dedupe_seconds=float(cfg["dedupe_seconds"] or 0))

    def _apply_runtime(self):
        """Cập nhật selector/tuỳ chọn cho luồng đang chạy mà không cần khởi động lại."""
        if self.browser:
            new = self._web_options(self.cfg)
            old = self.browser.opts
            if (new.browser, new.profile_dir, new.executable_path) == \
                    (old.browser, old.profile_dir, old.executable_path):
                self.browser.opts = new
        if self.processor:
            self.processor.opts = self._proc_options(self.cfg)

    # ------------------------------------------------------------ browser
    def _ensure_browser(self):
        self.cfg = self.collect()
        opts = self._web_options(self.cfg)
        if self.browser and self.browser.is_alive():
            old = self.browser.opts
            if (opts.browser, opts.profile_dir, opts.executable_path) != \
                    (old.browser, old.profile_dir, old.executable_path):
                self.browser.shutdown()
                self.browser.join(timeout=5)
                self.browser = None
            else:
                self.browser.opts = opts
                return self.browser
        self.browser = BrowserWorker(
            opts,
            on_status=lambda s: self.events.put(("status", s)),
            on_picked=lambda s: self.events.put(("picked", s)),
            on_result=lambda t, ok, m: self.events.put(("result", t, ok, m)),
        )
        self.browser.start()
        return self.browser

    def open_browser(self):
        if not self.v["url"].get().strip():
            messagebox.showwarning("Thiếu link", "Hãy nhập link trang web trước.")
            return
        self._ensure_browser().open()

    def pick(self):
        if not self.v["url"].get().strip():
            messagebox.showwarning("Thiếu link", "Hãy nhập link trang web trước.")
            return
        self._ensure_browser().pick()
        self.set_status("Chuyển sang trình duyệt và bấm vào ô nhập liệu cần điền (Esc để huỷ)")

    def send_test(self):
        self._ensure_browser().inject(self.test_text.get())

    # ------------------------------------------------------------ run
    def start(self):
        self.cfg = self.collect()
        c = self.cfg
        if not c["url"].strip() or not c["selector"].strip():
            messagebox.showwarning("Thiếu cấu hình", "Hãy nhập link web và chọn ô nhập liệu trước.")
            return
        self.save_config(quiet=True)
        self.processor = Processor(self._proc_options(c))
        self._ensure_browser().open()

        common = dict(on_data=lambda b, src: self.events.put(("data", b, src)),
                      on_status=lambda s: self.events.put(("status", s)),
                      delimiter=DELIMITERS.get(c["delimiter"], b"\n"),
                      idle_timeout=max(int(c["idle_ms"]), 20) / 1000)
        try:
            m = c["mode"]
            if m == "tcp_server":
                self.receiver = TcpServerReceiver(c["host"], int(c["port"]), **common)
            elif m == "tcp_client":
                self.receiver = TcpClientReceiver(c["device_ip"], int(c["port"]), **common)
            elif m == "udp":
                self.receiver = UdpReceiver(c["host"], int(c["port"]), **common)
            else:
                if not c["serial_port"]:
                    messagebox.showwarning("Thiếu cổng COM", "Hãy chọn cổng COM.")
                    return
                self.receiver = SerialReceiver(c["serial_port"], int(c["baudrate"]), int(c["bytesize"]),
                                               PARITY[c["parity"]], float(c["stopbits"]), **common)
        except (ValueError, KeyError) as e:
            messagebox.showerror("Cấu hình sai", str(e))
            return
        self.receiver.start()
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.log("Bắt đầu nhận dữ liệu")

    def stop(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
        self.btn_start.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.log("Đã dừng nhận dữ liệu")

    # ------------------------------------------------------------ events
    def _poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "status":
                    self.set_status(ev[1])
                    self.log(ev[1])
                elif kind == "data":
                    raw, src = ev[1], ev[2]
                    text = self.processor.process(raw) if self.processor else None
                    if text is None:
                        self.log(f"[{src}] bỏ qua: {raw!r}")
                    else:
                        self.log(f"[{src}] nhận: {text}")
                        self._ensure_browser().inject(text)
                elif kind == "picked":
                    sel = ev[1]
                    if sel:
                        self.v["selector"].set(sel)
                        self.save_config(quiet=True)
                        self.set_status(f"Đã chọn ô: {sel}")
                        self.log(f"Đã chọn ô nhập liệu: {sel}", "ok")
                    else:
                        self.set_status("Đã huỷ chọn ô")
                elif kind == "result":
                    _, text, ok, info = ev
                    if ok:
                        self.count_ok += 1
                        self.log(f"✔ Đã nhập: {text}" + ("  (dùng JS)" if info == "js" else ""), "ok")
                    else:
                        self.count_err += 1
                        self.log(f"✘ Không nhập được '{text}': {info}", "err")
                    self.lbl_count.configure(text=f"Đã nhập: {self.count_ok}   Lỗi: {self.count_err}")
        except queue.Empty:
            pass
        self.root.after(50, self._poll_events)

    def set_status(self, s):
        self.status.set(s)

    def log(self, msg, tag=None):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", time.strftime("%H:%M:%S ") + msg + "\n", tag)
        lines = int(self.log_box.index("end-1c").split(".")[0])
        if lines > 2000:
            self.log_box.delete("1.0", f"{lines - 2000}.0")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _on_close(self):
        self.save_config(quiet=True)
        self.stop()
        if self.browser:
            self.browser.shutdown()
            self.browser.join(timeout=5)
        self.root.destroy()


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista" if sys.platform == "win32" else "clam")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
