# -*- coding: utf-8 -*-
"""
Win11 Calendar — 原生透明无边框桌面日历
不依赖 Edge、不劫持任务栏时钟；常驻桌面悬浮、可拖拽。
数据沿用 AppData/Roaming/Win11Calendar 下的 tasks/settings/holidays.json。
"""
import os, sys, json, time, base64, subprocess, threading, urllib.request, traceback, random
from datetime import datetime, timedelta, date
from functools import lru_cache
import winreg

from PyQt5.QtCore import (Qt, QTimer, QPoint, QPointF, QRect, QRectF, QSize, pyqtSignal,
                          QThread, QObject)
from PyQt5.QtGui import (QPainter, QPainterPath, QColor, QLinearGradient, QPen,
                         QFont, QIcon, QGuiApplication, QFontMetrics)
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                             QGridLayout, QLabel, QPushButton, QLineEdit, QSpinBox,
                             QSystemTrayIcon, QMenu, QAction, QScrollArea, QSizePolicy,
                             QFrame, QToolButton)

from lunar_python import Lunar, Solar

# ---------------- 路径与常量 ----------------
APP = 'Win11Calendar'
DATA = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), APP)
TASKS_FILE = os.path.join(DATA, 'tasks.json')
SETTINGS_FILE = os.path.join(DATA, 'settings.json')
HOLIDAYS_FILE = os.path.join(DATA, 'holidays.json')
LOG_FILE = os.path.join(DATA, 'native.log')
WIN_W, WIN_H = 380, 663
MARGIN = 14          # 阴影留白
RADIUS = 12

def res(name):
    if getattr(sys, 'frozen', False):
        return os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__))), name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)

def log(msg):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write('[%s] %s\n' % (datetime.now().strftime('%H:%M:%S'), msg))
    except Exception:
        pass

# ---------------- 开机自启（当前用户 Run 项） ----------------
AUTO_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
AUTO_NAME = 'Win11Calendar'

def autostart_command():
    exe = sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(sys.argv[0])
    return '"%s"' % exe

def is_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTO_KEY, 0, winreg.KEY_READ) as k:
            value, _ = winreg.QueryValueEx(k, AUTO_NAME)
            return bool(value)
    except OSError:
        return False

def set_autostart(enabled, command=None):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTO_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, AUTO_NAME, 0, winreg.REG_SZ, command or autostart_command())
            else:
                try:
                    winreg.DeleteValue(k, AUTO_NAME)
                except OSError:
                    pass
        return True
    except Exception as e:
        log('autostart ' + str(e))
        return False

def read_json(path, default):
    try:
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        log('read_json %s: %s' % (path, e))
    return default

def write_json(path, obj):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    except Exception as e:
        log('write_json %s: %s' % (path, e))

def uid():
    return datetime.now().strftime('%H%M%S%f') + ''.join(random.choice('0123456789abcde') for _ in range(4))

def key_of(d):
    return '%04d-%02d-%02d' % (d.year, d.month, d.day)

def parse_key(k):
    y, m, d = [int(x) for x in k.split('-')]
    return date(y, m, d)

# ---------------- 节假日内置兜底 ----------------
SEED_2026 = {
    "2026-01-01": {"off": True, "name": "元旦"}, "2026-01-02": {"off": True, "name": "元旦"},
    "2026-01-03": {"off": True, "name": "元旦"}, "2026-01-04": {"off": False, "name": "元旦"},
    "2026-02-14": {"off": False, "name": "春节"}, "2026-02-15": {"off": True, "name": "春节"},
    "2026-02-16": {"off": True, "name": "春节"}, "2026-02-17": {"off": True, "name": "春节"},
    "2026-02-18": {"off": True, "name": "春节"}, "2026-02-19": {"off": True, "name": "春节"},
    "2026-02-20": {"off": True, "name": "春节"}, "2026-02-21": {"off": True, "name": "春节"},
    "2026-02-22": {"off": True, "name": "春节"}, "2026-02-23": {"off": True, "name": "春节"},
    "2026-02-28": {"off": False, "name": "春节"},
    "2026-04-04": {"off": True, "name": "清明节"}, "2026-04-05": {"off": True, "name": "清明节"},
    "2026-04-06": {"off": True, "name": "清明节"},
    "2026-05-01": {"off": True, "name": "劳动节"}, "2026-05-02": {"off": True, "name": "劳动节"},
    "2026-05-03": {"off": True, "name": "劳动节"}, "2026-05-04": {"off": True, "name": "劳动节"},
    "2026-05-05": {"off": True, "name": "劳动节"}, "2026-05-09": {"off": False, "name": "劳动节"},
    "2026-06-19": {"off": True, "name": "端午节"}, "2026-06-20": {"off": True, "name": "端午节"},
    "2026-06-21": {"off": True, "name": "端午节"},
    "2026-09-20": {"off": False, "name": "国庆节"},
    "2026-09-25": {"off": True, "name": "中秋节"}, "2026-09-26": {"off": True, "name": "中秋节"},
    "2026-09-27": {"off": True, "name": "中秋节"},
    "2026-10-01": {"off": True, "name": "国庆节"}, "2026-10-02": {"off": True, "name": "国庆节"},
    "2026-10-03": {"off": True, "name": "国庆节"}, "2026-10-04": {"off": True, "name": "国庆节"},
    "2026-10-05": {"off": True, "name": "国庆节"}, "2026-10-06": {"off": True, "name": "国庆节"},
    "2026-10-07": {"off": True, "name": "国庆节"}, "2026-10-10": {"off": False, "name": "国庆节"},
}

def holiday_store():
    st = read_json(HOLIDAYS_FILE, None)
    if not st or not isinstance(st, dict):
        st = {'updatedAt': None, 'source': 'builtin', 'years': {'2026': SEED_2026}, 'custom': {}}
        write_json(HOLIDAYS_FILE, st)
    st.setdefault('years', {})
    st.setdefault('custom', {})
    return st

