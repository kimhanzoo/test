"""
Scanner Bridge - đưa mã đọc được từ máy đọc mã công nghiệp (Hikrobot ID3000...)
vào một ô nhập liệu trên trang web hiển thị ngay trong app, rồi nhấn Enter.
Vẫn hoạt động khi app bị thu nhỏ hoặc bạn đang làm việc ở phần mềm khác.

Chạy:  python app.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import deque
from html import escape

# Giữ trang web chạy bình thường khi cửa sổ bị thu nhỏ / che khuất.
# Phải đặt trước khi tạo QApplication.
_FLAGS = ("--disable-background-timer-throttling --disable-renderer-backgrounding "
          "--disable-backgrounding-occluded-windows")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " " + _FLAGS).strip()

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal  # noqa: E402
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import (QColor, QFont, QIcon, QKeyEvent, QPainter,  # noqa: E402
                           QPen, QPixmap)
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile,  # noqa: E402
                                     QWebEngineScript)
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,  # noqa: E402
                               QDoubleSpinBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSpinBox, QSplitter,
                               QToolButton, QVBoxLayout,
                               QWidget)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import (DELIMITERS, FILL_JS, JS_ENTER, PICKER_CANCEL_JS,  # noqa: E402
                  PICKER_JS, ProcessOptions, Processor, SerialReceiver,
                  TcpClientReceiver, TcpServerReceiver, UdpReceiver,
                  list_serial_ports, local_ips)

APP_NAME = "Scanner Bridge"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
WEB_DATA_DIR = os.path.join(APP_DIR, "web_data")

MODES = [
    ("tcp_server", "TCP Server trên PC", "Thiết bị bật: TCP Client Protocol"),
    ("tcp_client", "TCP Client trên PC", "Thiết bị bật: TCP Server Protocol"),
    ("udp", "UDP", "Thiết bị bật: UDP Protocol"),
    ("serial", "Cổng COM RS-232", "Thiết bị bật: Serial Protocol"),
]
ENTER_MODES = [
    ("native", "Phím Enter thật (khuyên dùng)"),
    ("js", "Enter bằng JavaScript"),
    ("none", "Không nhấn Enter"),
]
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
    "clear_before": True,
    "enter_mode": "native",
    "delay_after_ms": 300,
    "autostart": False,
    "show_advanced": False,
}

# ---------------------------------------------------------------- giao diện
C = {
    "bg": "#eef2f7", "card": "#ffffff", "border": "#dfe5ee", "text": "#0f172a",
    "muted": "#64748b", "primary": "#2563eb", "primary_h": "#1d4ed8",
    "ok": "#16a34a", "ok_h": "#15803d", "err": "#dc2626", "err_h": "#b91c1c",
    "warn": "#d97706", "header": "#0f172a",
}

QSS = f"""
* {{ font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial; font-size: 10pt; color: {C['text']}; }}
QMainWindow, #Central {{ background: {C['bg']}; }}
#Header {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0f172a, stop:1 #1e3a8a); }}
#Header QLabel {{ color: #e2e8f0; }}
#AppTitle {{ font-size: 14pt; font-weight: 700; color: #ffffff; }}
#AppSub {{ color: #94a3b8; font-size: 9pt; }}
#Chip {{ background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.14);
         border-radius: 13px; padding: 4px 12px; color: #e2e8f0; }}
#Card {{ background: {C['card']}; border: 1px solid {C['border']}; border-radius: 12px; }}
#StepNum {{ background: {C['primary']}; color: white; border-radius: 12px; font-weight: 700;
            min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px; qproperty-alignment: AlignCenter; }}
#StepTitle {{ font-size: 11pt; font-weight: 700; }}
#Hint {{ color: {C['muted']}; font-size: 9pt; }}
#HintBox {{ background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px; padding: 8px; color: #1e3a8a; font-size: 9pt; }}
#FieldLabel {{ color: {C['muted']}; font-size: 9pt; font-weight: 600; }}
#SelectorBox {{ background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; padding: 7px 9px;
               font-family: Consolas, "Cascadia Mono", monospace; font-size: 9pt; color: #334155; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: #ffffff; border: 1px solid #cbd5e1; border-radius: 7px;
    padding: 5px 8px; min-height: 20px; selection-background-color: {C['primary']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {C['primary']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0; border: none; }}
QComboBox QAbstractItemView {{ background: white; border: 1px solid {C['border']}; selection-background-color: #dbeafe;
    selection-color: {C['text']}; outline: 0; padding: 4px; }}