def fetch_holiday_year(year):
    sources = [
        ('https://cdn.jsdelivr.net/gh/NateScarlet/holiday-cn@master/%d.json' % year, 'holiday-cn'),
        ('https://timor.tech/api/holiday/year/%d' % year, 'timor'),
    ]
    for url, tag in sources:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            js = json.loads(urllib.request.urlopen(req, timeout=8).read().decode('utf-8'))
            out = {}
            if tag == 'holiday-cn':
                for x in js.get('days', []) or []:
                    d = str(x.get('date', ''))[:10]
                    if len(d) == 10:
                        out[d] = {'off': bool(x.get('isOffDay')), 'name': x.get('name', '') or ''}
            else:
                for v in (js.get('holiday') or {}).values():
                    d = str(v.get('date', ''))[:10]
                    if len(d) == 10:
                        out[d] = {'off': bool(v.get('holiday')), 'name': v.get('name', '') or ''}
            out = {k: v for k, v in out.items() if k.startswith(str(year))}
            if out:
                return out, tag
        except Exception as e:
            log('holiday %d via %s: %s' % (year, tag, e))
    return None, None

def refresh_holidays(years=None):
    now = datetime.now()
    years = years or [now.year, now.year + 1]
    got = {}
    for yr in years:
        days, tag = fetch_holiday_year(yr)
        if days:
            got[str(yr)] = days
    if got:
        st = read_json(HOLIDAYS_FILE, {}) or {}
        st.setdefault('years', {}); st.setdefault('custom', {})
        st['years'].update(got)
        st['updatedAt'] = now.strftime('%Y-%m-%dT%H:%M:%S')
        st['source'] = 'online'
        write_json(HOLIDAYS_FILE, st)
    return bool(got)

# ---------------- 农历文案 ----------------
def lunar_text(dt, full=False):
    try:
        l = Lunar.fromDate(dt)
        s = Solar.fromDate(dt)
        sf = s.getFestivals() or []
        lf = l.getFestivals() or []
        jq = l.getJieQi()
        if sf:
            v = sf[0]
        elif lf:
            v = lf[0]
        elif jq:
            v = jq
        else:
            day = l.getDayInChinese()
            mo = l.getMonthInChinese() + '月'
            v = (mo + day) if full else (mo if day == '初一' else day)
        return '元旦' if v == '元旦节' else v
    except Exception:
        return ''

@lru_cache(maxsize=4096)
def lunar_cached(y, m, d, full=False):
    """农历计算缓存：翻月份时避免对同一天反复计算。"""
    return lunar_text(datetime(y, m, d), full)

# ---------------- 原生提醒（WinRT toast） ----------------
PS_TOAST = r'''
param([string]$B64)
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime] | Out-Null
$decoded = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($B64))
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($decoded)
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Microsoft.Windows.Shell.RunDialog').Show($toast)
'''

def esc_xml(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            .replace('"', '&quot;').replace("'", '&apos;'))

def send_toast(title, message):
    try:
        xml = ('<toast scenario="reminder"><visual><binding template="ToastGeneric">'
               '<text>' + esc_xml(title) + '</text><text>' + esc_xml(message) + '</text>'
               '</binding></visual></toast>')
        b64 = base64.b64encode(xml.encode('utf-8')).decode('ascii')
        ps = os.path.join(DATA, '_toast.ps1')
        os.makedirs(DATA, exist_ok=True)
        with open(ps, 'w', encoding='utf-8') as f:
            f.write(PS_TOAST)
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
        subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                        '-File', ps, '-B64', b64], creationflags=flags, timeout=12,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            import winsound
            winsound.PlaySound('SystemAsterisk', winsound.SND_ALIAS | winsound.SND_ASYNC)
        except Exception:
            pass
        log('toast %s / %s' % (title, message))
    except Exception as e:
        log('toast error ' + str(e))

# ---------------- 主题 ----------------
ACCENTS = ['#0067c0', '#00809d', '#7a5af8', '#c42b1c', '#107c41', '#d83b8f', '#e39b00', '#5b6573']
TH = {}

def hex_rgb(h):
    h = h.lstrip('#')
    n = int(h, 16)
    return (n >> 16 & 255, (n >> 8) & 255, n & 255)

def rgba(h, a):
    r, g, b = hex_rgb(h)
    return QColor(r, g, b, int(a * 255))

def qss_rgba(h, a):
    r, g, b = hex_rgb(h)
    return 'rgba(%d,%d,%d,%s)' % (r, g, b, a)

def build_theme(mode, accent):
    dark = mode == 'dark'
    r, g, b = hex_rgb(accent)
    dk = lambda c: max(0, int(c * 0.85))
    th = {
        'dark': dark,
        'accent': accent,
        'accent_hover': '#%02x%02x%02x' % (dk(r), dk(g), dk(b)),
        'text': '#f3f3f3' if dark else '#1b1b1b',
        'muted': '#c8c8c8' if dark else '#616161',
        'faint': '#989898' if dark else '#9a9a9a',
        'holiday': '#ff7b6b' if dark else '#c42b1c',
        'rest': '#5cdb9a' if dark else '#107c41',
        'work': '#f0b45c' if dark else '#b45309',
        'danger': '#ff7b6b' if dark else '#c42b1c',
    }
    if dark:
        th.update(line='rgba(255,255,255,0.12)', hover='rgba(255,255,255,0.08)',
                  hover2='rgba(255,255,255,0.13)', chip='rgba(255,255,255,0.07)',
                  chipLine='rgba(255,255,255,0.12)', card1='#2b2d32', card2='#1b1b22',
                  border='rgba(255,255,255,0.10)', shadow='rgba(0,0,0,0.55)')
        th['accentSoft'] = 'rgba(%d,%d,%d,0.18)' % (r, g, b)
    else:
        th.update(line='rgba(0,0,0,0.08)', hover='rgba(0,0,0,0.05)',
                  hover2='rgba(0,0,0,0.09)', chip='rgba(255,255,255,0.72)',
                  chipLine='rgba(0,0,0,0.06)', card1='#fafdff', card2='#e8f0f9',
                  border='rgba(255,255,255,0.60)', shadow='rgba(0,0,0,0.20)')
        th['accentSoft'] = 'rgba(%d,%d,%d,0.12)' % (r, g, b)
    return th

def apply_global_theme(th):
    TH.clear(); TH.update(th)
    f = QFont('Segoe UI')
    if not f.exactMatch():
        f = QFont('Microsoft YaHei')
    return f

# ---------------- 可拖拽标题区 ----------------
class DragHandle(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self._drag = None
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPos() - self.window().frameGeometry().topLeft()
            e.accept()
    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.window().move(e.globalPos() - self._drag)
            e.accept()
    def mouseReleaseEvent(self, e):
        self._drag = None

# ---------------- 日期格 ----------------
class DayCell(QWidget):
    clicked = pyqtSignal(str)
    rightClicked = pyqtSignal(str, QPoint)
    def __init__(self, key, parent=None):
        super().__init__(parent)
        self.key = key
        self.num = ''; self.sub = ''; self.kind = ''
        self.out = False; self.today = False; self.sel = False
        self.dot = 0
        self.hover = False
        self.setFixedSize(46, 49)
        self.setMouseTracking(True)
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        if self.sel or self.hover:
            path = QPainterPath(); path.addRoundedRect(QRectF(r.adjusted(0, 0, 0, 0)), 6, 6)
            p.fillPath(path, rgba(TH['accent'], 0.14) if self.sel
                       else rgba(TH['text'], 0.05 if not TH['dark'] else 0.08))
        op = 0.48 if self.out else 1.0
        p.setOpacity(op)
        cy = 15
        if self.today:
            p.setPen(Qt.NoPen); p.setBrush(QColor(TH['accent']))
            p.drawEllipse(QRectF(r.width()/2 - 13, cy - 13, 26, 26))
        f = QFont('Segoe UI'); f.setPixelSize(14); f.setBold(self.today or self.sel)
        p.setFont(f); p.setPen(QColor('#ffffff') if self.today else QColor(TH['text']))
        p.drawText(QRectF(0, cy - 13, r.width(), 26), Qt.AlignCenter, self.num)
        col = TH['text']
        if self.today:
            col = TH['accent']
        elif self.kind == 'official':
            col = TH['holiday']
        elif self.kind == 'rest':
            col = TH['rest']
        elif self.kind == 'work':
            col = TH['work']
        else:
            col = TH['muted']
        f2 = QFont('Segoe UI'); f2.setPixelSize(9)
        p.setFont(f2); p.setPen(QColor(col))
        p.drawText(QRectF(0, 30, r.width(), 14), Qt.AlignCenter, self.sub)
        p.setOpacity(1.0)
        if self.dot:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(TH['danger'] if self.dot == 2 else TH['accent']))
            p.drawEllipse(QRectF(r.width()/2 - 2, r.height() - 5, 4, 4))
    def enterEvent(self, e):
        self.hover = True; self.update()
    def leaveEvent(self, e):
        self.hover = False; self.update()
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.key)
        elif e.button() == Qt.RightButton:
            self.rightClicked.emit(self.key, e.globalPos())
    def contextMenuEvent(self, e):
        self.rightClicked.emit(self.key, e.globalPos())

# ---------------- 勾选圆 ----------------
class CheckCircle(QWidget):
    toggled = pyqtSignal()
    def __init__(self, done=False, parent=None):
        super().__init__(parent)
        self.done = done
        self.setFixedSize(16, 16)
        self.setCursor(Qt.PointingHandCursor)
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        rr = QRectF(1.5, 1.5, 13, 13)
        if self.done:
            p.setBrush(QColor(TH['accent'])); p.setPen(Qt.NoPen)
            p.drawEllipse(rr)
            p.setPen(QPen(QColor('#ffffff'), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(5, 8.2), QPointF(7.2, 10.4))
            p.drawLine(QPointF(7.2, 10.4), QPointF(11.2, 5.8))
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(TH['muted']), 1.3))
            p.drawEllipse(rr)
    def mousePressEvent(self, e):
        self.done = not self.done; self.update(); self.toggled.emit()

# ---------------- 任务行 ----------------
class TaskRow(QWidget):
    changed = pyqtSignal(int)
    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task
        self.setObjectName('taskRow')
        lay = QHBoxLayout(self); lay.setContentsMargins(6, 3, 4, 3); lay.setSpacing(8)
        self.chk = CheckCircle(bool(task.get('done')))
        self.chk.toggled.connect(self._on_toggle)
        lay.addWidget(self.chk, 0, Qt.AlignTop)
        body = QWidget(); bl = QVBoxLayout(body); bl.setContentsMargins(0, 0, 0, 0); bl.setSpacing(1)
        title = QLabel(task.get('title', ''))
        title.setObjectName('taskTitle'); title.setWordWrap(True)
        if task.get('done'):
            title.setStyleSheet('color:%s;text-decoration:line-through;' % TH['faint'])
        bl.addWidget(title)
        meta = []
        if task.get('time'):
            meta.append(task['time'])
        if task.get('remind') and not task.get('done'):
            adv = task.get('advance')
            meta.append(('提前%s分' % adv) if adv else '提醒')
        if meta:
            ml = QLabel('  ·  '.join(meta)); ml.setObjectName('taskMeta'); bl.addWidget(ml)
        lay.addWidget(body, 1)
        dele = QToolButtonMini('×')
        dele.clicked.connect(self._on_delete)
        lay.addWidget(dele, 0, Qt.AlignTop)
    def _on_toggle(self):
        self.task['done'] = self.chk.done
        if self.task['done']:
            self.task['fired'] = True
        self.changed.emit(1)
    def _on_delete(self):
        self.changed.emit(2)

class QToolButtonMini(QPushButton):
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setObjectName('delBtn'); self.setFixedSize(20, 20)
        self.setCursor(Qt.PointingHandCursor); self.setToolTip('删除')