QPushButton {{ background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 6px 14px; font-weight: 600; }}
QPushButton:hover {{ background: #f1f5f9; border-color: #94a3b8; }}
QPushButton:pressed {{ background: #e2e8f0; }}
QPushButton:disabled {{ color: #94a3b8; background: #f8fafc; }}
QPushButton#Primary {{ background: {C['primary']}; color: white; border: none; }}
QPushButton#Primary:hover {{ background: {C['primary_h']}; }}
QPushButton#Start {{ background: {C['ok']}; color: white; border: none; font-size: 11pt; padding: 9px 22px; border-radius: 10px; }}
QPushButton#Start:hover {{ background: {C['ok_h']}; }}
QPushButton#Stop {{ background: {C['err']}; color: white; border: none; font-size: 11pt; padding: 9px 22px; border-radius: 10px; }}
QPushButton#Stop:hover {{ background: {C['err_h']}; }}
QToolButton#Nav {{ background: transparent; border: none; border-radius: 6px; padding: 5px; font-size: 12pt; color: #334155; }}
QToolButton#Nav:hover {{ background: #e2e8f0; }}
QToolButton#Fold {{ background: transparent; border: none; color: {C['primary']}; font-weight: 600; padding: 2px 0; }}
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #94a3b8; background: white; }}
QCheckBox::indicator:checked {{ background: {C['primary']}; border-color: {C['primary']};
    image: url(__CHECK__); }}
#BrowserBar {{ background: #ffffff; border-bottom: 1px solid {C['border']}; }}
#UrlEdit {{ border-radius: 16px; padding: 5px 14px; background: #f1f5f9; border: 1px solid transparent; }}
#UrlEdit:focus {{ background: white; border: 1px solid {C['primary']}; }}
#LogView {{ background: #0b1220; color: #cbd5e1; border: none; border-radius: 0 0 12px 12px;
            font-family: Consolas, "Cascadia Mono", monospace; font-size: 9pt; padding: 6px; }}
#LogHead {{ background: #111a2e; border-radius: 12px 12px 0 0; }}
#LogHead QLabel {{ color: #e2e8f0; font-weight: 700; }}
#LogHead QPushButton {{ background: transparent; color: #94a3b8; border: 1px solid #334155; padding: 2px 10px; font-weight: 500; }}
#LogHead QPushButton:hover {{ color: white; border-color: #64748b; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #cbd5e1; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QSplitter::handle {{ background: transparent; }}
"""


def make_icon() -> QIcon:
    """Icon dạng mã QR nhỏ, vẽ bằng code để không cần file ảnh."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(C["primary"]))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, 64, 64, 14, 14)
    p.setBrush(QColor("white"))
    for x, y in [(10, 10), (38, 10), (10, 38)]:
        p.drawRect(x, y, 16, 16)
        p.setBrush(QColor(C["primary"]))
        p.drawRect(x + 4, y + 4, 8, 8)
        p.setBrush(QColor("white"))
    for x, y in [(40, 40), (48, 48), (40, 50), (50, 38)]:
        p.drawRect(x, y, 6, 6)
    p.end()
    return QIcon(pm)


def check_png() -> str:
    """Vẽ dấu tích cho checkbox ra file PNG (stylesheet của Qt cần đường dẫn file)."""
    path = os.path.join(WEB_DATA_DIR, "check.png")
    if not os.path.exists(path):
        os.makedirs(WEB_DATA_DIR, exist_ok=True)
        pm = QPixmap(32, 32)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor("white"), 4.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(7, 16.5), QPointF(13.5, 23), QPointF(25, 9)])
        p.end()
        pm.save(path)
    return path.replace("\\", "/")


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


# ---------------------------------------------------------------- widgets
class Card(QFrame):
    def __init__(self, num: str, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(10)
        head = QHBoxLayout()
        n = QLabel(num)
        n.setObjectName("StepNum")
        t = QLabel(title)
        t.setObjectName("StepTitle")
        head.addWidget(n)
        head.addWidget(t, 1)
        lay.addLayout(head)
        self.body = lay


def field(label: str, w: QWidget) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(3)
    lb = QLabel(label)
    lb.setObjectName("FieldLabel")
    lay.addWidget(lb)
    lay.addWidget(w)
    return box


class Foldable(QWidget):
    """Khối có thể thu gọn / mở rộng."""

    toggled = Signal(bool)

    def __init__(self, title: str, open_: bool = False):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.btn = QToolButton()
        self.btn.setObjectName("Fold")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.title = title
        self.btn.clicked.connect(lambda: self.set_open(not self.content.isVisible()))
        self.content = QWidget()
        self.inner = QVBoxLayout(self.content)
        self.inner.setContentsMargins(0, 0, 0, 0)
        self.inner.setSpacing(8)
        lay.addWidget(self.btn, 0, Qt.AlignLeft)
        lay.addWidget(self.content)
        self.set_open(open_)

    def set_open(self, v: bool):
        self.content.setVisible(v)
        self.btn.setText(("▾  " if v else "▸  ") + self.title)
        self.toggled.emit(v)


class Bus(QObject):
    """Chuyển sự kiện từ các luồng nhận dữ liệu sang luồng giao diện."""
    status = Signal(str)
    data = Signal(bytes, str)
    conn = Signal(bool, str)


class BridgePage(QWebEnginePage):
    """Link mở tab mới (target=_blank) sẽ mở ngay trong khung web của app."""

    def createWindow(self, _type):
        return self


# ---------------------------------------------------------------- cửa sổ chính
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.bus = Bus()
        self.bus.status.connect(self.on_status)
        self.bus.data.connect(self.on_data)
        self.bus.conn.connect(self.on_conn)
        self.receiver = None
        self.processor: Processor | None = None
        self.peers: set[str] = set()
        self.queue: deque[str] = deque()
        self.busy = False
        self.n_ok = self.n_err = 0
        self.save_timer = QTimer(self, singleShot=True, interval=600, timeout=self.save_config)
        self.pick_timer = QTimer(self, interval=300, timeout=self._poll_pick)

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_icon())
        self.resize(1360, 860)
        self._build()
        self._load_values()
        self._wire_autosave()
        self._update_mode()
        self._refresh_state()

        if self.cfg["url"]:
            self.view.load(QUrl.fromUserInput(self.cfg["url"]))
        else:
            self.view.setHtml(self._welcome_html())
        if self.cfg.get("autostart"):
            QTimer.singleShot(1500, self.start)

    # ============================================================ build UI
    def _build(self):
        central = QWidget()
        central.setObjectName("Central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(10)
        split.addWidget(self._build_sidebar())
        split.addWidget(self._build_right())
        split.setStretchFactor(1, 1)
        split.setSizes([380, 980])
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(12, 12, 12, 12)
        wl.addWidget(split)
        root.addWidget(wrap, 1)

    def _build_header(self):
        h = QFrame()
        h.setObjectName("Header")
        h.setFixedHeight(68)
        lay = QHBoxLayout(h)
        lay.setContentsMargins(18, 8, 18, 8)
        lay.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(make_icon().pixmap(36, 36))
        lay.addWidget(ic)
        tbox = QVBoxLayout()
        tbox.setSpacing(0)
        t = QLabel(APP_NAME)
        t.setObjectName("AppTitle")
        s = QLabel("Máy đọc mã  →  ô nhập liệu trên web")
        s.setObjectName("AppSub")
        tbox.addWidget(t)
        tbox.addWidget(s)
        lay.addLayout(tbox)
        lay.addStretch(1)
        self.chip_run = QLabel()
        self.chip_dev = QLabel()
        self.chip_cnt = QLabel()
        for c in (self.chip_run, self.chip_dev, self.chip_cnt):
            c.setObjectName("Chip")
            c.setTextFormat(Qt.RichText)
            lay.addWidget(c)
        lay.addSpacing(8)
        self.btn_run = QPushButton("▶  Bắt đầu")
        self.btn_run.setObjectName("Start")
        self.btn_run.setCursor(Qt.PointingHandCursor)
        self.btn_run.clicked.connect(self.toggle_run)
        lay.addWidget(self.btn_run)
        return h

    def _build_sidebar(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(340)
        scroll.setMaximumWidth(520)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side = QWidget()
        side.setObjectName("Side")
        side.setStyleSheet("#Side { background: transparent; }")
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(12)

        # ---- Bước 1: kết nối
        c1 = Card("1", "Kết nối máy đọc mã")
        self.cb_mode = QComboBox()
        for key, name, _ in MODES:
            self.cb_mode.addItem(name, key)
        c1.body.addWidget(field("Kiểu kết nối", self.cb_mode))

        # mạng
        net = self.net_box = QWidget()
        g = QGridLayout(net)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        self.cb_host = QComboBox()
        self.cb_host.setEditable(True)
        self.ed_devip = QLineEdit()
        self.ed_devip.setPlaceholderText("VD: 169.254.44.54")
        self.host_field = field("IP lắng nghe trên PC", self.cb_host)
        self.devip_field = field("IP của máy đọc mã", self.ed_devip)
        self.sp_port = QSpinBox()
        self.sp_port.setRange(1, 65535)
        g.addWidget(self.host_field, 0, 0)
        g.addWidget(self.devip_field, 0, 0)
        g.addWidget(field("Cổng", self.sp_port), 0, 1)
        g.setColumnStretch(0, 3)
        g.setColumnStretch(1, 1)
        c1.body.addWidget(net)
        # serial
        ser = self.ser_box = QWidget()
        sg = QGridLayout(ser)
        sg.setContentsMargins(0, 0, 0, 0)
        sg.setHorizontalSpacing(10)
        sg.setVerticalSpacing(8)
        prow = QHBoxLayout()
        self.cb_com = QComboBox()
        self.cb_com.setEditable(True)
        btn_ref = QToolButton()
        btn_ref.setText("⟳")
        btn_ref.setObjectName("Nav")
        btn_ref.setToolTip("Quét lại cổng COM")
        btn_ref.clicked.connect(self._refresh_ports)
        prow.addWidget(self.cb_com, 1)
        prow.addWidget(btn_ref)
        pw = QWidget()
        pw.setLayout(prow)
        prow.setContentsMargins(0, 0, 0, 0)
        self.cb_baud = QComboBox()
        self.cb_baud.setEditable(True)
        self.cb_baud.addItems(["9600", "19200", "38400", "57600", "115200"])
        self.cb_bits = QComboBox()
        self.cb_bits.addItems(["8", "7"])
        self.cb_par = QComboBox()
        self.cb_par.addItems(list(PARITY))
        self.cb_stop = QComboBox()
        self.cb_stop.addItems(["1", "1.5", "2"])
        sg.addWidget(field("Cổng COM", pw), 0, 0)
        sg.addWidget(field("Baudrate", self.cb_baud), 0, 1)
        sg.addWidget(field("Data bits", self.cb_bits), 1, 0)
        sg.addWidget(field("Parity", self.cb_par), 1, 1)
        sg.addWidget(field("Stop bits", self.cb_stop), 2, 0)
        c1.body.addWidget(ser)

        self.hint = QLabel()
        self.hint.setObjectName("HintBox")
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.RichText)
        self.hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c1.body.addWidget(self.hint)

        adv = Foldable("Tuỳ chọn khung dữ liệu")
        self.cb_delim = QComboBox()
        self.cb_delim.addItems(list(DELIMITERS))
        self.sp_idle = QSpinBox()
        self.sp_idle.setRange(20, 5000)
        self.sp_idle.setSuffix(" ms")
        self.cb_enc = QComboBox()
        self.cb_enc.setEditable(True)
        self.cb_enc.addItems(["utf-8", "gbk", "latin-1", "ascii"])
        adv.inner.addWidget(field("Kết thúc mỗi mã", self.cb_delim))
        row = QHBoxLayout()
        row.addWidget(field("Thời gian nghỉ", self.sp_idle))
        row.addWidget(field("Mã hoá ký tự", self.cb_enc))
        adv.inner.addLayout(row)
        c1.body.addWidget(adv)
        lay.addWidget(c1)

        # ---- Bước 2: ô nhập liệu
        c2 = Card("2", "Chọn ô nhập liệu trên web")
        tip = QLabel("Mở trang web ở khung bên phải (đăng nhập nếu cần), rồi bấm nút dưới đây "
                     "và bấm vào ô cần điền mã.")
        tip.setObjectName("Hint")
        tip.setWordWrap(True)
        c2.body.addWidget(tip)
        self.btn_pick = QPushButton("🎯  Chọn ô trên trang")
        self.btn_pick.setObjectName("Primary")
        self.btn_pick.setCursor(Qt.PointingHandCursor)
        self.btn_pick.clicked.connect(self.toggle_pick)
        c2.body.addWidget(self.btn_pick)
        self.ed_sel = QLineEdit()
        self.ed_sel.setObjectName("SelectorBox")
        self.ed_sel.setPlaceholderText("Chưa chọn ô  (có thể tự nhập CSS selector)")
        c2.body.addWidget(field("Ô đã chọn", self.ed_sel))
        self.ed_home = QLineEdit()
        self.ed_home.setPlaceholderText("Trang mở khi khởi động app")
        hrow = QHBoxLayout()
        hrow.addWidget(self.ed_home, 1)
        b_cur = QPushButton("Dùng trang hiện tại")
        b_cur.clicked.connect(lambda: self.ed_home.setText(self.view.url().toString()))
        hrow.addWidget(b_cur)
        hw = QWidget()
        hw.setLayout(hrow)
        hrow.setContentsMargins(0, 0, 0, 0)
        c2.body.addWidget(field("Trang nhập liệu", hw))

        self.cb_enter = QComboBox()
        for k, name in ENTER_MODES:
            self.cb_enter.addItem(name, k)
        self.chk_clear = QCheckBox("Xoá nội dung cũ trước khi nhập")
        self.sp_delay = QSpinBox()
        self.sp_delay.setRange(0, 10000)
        self.sp_delay.setSuffix(" ms")
        er = QHBoxLayout()
        er.addWidget(field("Sau khi nhập", self.cb_enter), 3)
        er.addWidget(field("Chờ giữa 2 mã", self.sp_delay), 2)
        c2.body.addLayout(er)
        c2.body.addWidget(self.chk_clear)

        trow = QHBoxLayout()
        self.ed_test = QLineEdit("TEST123")
        b_test = QPushButton("Gửi thử")
        b_test.clicked.connect(lambda: self.enqueue(self.ed_test.text(), "thử"))
        trow.addWidget(self.ed_test, 1)
        trow.addWidget(b_test)
        tw = QWidget()
        tw.setLayout(trow)
        trow.setContentsMargins(0, 0, 0, 0)
        c2.body.addWidget(field("Kiểm tra", tw))
        lay.addWidget(c2)

        # ---- Bước 3: xử lý dữ liệu
        c3 = Card("3", "Xử lý dữ liệu")
        self.fold3 = Foldable("Hiện tuỳ chọn", open_=False)
        self.fold3.toggled.connect(
            lambda v: self.fold3.btn.setText(("▾  Ẩn tuỳ chọn" if v else "▸  Hiện tuỳ chọn")))
        self.ed_pre = QLineEdit()
        self.ed_suf = QLineEdit()
        r = QHBoxLayout()
        r.addWidget(field("Bỏ tiền tố", self.ed_pre))
        r.addWidget(field("Bỏ hậu tố", self.ed_suf))
        self.fold3.inner.addLayout(r)
        self.ed_ign = QLineEdit()
        self.fold3.inner.addWidget(field("Bỏ qua các chuỗi (cách nhau dấu phẩy)", self.ed_ign))
        self.sp_dup = QDoubleSpinBox()
        self.sp_dup.setRange(0, 3600)
        self.sp_dup.setDecimals(1)
        self.sp_dup.setSuffix(" giây")
        self.fold3.inner.addWidget(field("Bỏ qua mã trùng trong (0 = tắt)", self.sp_dup))
        c3.body.addWidget(self.fold3)
        lay.addWidget(c3)

        self.chk_auto = QCheckBox("Tự bắt đầu khi mở app")
        lay.addWidget(self.chk_auto)
        note = QLabel("Cài đặt được lưu tự động.")
        note.setObjectName("Hint")
        lay.addWidget(note)
        lay.addStretch(1)
        scroll.setWidget(side)
        return scroll

    def _build_right(self):
        vsplit = QSplitter(Qt.Vertical)
        vsplit.setHandleWidth(10)

        # ---- trình duyệt
        bcard = QFrame()
        bcard.setObjectName("Card")
        bl = QVBoxLayout(bcard)
        bl.setContentsMargins(1, 1, 1, 1)
        bl.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("BrowserBar")
        bar.setStyleSheet("#BrowserBar { border-top-left-radius: 12px; border-top-right-radius: 12px; }")
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(8, 6, 8, 6)
        hl.setSpacing(4)

        os.makedirs(WEB_DATA_DIR, exist_ok=True)
        self.profile = QWebEngineProfile("ScannerBridge", self)
        self.profile.setPersistentStoragePath(WEB_DATA_DIR)
        self.profile.setCachePath(os.path.join(WEB_DATA_DIR, "cache"))
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
        self.view = QWebEngineView()
        self.page = BridgePage(self.profile, self.view)
        self.view.setPage(self.page)

        def nav(text, tip, fn):
            b = QToolButton()
            b.setObjectName("Nav")
            b.setText(text)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            hl.addWidget(b)
            return b

        nav("←", "Quay lại", self.view.back)
        nav("→", "Tiến tới", self.view.forward)
        nav("⟳", "Tải lại", self.view.reload)
        nav("⌂", "Về trang nhập liệu", self.go_home)
        self.ed_url = QLineEdit()
        self.ed_url.setObjectName("UrlEdit")
        self.ed_url.setPlaceholderText("Nhập link web rồi nhấn Enter")
        self.ed_url.returnPressed.connect(self.go_url)
        hl.addWidget(self.ed_url, 1)
        b_set = QPushButton("★ Đặt làm trang nhập liệu")
        b_set.setToolTip("Lưu link hiện tại để mở sẵn mỗi lần khởi động")
        b_set.clicked.connect(lambda: (self.ed_home.setText(self.view.url().toString()),
                                       self.log("Đã lưu trang nhập liệu: " + self.view.url().toString(), "ok")))
        hl.addWidget(b_set)
        bl.addWidget(bar)
        bl.addWidget(self.view, 1)
        self.view.urlChanged.connect(lambda u: self.ed_url.setText(u.toString()) if u.scheme() != "data" else None)
        self.view.loadFinished.connect(self._on_load_finished)
        vsplit.addWidget(bcard)

        # ---- nhật ký
        lcard = QFrame()
        lcard.setObjectName("Card")
        ll = QVBoxLayout(lcard)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        head = QFrame()
        head.setObjectName("LogHead")
        hh = QHBoxLayout(head)
        hh.setContentsMargins(12, 6, 8, 6)
        hh.addWidget(QLabel("Nhật ký"))
        hh.addStretch(1)
        b_clear = QPushButton("Xoá")
        b_clear.clicked.connect(lambda: self.logview.clear())
        hh.addWidget(b_clear)
        ll.addWidget(head)
        self.logview = QPlainTextEdit()
        self.logview.setObjectName("LogView")
        self.logview.setReadOnly(True)
        self.logview.setMaximumBlockCount(3000)
        ll.addWidget(self.logview, 1)
        vsplit.addWidget(lcard)
        vsplit.setStretchFactor(0, 1)
        vsplit.setSizes([620, 190])
        return vsplit

    # ============================================================ config
    def _load_values(self):
        c = self.cfg
        self.cb_mode.setCurrentIndex(max(0, self.cb_mode.findData(c["mode"])))
        self.cb_host.addItem("0.0.0.0")
        self.cb_host.addItems(local_ips())
        self.cb_host.setCurrentText(c["host"])
        self.ed_devip.setText(c["device_ip"])
        self.sp_port.setValue(int(c["port"]))
        self._refresh_ports()
        if c["serial_port"]:
            self.cb_com.setCurrentText(c["serial_port"])
        self.cb_baud.setCurrentText(str(c["baudrate"]))
        self.cb_bits.setCurrentText(str(c["bytesize"]))
        self.cb_par.setCurrentText(c["parity"])
        self.cb_stop.setCurrentText(str(c["stopbits"]))
        self.cb_delim.setCurrentText(c["delimiter"])
        self.sp_idle.setValue(int(c["idle_ms"]))
        self.cb_enc.setCurrentText(c["encoding"])
        self.ed_sel.setText(c["selector"])
        self.ed_home.setText(c["url"])
        self.cb_enter.setCurrentIndex(max(0, self.cb_enter.findData(c["enter_mode"])))
        self.chk_clear.setChecked(bool(c["clear_before"]))
        self.sp_delay.setValue(int(c["delay_after_ms"]))
        self.ed_pre.setText(c["start_text"])
        self.ed_suf.setText(c["stop_text"])
        self.ed_ign.setText(c["ignore_texts"])
        self.sp_dup.setValue(float(c["dedupe_seconds"]))
        self.chk_auto.setChecked(bool(c["autostart"]))

    def collect(self) -> dict:
        c = dict(self.cfg)
        c.update(
            mode=self.cb_mode.currentData(), host=self.cb_host.currentText().strip() or "0.0.0.0",
            device_ip=self.ed_devip.text().strip(), port=self.sp_port.value(),
            serial_port=self.cb_com.currentText().strip(),
            baudrate=int(self.cb_baud.currentText() or 115200),
            bytesize=int(self.cb_bits.currentText()), parity=self.cb_par.currentText(),
            stopbits=self.cb_stop.currentText(), delimiter=self.cb_delim.currentText(),
            idle_ms=self.sp_idle.value(), encoding=self.cb_enc.currentText().strip() or "utf-8",
            selector=self.ed_sel.text().strip(), url=self.ed_home.text().strip(),
            enter_mode=self.cb_enter.currentData(), clear_before=self.chk_clear.isChecked(),
            delay_after_ms=self.sp_delay.value(), start_text=self.ed_pre.text(),
            stop_text=self.ed_suf.text(), ignore_texts=self.ed_ign.text(),
            dedupe_seconds=self.sp_dup.value(), autostart=self.chk_auto.isChecked(),
        )
        return c

    def _wire_autosave(self):
        for w in self.findChildren(QLineEdit):
            if w not in (self.ed_url, self.ed_test):
                w.textChanged.connect(self._changed)
        for w in self.findChildren(QComboBox):
            w.currentTextChanged.connect(self._changed)
        for w in self.findChildren(QSpinBox) + self.findChildren(QDoubleSpinBox):
            w.valueChanged.connect(self._changed)
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._changed)
        self.cb_mode.currentIndexChanged.connect(self._update_mode)
        self.cb_host.currentTextChanged.connect(self._update_mode)
        self.sp_port.valueChanged.connect(self._update_mode)
        self.ed_devip.textChanged.connect(self._update_mode)

    def _changed(self, *_):
        self.cfg = self.collect()
        if self.processor:
            self.processor.opts = self._proc_opts()
        self.save_timer.start()

    def save_config(self):
        self.cfg = self.collect()
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
        except OSError as e:
            self.log(f"Không lưu được cài đặt: {e}", "err")

    def _proc_opts(self) -> ProcessOptions:
        c = self.cfg
        return ProcessOptions(encoding=c["encoding"], start_text=c["start_text"], stop_text=c["stop_text"],
                              ignore_texts=[t for t in c["ignore_texts"].split(",") if t.strip()],
                              dedupe_seconds=float(c["dedupe_seconds"]))

    def _refresh_ports(self):
        cur = self.cb_com.currentText()
        self.cb_com.clear()
        self.cb_com.addItems(list_serial_ports())
        if cur:
            self.cb_com.setCurrentText(cur)

    def _update_mode(self, *_):
        mode = self.cb_mode.currentData()
        self.net_box.setVisible(mode != "serial")
        self.ser_box.setVisible(mode == "serial")
        self.host_field.setVisible(mode in ("tcp_server", "udp"))
        self.devip_field.setVisible(mode == "tcp_client")
        ips = local_ips()
        port = self.sp_port.value()
        ip_list = ", ".join(f"<b>{i}</b>" for i in ips) or "?"
        if mode == "tcp_server":
            h = (f"<b>Cài trên IDMVS</b> → Communication Settings:<br>"
                 f"• Bật <b>TCP Client Protocol</b><br>"
                 f"• TCP Dest. Address = IP của PC <u>cùng dải</u> với máy đọc mã: {ip_list}<br>"
                 f"• TCP Dest. Port = <b>{port}</b>")
        elif mode == "tcp_client":
            h = (f"<b>Cài trên IDMVS</b> → Communication Settings:<br>"
                 f"• Bật <b>TCP Server Protocol</b>, TCP Server Port = <b>{port}</b><br>"
                 f"• Nhập IP máy đọc mã ở trên (xem trên thanh tiêu đề IDMVS)")
        elif mode == "udp":
            h = (f"<b>Cài trên IDMVS</b> → Communication Settings:<br>"
                 f"• Bật <b>UDP Protocol</b><br>"
                 f"• UDP Dst Ip = IP của PC cùng dải: {ip_list}<br>• UDP Dst Port = <b>{port}</b>")
        else:
            h = ("<b>Cài trên IDMVS</b>: bật <b>Serial Protocol</b>; Baudrate, Data bits, Parity, "
                 "Stop bits phải giống hệt bên dưới.")
        h += "<br><span style='color:#64748b'>Máy đọc mã phải ở Running Mode = <b>Normal</b>.</span>"
        self.hint.setText(h)

    # ============================================================ browser
    def _welcome_html(self):
        return """<html><body style="font-family:Segoe UI,sans-serif;background:#f8fafc;color:#334155;
        display:flex;align-items:center;justify-content:center;height:90vh;margin:0">
        <div style="text-align:center;max-width:460px"><div style="font-size:46px">🌐</div>
        <h2 style="margin:8px 0;color:#0f172a">Mở trang web cần nhập liệu</h2>
        <p>Nhập link vào thanh địa chỉ phía trên rồi nhấn <b>Enter</b>. Đăng nhập nếu cần,
        sau đó dùng <b>Chọn ô trên trang</b> ở bước 2.</p></div></body></html>"""

    def go_url(self):
        t = self.ed_url.text().strip()
        if t:
            self.view.load(QUrl.fromUserInput(t))

    def go_home(self):
        if self.ed_home.text().strip():
            self.view.load(QUrl.fromUserInput(self.ed_home.text().strip()))

    def _on_load_finished(self, ok):
        if self.pick_timer.isActive():  # trang đổi giữa chừng -> chạy lại bộ chọn
            self.page.runJavaScript(PICKER_JS, QWebEngineScript.ApplicationWorld)

    def toggle_pick(self):
        if self.pick_timer.isActive():
            self.page.runJavaScript(PICKER_CANCEL_JS, QWebEngineScript.ApplicationWorld)
            return
        self.page.runJavaScript(PICKER_JS, QWebEngineScript.ApplicationWorld)
        self.pick_timer.start()
        self.btn_pick.setText("✕  Huỷ chọn ô")
        self.view.setFocus()
        self.log("Bấm vào ô nhập liệu trên trang web (Esc để huỷ)")

    def _poll_pick(self):
        def got(v):
            if v == "__WAIT__" or not isinstance(v, str):  # chưa chọn xong
                return
            v = "" if v == "__CANCEL__" else v
            self.pick_timer.stop()
            self.btn_pick.setText("🎯  Chọn ô trên trang")
            self.page.runJavaScript("window.__sbPicked = undefined;", QWebEngineScript.ApplicationWorld)
            if v:
                self.ed_sel.setText(v)
                if not self.ed_home.text().strip():
                    self.ed_home.setText(self.view.url().toString())
                self.log(f"Đã chọn ô nhập liệu: {v}", "ok")
            else:
                self.log("Đã huỷ chọn ô")
        self.page.runJavaScript("(window.__sbPicked === undefined || window.__sbPicked === null) ? '__WAIT__'"
                                " : (window.__sbPicked || '__CANCEL__')",
                                QWebEngineScript.ApplicationWorld, got)

    # ------------------------------------------------- nhập mã vào trang
    def enqueue(self, text: str, src: str = ""):
        if not text:
            return
        self.queue.append(text)
        self._next()

    def _next(self):
        if self.busy or not self.queue:
            return
        self.busy = True
        self._fill(self.queue.popleft(), time.monotonic())

    def _fill(self, text: str, t0: float):
        sel = self.cfg["selector"]
        if not sel:
            return self._done(text, False, "chưa chọn ô nhập liệu (bước 2)")
        js = f"{FILL_JS}({json.dumps(sel)}, {json.dumps(text)}, {json.dumps(self.cfg['clear_before'])})"

        def after(res):
            if res == "ok":
                mode = self.cfg["enter_mode"]
                if mode == "native":
                    self._press_enter()
                elif mode == "js":
                    self.page.runJavaScript(f"{JS_ENTER}({json.dumps(sel)})", QWebEngineScript.ApplicationWorld)
                self._done(text, True, "")
            elif res == "notfound" and time.monotonic() - t0 < 8:
                QTimer.singleShot(250, lambda: self._fill(text, t0))  # trang có thể đang tải
            elif res == "badselector":
                self._done(text, False, f"CSS selector không hợp lệ: {sel}")
            else:
                self._done(text, False, "không tìm thấy ô nhập liệu trên trang hiện tại")
        self.page.runJavaScript(js, QWebEngineScript.ApplicationWorld, after)

    def _press_enter(self):
        target = self.view.focusProxy() or self.view
        for t in (QEvent.KeyPress, QEvent.KeyRelease):
            QApplication.sendEvent(target, QKeyEvent(t, Qt.Key_Return, Qt.NoModifier, "\r"))

    def _done(self, text: str, ok: bool, err: str):
        if ok:
            self.n_ok += 1
            self.log(f"✔ Đã nhập: {text}", "ok")
        else:
            self.n_err += 1
            self.log(f"✘ Không nhập được “{text}”: {err}", "err")
        self._refresh_state()
        QTimer.singleShot(self.cfg["delay_after_ms"], self._release)

    def _release(self):
        self.busy = False
        self._next()

    # ============================================================ chạy / dừng
    def toggle_run(self):
        self.stop() if self.receiver else self.start()

    def start(self):
        if self.receiver:
            return
        self.cfg = self.collect()
        c = self.cfg
        if not c["selector"]:
            QMessageBox.information(self, APP_NAME, "Hãy chọn ô nhập liệu trên trang web trước (bước 2).")
            return
        self.save_config()
        self.processor = Processor(self._proc_opts())
        common = dict(on_data=self.bus.data.emit, on_status=self.bus.status.emit, on_conn=self.bus.conn.emit,
                      delimiter=DELIMITERS.get(c["delimiter"], b"\n"), idle_timeout=c["idle_ms"] / 1000)
        m = c["mode"]
        if m == "tcp_server":
            self.receiver = TcpServerReceiver(c["host"], c["port"], **common)
        elif m == "tcp_client":
            if not c["device_ip"]:
                QMessageBox.information(self, APP_NAME, "Hãy nhập IP của máy đọc mã.")
                return
            self.receiver = TcpClientReceiver(c["device_ip"], c["port"], **common)
        elif m == "udp":
            self.receiver = UdpReceiver(c["host"], c["port"], **common)
        else:
            if not c["serial_port"]:
                QMessageBox.information(self, APP_NAME, "Hãy chọn cổng COM.")
                return
            self.receiver = SerialReceiver(c["serial_port"], c["baudrate"], c["bytesize"],
                                           PARITY[c["parity"]], float(c["stopbits"]), **common)
        if self.view.url().scheme() in ("", "data", "about") and c["url"]:
            self.go_home()
        self.receiver.start()
        self.log("Bắt đầu nhận dữ liệu", "info")
        self._refresh_state()

    def stop(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
        self.peers.clear()
        self.log("Đã dừng", "info")
        self._refresh_state()

    # ============================================================ sự kiện
    def on_status(self, s: str):
        lvl = "err" if s.startswith(("Lỗi", "Không")) else None
        self.log(s, lvl)

    def on_conn(self, ok: bool, src: str):
        (self.peers.add if ok else self.peers.discard)(src)
        self._refresh_state()

    def on_data(self, raw: bytes, src: str):
        text = self.processor.process(raw) if self.processor else None
        if text is None:
            self.log(f"[{src}] bỏ qua: {raw!r}", "muted")
            return
        self.log(f"[{src}] nhận: {text}    ‹dữ liệu thô: {raw!r}›")
        self.enqueue(text, src)

    def _refresh_state(self):
        running = self.receiver is not None
        dot = lambda col: f"<span style='color:{col}'>●</span>"  # noqa: E731
        self.chip_run.setText(f"{dot('#22c55e' if running else '#94a3b8')} "
                              f"{'Đang chạy' if running else 'Đã dừng'}")
        if not running:
            self.chip_dev.setText(f"{dot('#94a3b8')} Thiết bị: —")
        elif self.peers:
            ips = sorted({p.rsplit(':', 1)[0] if ':' in p else p for p in self.peers})
            self.chip_dev.setText(f"{dot('#22c55e')} Thiết bị: {', '.join(ips)}")
        else:
            self.chip_dev.setText(f"{dot('#f59e0b')} Đang chờ thiết bị…")
        self.chip_cnt.setText(f"Đã nhập <b>{self.n_ok}</b>  ·  Lỗi <b>{self.n_err}</b>")
        self.btn_run.setText("■  Dừng" if running else "▶  Bắt đầu")
        self.btn_run.setObjectName("Stop" if running else "Start")
        self.btn_run.style().unpolish(self.btn_run)
        self.btn_run.style().polish(self.btn_run)
        for w in (self.cb_mode, self.net_box, self.ser_box):
            w.setEnabled(not running)
        self.setWindowTitle(f"{APP_NAME} — {'Đang chạy' if running else 'Đã dừng'} · {self.n_ok} mã")

    def log(self, msg: str, lvl: str | None = None):
        col = {"ok": "#4ade80", "err": "#f87171", "info": "#60a5fa", "muted": "#64748b"}.get(lvl, "#cbd5e1")
        self.logview.appendHtml(f"<span style='color:#64748b'>{time.strftime('%H:%M:%S')}</span>&nbsp; "
                                f"<span style='color:{col}'>{escape(msg)}</span>")

    def closeEvent(self, e):
        self.save_config()
        if self.receiver:
            self.receiver.stop()
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS.replace("__CHECK__", check_png()))
    app.setFont(QFont("Segoe UI", 10))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