# ---------------- 设置弹层 ----------------
class SettingsPopup(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Popup | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(224)
        root = QVBoxLayout(self); root.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        box = QWidget(); box.setObjectName('popCard')
        bl = QVBoxLayout(box); bl.setContentsMargins(12, 12, 12, 12); bl.setSpacing(7)
        h = QLabel('强调色'); h.setObjectName('popHead'); bl.addWidget(h)
        sw = QWidget(); sl = QHBoxLayout(sw); sl.setContentsMargins(0, 0, 0, 0); sl.setSpacing(7)
        self.swatches = []
        for c in ACCENTS:
            b = QPushButton(); b.setObjectName('swatch'); b.setFixedSize(20, 20)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _, cc=c: self.win.set_accent(cc))
            sl.addWidget(b); self.swatches.append((c, b))
        bl.addWidget(sw)
        self.btnMode = QPushButton(); self.btnMode.setObjectName('popBtn')
        self.btnMode.clicked.connect(self.win.toggle_mode); bl.addWidget(self.btnMode)
        row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(QLabel('提前提醒(分)')); self.spinAdv = QSpinBox()
        self.spinAdv.setRange(0, 120); self.spinAdv.setObjectName('popSpin')
        self.spinAdv.valueChanged.connect(self.win.set_advance); rl.addWidget(self.spinAdv)
        bl.addWidget(row)
        hh = QLabel('法定节假日'); hh.setObjectName('popHead'); bl.addWidget(hh)
        self.holStatus = QLabel('读取中…'); self.holStatus.setObjectName('popSub'); self.holStatus.setWordWrap(True)
        bl.addWidget(self.holStatus)
        self.btnHol = QPushButton('立即更新'); self.btnHol.setObjectName('popBtn')
        self.btnHol.clicked.connect(self.win.manual_holiday_refresh); bl.addWidget(self.btnHol)
        sep = QFrame(); sep.setObjectName('popSep'); sep.setFrameShape(QFrame.HLine); bl.addWidget(sep)
        self.btnTop = QPushButton(); self.btnTop.setObjectName('popBtn')
        self.btnTop.clicked.connect(self.win.toggle_topmost); bl.addWidget(self.btnTop)
        self.btnAuto = QPushButton(); self.btnAuto.setObjectName('popBtn')
        self.btnAuto.clicked.connect(self.win.toggle_autostart); bl.addWidget(self.btnAuto)
        btnTest = QPushButton('测试提醒'); btnTest.setObjectName('popBtn')
        btnTest.clicked.connect(lambda: threading.Thread(target=send_toast,
                                args=('日历提醒测试', '这是一条测试通知'), daemon=True).start())
        bl.addWidget(btnTest)
        btnHide = QPushButton('隐藏面板'); btnHide.setObjectName('popBtn')
        btnHide.clicked.connect(self.win.hide_to_tray); bl.addWidget(btnHide)
        root.addWidget(box)
        self.refresh()
    def paintEvent(self, e):
        pass
    def refresh(self):
        th = TH
        for c, b in self.swatches:
            border = '2px solid %s' % (th['text'] if c == self.win.accent else 'transparent')
            b.setStyleSheet('QPushButton#swatch{background:%s;border:%s;border-radius:10px;}'
                            'QPushButton#swatch:hover{margin:1px;}' % (c, border))
        self.btnMode.setText('深色模式' if not th['dark'] else '浅色模式')
        self.btnTop.setText('取消置顶' if self.win.topmost else '置顶悬浮')
        if getattr(self.win, '_auto_fail', False):
            self.btnAuto.setText('自启设置失败')
        else:
            self.btnAuto.setText('开机自启：已开启' if is_autostart() else '开机自启：已关闭')
        self.spinAdv.blockSignals(True); self.spinAdv.setValue(self.win.advance); self.spinAdv.blockSignals(False)
        st = holiday_store()
        ys = sorted((st.get('years') or {}).keys())
        up = st.get('updatedAt') or '内置数据'
        if len(up) >= 10 and up[4] == '-':
            up = up[:10]
        self.holStatus.setText('更新于 %s · 含 %s 年' % (up, '、'.join(ys) if ys else '—'))

# ---------------- 主窗口 ----------------
class CalendarWindow(QWidget):
    # 节假日更新在后台线程完成，完成后由信号切回界面线程刷新
    holidayUpdated = pyqtSignal()
    holManualDone = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(WIN_W, WIN_H)
        self._hol_thread = None
        self.holidayUpdated.connect(self._on_holiday_updated)
        self.holManualDone.connect(self._on_manual_holiday_done)

        s = read_json(SETTINGS_FILE, {}) or {}
        self.mode = s.get('mode', 'light')
        self.accent = s.get('accent', '#00809d')
        if self.accent not in ACCENTS:
            self.accent = '#00809d'
        self.advance = int(s.get('advance', 15) or 15)
        # 默认不置顶：悬浮在桌面但不遮挡其它窗口；可在设置里重新开启
        self.topmost = bool(s.get('topmost', False))
        self._apply_window_flags()
        self.tasks = read_json(TASKS_FILE, {}) or {}
        self.holidays = holiday_store()
        self.cursor = date.today()
        self.selected = key_of(date.today())

        apply_global_theme(build_theme(self.mode, self.accent))
        self._build_ui()
        self._apply_styles()
        self._render_all()

        self.popup = SettingsPopup(self)
        self._build_tray()
        self._place_initial()

        self.remind_timer = QTimer(self); self.remind_timer.timeout.connect(self.fire_due)
        self.remind_timer.start(10000)
        QTimer.singleShot(1200, self.fire_due)
        self.hol_timer = QTimer(self); self.hol_timer.timeout.connect(self._holiday_auto)
        self.hol_timer.start(6 * 3600 * 1000)
        QTimer.singleShot(5000, self._holiday_auto)

    # ---------- UI ----------
    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        self.card = QWidget(); self.card.setObjectName('appCard')
        root.addWidget(self.card)
        lay = QVBoxLayout(self.card); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)

        # header
        self.header = QWidget(); self.header.setFixedHeight(58)
        hl = QHBoxLayout(self.header); hl.setContentsMargins(17, 15, 14, 10)
        drag = DragHandle(self.header); dl = QVBoxLayout(drag); dl.setContentsMargins(0, 0, 0, 0); dl.setSpacing(2)
        self.headDate = QLabel(); self.headDate.setObjectName('headDate')
        self.headLunar = QLabel(); self.headLunar.setObjectName('headLunar')
        dl.addWidget(self.headDate); dl.addWidget(self.headLunar)
        hl.addWidget(drag, 1, Qt.AlignTop)
        acts = QWidget(); al = QHBoxLayout(acts); al.setContentsMargins(0, 0, 0, 0); al.setSpacing(5)
        self.btnSetting = self._icon_btn('⚙', 'popBtnIcon')
        self.btnSetting.clicked.connect(self.toggle_settings)
        self.btnAgenda = self._icon_btn('─', 'popBtnIcon')
        self.btnAgenda.setToolTip('最小化隐藏（点击托盘图标可恢复）')
        self.btnAgenda.clicked.connect(self.hide_to_tray)
        al.addWidget(self.btnSetting); al.addWidget(self.btnAgenda)
        hl.addWidget(acts, 0, Qt.AlignTop)
        lay.addWidget(self.header)

        lay.addWidget(self._sep())
        # month nav
        nav = QWidget(); nav.setFixedHeight(40)
        nl = QHBoxLayout(nav); nl.setContentsMargins(17, 8, 14, 4)
        self.monthTitle = QLabel(); self.monthTitle.setObjectName('monthTitle')
        nl.addWidget(self.monthTitle, 1)
        today = QPushButton('今天'); today.setObjectName('todayBtn'); today.clicked.connect(self.go_today)
        prevb = QPushButton('‹'); prevb.setObjectName('navBtn'); prevb.clicked.connect(lambda: self.shift_month(-1))
        nextb = QPushButton('›'); nextb.setObjectName('navBtn'); nextb.clicked.connect(lambda: self.shift_month(1))
        nl.addWidget(today); nl.addWidget(prevb); nl.addWidget(nextb)
        lay.addWidget(nav)

        # calendar
        cal = QWidget(); cl = QVBoxLayout(cal); cl.setContentsMargins(12, 0, 12, 6); cl.setSpacing(2)
        wk = QWidget(); wl = QHBoxLayout(wk); wl.setContentsMargins(0, 0, 0, 0); wl.setSpacing(0)
        for i, w in enumerate(['一', '二', '三', '四', '五', '六', '日']):
            lb = QLabel(w); lb.setObjectName('weekWe' if i >= 5 else 'weekDay')
            lb.setFixedSize(46, 20); lb.setAlignment(Qt.AlignCenter); wl.addWidget(lb)
        cl.addWidget(wk)
        grid = QGridLayout(); grid.setSpacing(0); grid.setContentsMargins(0, 0, 0, 0)
        self.cells = []
        for i in range(42):
            c = DayCell(''); c.clicked.connect(self.on_cell_click)
            c.rightClicked.connect(self.on_cell_right)
            grid.addWidget(c, i // 7, i % 7); self.cells.append(c)
        cl.addLayout(grid)
        lay.addWidget(cal)
        lay.addWidget(self._sep())

        # agenda
        self.agenda = QWidget(); self.agenda.setObjectName('agenda')
        alay = QVBoxLayout(self.agenda); alay.setContentsMargins(16, 8, 16, 0); alay.setSpacing(2)
        ah = QWidget(); ahl = QHBoxLayout(ah); ahl.setContentsMargins(0, 0, 0, 0)
        self.agendaDate = QLabel(); self.agendaDate.setObjectName('agendaDate')
        self.agendaCount = QLabel(); self.agendaCount.setObjectName('agendaCount')
        ahl.addWidget(self.agendaDate, 1); ahl.addWidget(self.agendaCount)
        alay.addWidget(ah)
        self.scroll = QScrollArea(); self.scroll.setObjectName('taskScroll')
        self.scroll.setWidgetResizable(True); self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.taskHost = QWidget(); self.taskHost.setObjectName('taskHost')
        self.taskLay = QVBoxLayout(self.taskHost); self.taskLay.setContentsMargins(0, 0, 0, 4); self.taskLay.setSpacing(1)
        self.taskLay.addStretch(1)
        self.scroll.setWidget(self.taskHost)
        alay.addWidget(self.scroll, 1)
        lay.addWidget(self.agenda, 1)

        # composer
        comp = QWidget(); comp.setFixedHeight(75)
        cm = QVBoxLayout(comp); cm.setContentsMargins(16, 7, 16, 9); cm.setSpacing(5)
        addrow = QWidget(); ar = QHBoxLayout(addrow); ar.setContentsMargins(0, 0, 0, 0); ar.setSpacing(7)
        plus = QLabel('＋'); plus.setObjectName('addPlus')
        self.addInput = QLineEdit(); self.addInput.setObjectName('addInput')
        self.addInput.setPlaceholderText('添加待办或提醒…')
        self.addInput.returnPressed.connect(self.add_task)
        self.addGo = QPushButton('添加'); self.addGo.setObjectName('addGo'); self.addGo.clicked.connect(self.add_task)
        ar.addWidget(plus); ar.addWidget(self.addInput, 1); ar.addWidget(self.addGo)
        cm.addWidget(addrow)
        opt = QWidget(); opl = QHBoxLayout(opt); opl.setContentsMargins(0, 0, 0, 0); opl.setSpacing(6)
        cm.addWidget(opt)
        self.optRow = opt; self.optLayout = opl
        from PyQt5.QtWidgets import QTimeEdit
        self.timeEdit = QTimeEdit(); self.timeEdit.setObjectName('optTime')
        self.timeEdit.setDisplayFormat('HH:mm')
        from PyQt5.QtCore import QTime
        self.timeEdit.setTime(QTime.currentTime())
        self.btnRemind = QPushButton('🔔 提醒'); self.btnRemind.setObjectName('optChip')
        self.btnRemind.setCheckable(True); self.btnRemind.setChecked(True)
        self.btnRemind.clicked.connect(self._sync_opt)
        self.spinPre = QSpinBox(); self.spinPre.setRange(0, 120); self.spinPre.setValue(self.advance)
        self.spinPre.setObjectName('optSpin'); self.spinPre.valueChanged.connect(self.set_advance)
        pre = QLabel('提前'); pre.setObjectName('optLbl')
        preMin = QLabel('分'); preMin.setObjectName('optLbl')
        self.optLayout.addWidget(self.timeEdit)
        self.optLayout.addWidget(self.btnRemind)
        self.optLayout.addWidget(pre); self.optLayout.addWidget(self.spinPre); self.optLayout.addWidget(preMin)
        lay.addWidget(comp)

    def _icon_btn(self, text, name):
        b = QPushButton(text); b.setObjectName(name); b.setFixedSize(28, 28)
        b.setCursor(Qt.PointingHandCursor); return b

    def _sep(self):
        f = QFrame(); f.setObjectName('sep'); f.setFixedHeight(1); return f

    def _build_tray(self):
        ico = QIcon(res('app.ico'))
        self.tray = QSystemTrayIcon(ico, self)
        self.tray.setToolTip('日历')
        m = QMenu()
        m.setStyleSheet(self._menu_qss())
        a_show = QAction('显示 / 隐藏', self); a_show.triggered.connect(self.toggle_visible)
        a_hide = QAction('隐藏面板', self); a_hide.triggered.connect(self.hide_to_tray)
        a_quit = QAction('退出', self); a_quit.triggered.connect(self.quit_app)
        m.addAction(a_show); m.addAction(a_hide); m.addSeparator(); m.addAction(a_quit)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _place_initial(self):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.right() - WIN_W - 24, scr.bottom() - WIN_H - 12)

    # ---------- 样式 ----------
    def _apply_styles(self):
        th = TH
        self.setStyleSheet('''
            QWidget#appCard{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
                stop:0 %(card1)s,stop:1 %(card2)s);border:1px solid %(border)s;border-radius:%(r)dpx;}
            QLabel{color:%(text)s;}
            QLabel#headDate{font-family:'Segoe UI','Microsoft YaHei';font-size:14px;font-weight:600;}
            QLabel#headLunar{font-family:'Segoe UI','Microsoft YaHei';font-size:11px;color:%(muted)s;}
            QPushButton#popBtnIcon{background:%(chip)s;border:1px solid %(chipLine)s;border-radius:6px;
                color:%(muted)s;font-size:15px;}
            QPushButton#popBtnIcon:hover{background:%(hover2)s;}
            QFrame#sep{background:%(line)s;}
            QLabel#monthTitle{font-size:13px;font-weight:600;}
            QPushButton#todayBtn{border:0;background:transparent;color:%(accent)s;font-size:11px;padding:4px 7px;border-radius:5px;}
            QPushButton#todayBtn:hover{background:%(accentSoft)s;}
            QPushButton#navBtn{border:0;background:transparent;color:%(muted)s;font-size:17px;
                min-width:24px;max-width:24px;min-height:24px;max-height:24px;border-radius:5px;}
            QPushButton#navBtn:hover{background:%(hover)s;color:%(text)s;}
            QLabel#weekDay,QLabel#weekWe{font-size:11px;color:%(muted)s;}
            QLabel#weekWe{color:%(faint)s;}
            QLabel#agendaDate{font-size:12px;font-weight:600;}
            QLabel#agendaCount{font-size:10px;color:%(faint)s;}
            QWidget#taskHost,QScrollArea#taskScroll{background:transparent;border:0;}
            QWidget#taskRow{background:transparent;border-radius:6px;}
            QWidget#taskRow:hover{background:%(hover)s;}
            QLabel#taskTitle{font-size:11.5px;}
            QLabel#taskMeta{font-size:10px;color:%(muted)s;}
            QPushButton#delBtn{border:0;background:transparent;color:%(faint)s;font-size:14px;}
            QPushButton#delBtn:hover{color:%(danger)s;}
            QLabel#empty{color:%(faint)s;font-size:11px;}
            QLabel#addPlus{color:%(muted)s;font-size:18px;}
            QLineEdit#addInput{border:0;background:transparent;color:%(text)s;font-size:12px;
                padding:2px 0;selection-background-color:%(accent)s;}
            QPushButton#addGo{border:1px solid %(chipLine)s;background:%(accent)s;color:#ffffff;
                border-radius:5px;font-size:11px;padding:4px 9px;}
            QTimeEdit#optTime,QSpinBox#optSpin{
                background:%(chip)s;border:1px solid %(chipLine)s;border-radius:5px;
                color:%(text)s;font-size:10.5px;padding:2px 4px;}
            QSpinBox#optSpin{min-width:34px;max-width:44px;}
            QLabel#optLbl{font-size:10.5px;color:%(muted)s;}
            QPushButton#optChip{background:%(chip)s;border:1px solid %(chipLine)s;border-radius:5px;
                color:%(muted)s;font-size:10.5px;padding:3px 7px;}
            QPushButton#optChip:checked{background:%(accentSoft)s;color:%(accent)s;border-color:transparent;}
            QWidget#popCard{background:%(popbg)s;border:1px solid %(chipLine)s;border-radius:10px;}
            QLabel#popHead{font-size:11px;color:%(muted)s;font-weight:600;}
            QLabel#popSub{font-size:10.5px;color:%(muted)s;}
            QPushButton#popBtn{background:%(chip)s;border:1px solid %(chipLine)s;border-radius:5px;
                color:%(text)s;font-size:11px;padding:6px;text-align:left;}
            QPushButton#popBtn:hover{background:%(hover2)s;}
            QSpinBox#popSpin{background:%(chip)s;border:1px solid %(chipLine)s;border-radius:5px;color:%(text)s;}
            QFrame#popSep{background:%(line)s;max-height:1px;}
        ''' % dict(th, r=RADIUS, popbg=('#2a2c30' if th['dark'] else '#fcfdff')))
        self._sync_opt()

    def _menu_qss(self):
        th = TH
        return '''QMenu{background:%s;color:%s;border:1px solid %s;border-radius:8px;padding:4px;}
            QMenu::item{padding:6px 20px;border-radius:4px;}
            QMenu::item:selected{background:%s;}''' % (
            '#2a2c30' if th['dark'] else '#fcfdff', th['text'], th['chipLine'],
            'rgba(255,255,255,0.10)' if th['dark'] else 'rgba(0,0,0,0.06)')

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(MARGIN - 2, MARGIN - 2, -(MARGIN - 2), -(MARGIN - 2))
        for i in range(9, 0, -1):
            a = 0.018 + (9 - i) * 0.006
            sr = QRectF(r.adjusted(-i, -i + 2, i, i + 4))
            path = QPainterPath(); path.addRoundedRect(sr, RADIUS + i, RADIUS + i)
            p.fillPath(path, QColor(0, 0, 0, int(a * 255)))

    # ---------- 渲染 ----------
    def _render_all(self):
        self._render_month(); self._render_agenda()

    def _holiday_info(self, k):
        years = self.holidays.get('years') or {}
        custom = self.holidays.get('custom') or {}
        y = k[:4]
        info = (years.get(y) or {}).get(k)
        out = None
        if info:
            out = {'kind': 'official', 'name': info.get('name', '')}
        if k in custom:
            c = custom[k]
            out = {'kind': 'work' if c.get('type') == 'work' else 'rest',
                   'name': '补班' if c.get('type') == 'work' else '排休'}
        return out

    def _render_month(self):
        c = self.cursor
        self.monthTitle.setText('%d年%d月' % (c.year, c.month))
        first = date(c.year, c.month, 1)
        start = first - timedelta(days=(first.weekday()))
        today_key = key_of(date.today())
        for i, cell in enumerate(self.cells):
            d = start + timedelta(days=i)
            k = key_of(d)
            cell.key = k
            cell.num = str(d.day)
            cell.out = (d.month != c.month)
            cell.today = (k == today_key)
            cell.sel = (k == self.selected)
            sub = lunar_cached(d.year, d.month, d.day)
            kind = ''
            info = self._holiday_info(k)
            if info and not cell.out:
                if info['kind'] == 'official' and info['name']:
                    sub = info['name']; kind = 'official'
                elif info['kind'] in ('rest', 'work'):
                    sub = info['name']; kind = info['kind']
            cell.sub = sub; cell.kind = kind
            ts = self.tasks.get(k, [])
            cell.dot = 2 if any(t.get('remind') and not t.get('done') for t in ts) else (1 if ts else 0)
            cell.update()
        sd = parse_key(self.selected)
        self.headDate.setText('%d月%d日, 星期%s' % (sd.month, sd.day, '一二三四五六日'[sd.weekday()]))
        self.headLunar.setText(lunar_cached(sd.year, sd.month, sd.day, True))

    def _render_agenda(self):
        k = self.selected
        d = parse_key(k)
        self.agendaDate.setText('%d年%d月%d日 · 待办' % (d.year, d.month, d.day))
        ts = list(self.tasks.get(k, []))
        ts.sort(key=lambda t: (t.get('done', False), t.get('time') or '99:99'))
        self.agendaCount.setText(('%d 项' % sum(1 for t in ts if not t.get('done'))) if ts else '')
        while self.taskLay.count() > 1:
            it = self.taskLay.takeAt(0)
            w = it.widget()
            if w: w.deleteLater()
        if not ts:
            lb = QLabel('这一天还没有待办'); lb.setObjectName('empty'); lb.setAlignment(Qt.AlignCenter)
            self.taskLay.insertWidget(0, lb)
        else:
            for i, t in enumerate(ts):
                row = TaskRow(t)
                row.changed.connect(lambda kind, tt=t: self._task_changed(tt, kind))
                self.taskLay.insertWidget(i, row)

    def _task_changed(self, t, kind=1):
        if kind == 2:
            self.tasks[self.selected] = [x for x in self.tasks.get(self.selected, []) if x is not t]
        write_json(TASKS_FILE, self.tasks)
        self._render_all()

    # ---------- 交互 ----------
    def on_cell_click(self, k):
        self.selected = k
        d = parse_key(k)
        self.cursor = date(d.year, d.month, 1)
        self._render_all()

    def on_cell_right(self, k, gpos):
        self.selected = k
        self._render_agenda()
        m = QMenu(self); m.setStyleSheet(self._menu_qss())
        info = self._holiday_info(k)
        cur = info['kind'] if info and info['kind'] in ('rest', 'work') else ''
        a1 = QAction('●  标记为排休' + ('   ✓' if cur == 'rest' else ''), self)
        a2 = QAction('●  标记为补班' + ('   ✓' if cur == 'work' else ''), self)
        a3 = QAction('○  清除标记', self)
        a1.triggered.connect(lambda: self._mark_day(k, 'rest'))
        a2.triggered.connect(lambda: self._mark_day(k, 'work'))
        a3.triggered.connect(lambda: self._mark_day(k, None))
        m.addAction(a1); m.addAction(a2); m.addSeparator(); m.addAction(a3)
        m.exec_(gpos)

    def _mark_day(self, k, typ):
        custom = self.holidays.setdefault('custom', {})
        if typ is None:
            custom.pop(k, None)
        else:
            custom[k] = {'type': typ}
        write_json(HOLIDAYS_FILE, self.holidays)
        self._render_all()

    def shift_month(self, delta):
        y, m = self.cursor.year, self.cursor.month + delta
        if m < 1: y, m = y - 1, 12
        if m > 12: y, m = y + 1, 1
        self.cursor = date(y, m, 1)
        self._render_month()
        # 有本地数据就直接显示；缺失年份才在后台补拉，点击不再等待网络
        have = (holiday_store().get('years') or {}).keys()
        if str(y) not in have:
            self._holiday_auto(years=[y, y + 1])

    def go_today(self):
        self.cursor = date.today(); self.selected = key_of(date.today())
        self._render_all()

    def add_task(self):
        title = self.addInput.text().strip()
        if not title: return
        k = self.selected
        self.tasks.setdefault(k, [])
        remind = self.btnRemind.isChecked()
        t = {
            'id': uid(), 'title': title,
            'time': self.timeEdit.time().toString('HH:mm') if remind else '',
            'remind': remind, 'advance': int(self.spinPre.value()) if remind else 0,
            'done': False, 'created': int(time.time() * 1000), 'fired': False,
        }
        self.tasks[k].append(t)
        self.addInput.clear()
        write_json(TASKS_FILE, self.tasks)
        self._render_all()

    def _sync_opt(self):
        on = self.btnRemind.isChecked()
        self.timeEdit.setEnabled(on); self.spinPre.setEnabled(on)

    def set_advance(self, v):
        self.advance = int(v)
        s = read_json(SETTINGS_FILE, {}) or {}
        s['advance'] = self.advance
        write_json(SETTINGS_FILE, s)

    def set_accent(self, c):
        self.accent = c
        self._save_setting('accent', c)
        apply_global_theme(build_theme(self.mode, self.accent))
        self._apply_styles(); self._render_all(); self.popup.refresh()

    def toggle_mode(self):
        self.mode = 'dark' if self.mode != 'dark' else 'light'
        self._save_setting('mode', self.mode)
        apply_global_theme(build_theme(self.mode, self.accent))
        self._apply_styles(); self._render_all(); self.popup.refresh()

    def _save_setting(self, k, v):
        s = read_json(SETTINGS_FILE, {}) or {}
        s[k] = v
        write_json(SETTINGS_FILE, s)

    def _apply_window_flags(self):
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.topmost:
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def toggle_topmost(self):
        self.topmost = not self.topmost
        self._apply_window_flags()
        self._save_setting('topmost', self.topmost)
        self.show()
        if self.topmost:
            self.raise_()
        self.popup.refresh()

    def toggle_autostart(self):
        self._auto_fail = not set_autostart(not is_autostart())
        self.popup.refresh()

    def toggle_settings(self):
        if self.popup.isVisible():
            self.popup.hide(); return
        self.popup.refresh()
        g = self.btnSetting.mapToGlobal(QPoint(0, 0))
        x = min(g.x(), QGuiApplication.primaryScreen().availableGeometry().right() - self.popup.width() - 8)
        y = g.y() + 32
        self.popup.move(x, y)
        self.popup.show(); self.popup.raise_()

    def manual_holiday_refresh(self):
        self.btnHol.setText('更新中…'); self.btnHol.setEnabled(False)
        def work():
            try:
                ok = refresh_holidays()
                self.holidays = holiday_store()
            except Exception as e:
                log('holiday manual ' + str(e))
                ok = False
            self.holManualDone.emit(ok)  # 界面控件只由主线程更新
        threading.Thread(target=work, daemon=True).start()

    def _on_manual_holiday_done(self, ok):
        self.holStatus.setText(('已更新 · ' if ok else '失败，保留本地 · ') +
                               ', '.join(sorted((self.holidays.get('years') or {}).keys())))
        self.btnHol.setText('立即更新'); self.btnHol.setEnabled(True)
        self._render_all()

    def _holiday_auto(self, years=None, force=False):
        """只做本地判断；网络请求交给后台线程，避免卡住界面。"""
        try:
            st = holiday_store()
            have = set((st.get('years') or {}).keys())
            if years:
                ys = [str(y) for y in years]
                if not force and all(y in have for y in ys):
                    return
            else:
                up = st.get('updatedAt')
                fresh = False
                if up:
                    try:
                        fresh = (datetime.now() - datetime.strptime(str(up)[:19], '%Y-%m-%dT%H:%M:%S')).days < 180
                    except Exception:
                        pass
                if fresh and not force:
                    return
                y = date.today().year
                ys = [str(y), str(y + 1)]
            if self._hol_thread and self._hol_thread.is_alive():
                return
            def work():
                try:
                    if refresh_holidays(ys):
                        self.holidays = holiday_store()
                        self.holidayUpdated.emit()
                except Exception as e:
                    log('holiday worker ' + str(e))
            self._hol_thread = threading.Thread(target=work, daemon=True)
            self._hol_thread.start()
        except Exception as e:
            log('holiday auto ' + str(e))

    def _on_holiday_updated(self):
        self.holidays = holiday_store()
        self._render_all()
        if hasattr(self, 'popup') and self.popup.isVisible():
            self.popup.refresh()

    def fire_due(self):
        try:
            now = datetime.now()
            changed = False
            for day, items in list(self.tasks.items()):
                for t in items:
                    if t.get('done') or t.get('fired') or not t.get('remind') or not t.get('time'):
                        continue
                    try:
                        hh, mm = [int(x) for x in t['time'].split(':')[:2]]
                        y, mo, dd = [int(x) for x in day.split('-')]
                        due = datetime(y, mo, dd, hh, mm)
                    except Exception:
                        continue
                    adv = t.get('advance')
                    if adv is None:
                        adv = self.advance
                    try:
                        adv = max(0, min(720, int(adv)))
                    except Exception:
                        adv = self.advance
                    target = due - timedelta(minutes=adv)
                    if now >= target and (now - target).total_seconds() <= 1800:
                        t['fired'] = True; changed = True
                        title = ('还有 %d 分钟 · %s' % (adv, t['time'])) if adv else ('待办提醒 · ' + t['time'])
                        threading.Thread(target=send_toast, args=(title, t.get('title', '待办')), daemon=True).start()
            if changed:
                write_json(TASKS_FILE, self.tasks)
                self._render_all()
        except Exception as e:
            log('fire_due ' + str(e))

    # ---------- 托盘/显隐 ----------
    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.toggle_visible()

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.show(); self.raise_(); self.activateWindow()

    def hide_to_tray(self):
        self.hide()
        self.popup.hide()

    def quit_app(self):
        self.tray.hide()
        QApplication.quit()

def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        pass
    w = CalendarWindow()
    w.show()
    sys.exit(app.exec_())

if __name__ == '__main__':
    main()
