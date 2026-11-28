# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 全唐人狂朝
"""泳听 v1.0.1 —— 图形界面（PySide6）

列表里放什么就处理什么；不读盘、不扫描目录，除非你显式要求。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from datetime import datetime

from PySide6.QtCore import QLockFile, QRect, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QDesktopServices, QFont, QIcon, QKeySequence, QPainter,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QBoxLayout,
                               QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QRadioButton, QSpinBox, QTabWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

APP_NAME = "泳听"
APP_VER = "1.0.1"
APP_AUTHOR = "全唐人狂朝"
APP_LICENSE = "GPL-3.0-or-later"
APP_HOME = "https://github.com/twxpda/yongting"
APP_SOURCE = "https://github.com/twxpda/yongting"
APP_WEIBO = "https://weibo.com/u/1280309965"
APP_GITEE = "https://gitee.com/twxpda/yongting"
BUILD_DATE = "2026-11-28"

# 更新检查只读静态 JSON，不架服务器、不上报任何信息。
# 注意：改这个列表本身需要发版；改 version.json 的内容不需要发版。
UPDATE_SOURCES = [
    "https://gitee.com/twxpda/yongting/raw/main/version.json",
    "https://cdn.jsdelivr.net/gh/twxpda/yongting@main/version.json",
    "https://twxpda.github.io/yongting/version.json",
    "",   # 留给自有域名（如 https://yongting.example.com/version.json）
]

SPONSOR_SOURCES = [
    "https://gitee.com/twxpda/yongting/raw/main/sponsor.json",
    "https://cdn.jsdelivr.net/gh/twxpda/yongting@main/sponsor.json",
    "https://twxpda.github.io/yongting/sponsor.json",
    "",
]
SPONSOR_LAYOUT = "A"          # A = 右侧上下；B = 底部左右（可在 data/设置.json 里改）


def _base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = _base_dir()
sys.path.insert(0, str(APP_DIR))
import engine   # noqa: E402
import hardware  # noqa: E402


def resource_path(rel):
    """打包后资源在 _internal；源码运行在程序目录。两处都找。"""
    cands = []
    mei = getattr(sys, "_MEIPASS", None)
    if mei:
        cands.append(Path(mei) / rel)
    cands.append(APP_DIR / rel)
    for p in cands:
        if p.exists():
            return p
    return cands[-1]

TIP_STYLE = ("QLabel{background:#c3ccd6;color:#ffffff;border-radius:7px;"
             "font-size:10px;font-weight:700;min-width:14px;max-width:14px;"
             "min-height:14px;max-height:14px;}")
PRIMARY_STYLE = ("QPushButton{background:#0f6cbd;color:#fff;border:1px solid #0f6cbd;"
                 "border-radius:6px;padding:7px 22px;font-size:14px;font-weight:600;}"
                 "QPushButton:hover{background:#0d5ea8;}"
                 "QPushButton:disabled{background:#c2d3e4;border-color:#c2d3e4;color:#f0f4f8;}")
PARAM_STYLE = ("QPushButton{background:#f7f9fb;border:1px solid #eef1f4;border-radius:8px;"
               "padding:8px 12px;text-align:left;color:#16324f;font-size:13px;}"
               "QPushButton:hover{background:#f2f8fd;border-color:#cfe0f2;}")

STATUS_WAIT = "· 待处理"
STATUS_UNCHECKED = "⊘ 未勾选"
STATUS_DONE = "✔ 完成"
STATUS_SKIP = "⏭ 已完成（跳过）"
STATUS_CANCELLED = "⊘ 已取消"


# ---------------------------------------------------------------- 配置
def data_dir():
    d = APP_DIR / "data"
    try:
        d.mkdir(parents=True, exist_ok=True)
        p = d / ".writable"
        p.write_text("1", encoding="utf-8")
        p.unlink()
        return d
    except OSError:
        alt = Path(os.environ.get("LOCALAPPDATA", str(APP_DIR))) / "有声书工具"
        alt.mkdir(parents=True, exist_ok=True)
        return alt


DATA_DIR = data_dir()
CONFIG_PATH = DATA_DIR / "设置.json"
PRESET_DIR = DATA_DIR / "预设"
SPONSOR_DIR = DATA_DIR / "赞助"
SPONSOR_DIR.mkdir(parents=True, exist_ok=True)
PRESET_BAD = re.compile(r'[\\/:*?"<>|]')

# 图标与内置赞助图：源码在 icons/，打包后在 _internal/icons/
APP_ICON = resource_path("icons/泳听.ico")
BUILTIN_SPONSOR_IMG = resource_path("icons/sponsor-default.png")

BUILTIN_PRESETS = {
    "游泳·省空间（单声道 64k 1.8x）": {
        "note": "水下听书首选：单声道 64k、1.8 倍速、-13 LUFS，约 28 MB/小时",
        "spec": {"speed": 1.8, "lufs": -13.0, "tp": -1.0, "fmt": "mp3", "bitrate": 64,
                 "sample_rate": 44100, "channels": "mono", "verify": True,
                 "structure": "rootname"}},
    "游泳·高音质（单声道 96k 1.8x）": {
        "note": "空间足够时用：96k 单声道，其余同省空间",
        "spec": {"speed": 1.8, "lufs": -13.0, "tp": -1.0, "fmt": "mp3", "bitrate": 96,
                 "sample_rate": 44100, "channels": "mono", "verify": True,
                 "structure": "rootname"}},
    "游泳·更响·水下增强（单声道 96k 1.8x）": {
        "note": "水声大、骨传导听不清时用：压缩 + -11 LUFS + 水下增强（高通+提亮）",
        "spec": {"speed": 1.8, "lufs": -11.0, "tp": -0.8, "compress": True,
                 "comp_threshold": -18.0, "comp_ratio": 3.0,
                 "comp_attack": 5.0, "comp_release": 150.0,
                 "uw_enhance": True, "uw_hp": 100.0, "uw_eq_f": 3000.0, "uw_eq_g": 3.0,
                 "fmt": "mp3", "bitrate": 96, "sample_rate": 44100, "channels": "mono",
                 "verify": True, "structure": "rootname"}},
    "通用·音量+倍速转MP3（立体声 128k 1.8x）": {
        "note": "不游泳时听：立体声 128k，1.8 倍速，适合音乐/播客",
        "spec": {"speed": 1.8, "lufs": -13.0, "tp": -1.0, "fmt": "mp3", "bitrate": 128,
                 "sample_rate": 44100, "channels": "stereo", "verify": True,
                 "structure": "rootname"}},
    "通用·只对齐音量转MP3（立体声 128k）": {
        "note": "不改速度，只把每章响度拉齐，保留立体声",
        "spec": {"speed": 1.0, "lufs": -13.0, "tp": -1.0, "fmt": "mp3", "bitrate": 128,
                 "sample_rate": 44100, "channels": "stereo", "verify": True,
                 "structure": "rootname"}},
    "通用·只统一音量（单声道 64k 1.0x）": {
        "note": "不改速度，只统一响度并转成小体积单声道 mp3",
        "spec": {"speed": 1.0, "lufs": -13.0, "tp": -1.0, "fmt": "mp3", "bitrate": 64,
                 "sample_rate": 44100, "channels": "mono", "verify": True,
                 "structure": "rootname"}},
}

# 1.0 的旧内置预设：升级到 1.0.1 时先备份再替换，自定义预设不动
OLD_BUILTIN_NAMES = [
    "游泳·省空间（64k 1.8x）",
    "游泳·高音质（96k 1.8x）",
    "游泳·更响（-11 LUFS + 压缩）",
    "只统一音量（不改速）",
]
PRESET_MARKER = ".已初始化-1.0.1"


def preset_file(name):
    return PRESET_DIR / (PRESET_BAD.sub("-", name) + ".json")


def default_spec():
    s = engine.Spec()
    s.verify = True
    s.structure = "rootname"
    return s


def spec_from_dict(d):
    base = default_spec()
    if isinstance(d, dict):
        for k, v in d.items():
            if hasattr(base, k) and v is not None:
                try:
                    setattr(base, k, v)
                except Exception:
                    pass
    return base


def load_config():
    if CONFIG_PATH.is_file():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(cfg):
    try:
        tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)
    except OSError as exc:
        print("保存配置失败：", exc)


def load_presets():
    PRESET_DIR.mkdir(parents=True, exist_ok=True)
    presets = {}
    for p in sorted(PRESET_DIR.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            presets[d.get("name") or p.stem] = d
        except Exception:
            continue
    marker = PRESET_DIR / PRESET_MARKER
    if not marker.exists():
        # 1.0 -> 1.0.1：旧内置预设备份到子目录，再换成新的 6 套。
        # 只动这 4 个已知的内置名字；用户自建预设原样保留。
        legacy = [n for n in OLD_BUILTIN_NAMES if n in presets]
        if legacy:
            backup = PRESET_DIR / "旧版备份-1.0.1"
            try:
                backup.mkdir(exist_ok=True)
                for name in legacy:
                    src = preset_file(name)
                    if src.is_file():
                        shutil.copy2(src, backup / src.name)
                        src.unlink()
                    presets.pop(name, None)
            except OSError as exc:
                print("备份旧预设失败：", exc)
        for name, d in BUILTIN_PRESETS.items():
            if name not in presets:
                presets[name] = d
                save_preset(name, d)
        try:
            marker.write_text("1", encoding="utf-8")
        except OSError:
            pass
    return presets


def save_preset(name, d):
    try:
        PRESET_DIR.mkdir(parents=True, exist_ok=True)
        d = dict(d)
        d["name"] = name
        preset_file(name).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:
        print("保存预设失败：", exc)


def delete_preset(name):
    p = preset_file(name)
    if p.is_file():
        p.unlink()


# ---------------------------------------------------------------- 日志与错误翻译
LOG_DIR = DATA_DIR / "日志"


def log_line(text):
    """所有界面提示同时落一份到 日志目录 下的当天文件。"""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        f = LOG_DIR / (datetime.now().strftime("%Y-%m-%d") + ".log")
        with open(f, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (datetime.now().strftime("%H:%M:%S"), text))
    except OSError:
        pass


def friendly_error(msg):
    """把 ffmpeg / 系统的原始报错翻成人话。"""
    m = (msg or "")
    low = m.lower()
    if "permission denied" in low or "拒绝访问" in m or "winerror 5" in low:
        return ("目标目录不可写（系统拒绝访问）。\n"
                "常见原因：目录被安全软件/系统策略保护（桌面、文档、盘符根目录常见）、"
                "目录只读、或软件被限制在工作区内运行。\n"
                "处理办法：换一个普通文件夹（例如 D:\\有声书成品），或把 ffmpeg.exe 加入安全软件信任。")
    if "winerror 32" in low or "另一个程序正在使用" in m or "being used by another" in low:
        return ("文件正被另一个程序占用（可能是上一次未结束的任务，或开了两个本软件）。\n"
                "处理办法：关掉其他正在处理的窗口，稍等几秒再试。")
    if "no space" in low or "磁盘空间" in m or "disk full" in low:
        return "磁盘空间不足，请清理输出目录所在磁盘后重试。"
    if "invalid data" in low or "moov atom" in low or "损坏" in m:
        return "源文件可能已损坏，换一个文件或重新下载该章节。"
    return m


# ---------------------------------------------------------------- 网络：更新与赞助
def ver_key(text):
    """把 1.0.1 / v1.0.1-beta 之类变成可比较的元组。"""
    nums = re.findall(r"\d+", str(text or ""))
    key = tuple(int(x) for x in nums[:4])
    return key + (0,) * (4 - len(key))


def _http_get(url, timeout=6, limit=4 * 1024 * 1024):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Yongting/%s (+%s)" % (APP_VER, APP_HOME)})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("响应过大")
    return data


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def check_update_once():
    """依次尝试 UPDATE_SOURCES；返回最新版本信息，全部失败返回 None。"""
    for url in UPDATE_SOURCES:
        if not url:
            continue
        try:
            data = _http_get(url, timeout=4)
            info = json.loads(data.decode("utf-8-sig"))
            ver = str(info.get("version") or "").strip()
            if not ver:
                continue
            info["version"] = ver
            info["source"] = url
            return info
        except Exception:
            continue
    return None


def _sponsor_dest(key):
    return SPONSOR_DIR / (key + ".png")


def fetch_sponsor_once():
    """读远程 sponsor.json，按 sha256 校验后缓存图片。返回是否有变化。"""
    for url in SPONSOR_SOURCES:
        if not url:
            continue
        try:
            data = _http_get(url, timeout=6)
            info = json.loads(data.decode("utf-8-sig"))
        except Exception:
            continue
        changed = False
        sums = info.get("sha256") or {}
        for key in ("alipay", "wechat"):
            img_url = str(info.get(key) or "").strip()
            if not img_url:
                continue
            want = str(sums.get(key) or "").strip().lower()
            dest = _sponsor_dest(key)
            if dest.is_file() and want and _sha256_bytes(dest.read_bytes()) == want:
                continue
            try:
                blob = _http_get(img_url, timeout=10)
                got = _sha256_bytes(blob)
                if want and got != want:
                    continue          # 校验不过就继续用缓存/内置图
                tmp = dest.with_name(dest.name + ".tmp")
                tmp.write_bytes(blob)
                os.replace(tmp, dest)
                changed = True
            except Exception:
                continue
        return changed
    return False


def sponsor_image(key):
    """赞助图三级降级：远程缓存 -> 内置图。"""
    p = _sponsor_dest(key)
    if p.is_file() and p.stat().st_size > 200:
        return str(p)
    return str(BUILTIN_SPONSOR_IMG)


# ---------------------------------------------------------------- 小工具
def tip(text):
    lb = QLabel("?")
    lb.setStyleSheet(TIP_STYLE)
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lb.setToolTip(text)
    lb.setCursor(Qt.CursorShape.WhatsThisCursor)
    return lb


def fmt_hms(sec):
    if not sec or sec <= 0:
        return "—"
    sec = int(round(sec))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%d:%02d" % (m, s))


def fmt_size(n):
    if not n:
        return "—"
    if n > 1024 ** 3:
        return "%.1f GB" % (n / 1024 ** 3)
    if n > 1024 ** 2:
        return "%.0f MB" % (n / 1024 ** 2)
    return "%d KB" % (n / 1024)


# ---------------------------------------------------------------- 后台线程
class ProbeWorker(QThread):
    one = Signal(int, float)
    finished_ok = Signal(bool)

    def __init__(self, tasks, ffprobe):
        super().__init__()
        self.tasks = tasks
        self.ffprobe = ffprobe
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        for i, t in self.tasks:
            if self._stop:
                self.finished_ok.emit(False)
                return
            try:
                d = engine.probe_duration(self.ffprobe, t["path"])
            except Exception:
                d = 0.0
            self.one.emit(i, d)
        self.finished_ok.emit(True)


class BatchWorker(QThread):
    file_start = Signal(int)
    file_prog = Signal(int, float)
    file_done = Signal(int, object)
    file_fail = Signal(int, str)
    log_line = Signal(str)
    all_done = Signal(object)

    def __init__(self, spec, out, file_list, overrides, workers):
        super().__init__()
        self.spec = spec
        self.out = out
        self.file_list = file_list
        self.overrides = overrides
        self.workers = workers

    def _on_file(self, kind, i, total, name, extra=None):
        idx = i - 1
        if kind == "start":
            self.file_start.emit(idx)
        elif kind == "progress":
            self.file_prog.emit(idx, float(extra or 0.0))
        elif kind == "done":
            self.file_done.emit(idx, extra)
        elif kind == "fail":
            self.file_fail.emit(idx, str(extra))

    def run(self):
        try:
            r = engine.run_batch(self.out, self.out, self.spec,
                                 log=lambda m: self.log_line.emit(str(m)),
                                 on_file=self._on_file, workers=self.workers,
                                 should_stop=engine.is_cancelled,
                                 speed_overrides=self.overrides,
                                 file_list=self.file_list)
            self.all_done.emit(r)
        except Exception as exc:  # noqa: BLE001
            self.log_line.emit("出错：" + str(exc))
            self.all_done.emit({"ok": 0, "skipped": 0, "results": [],
                                "failed": [{"src": "", "error": str(exc)}]})


class UpdateWorker(QThread):
    done = Signal(object)

    def run(self):
        self.done.emit(check_update_once())


class SponsorWorker(QThread):
    done = Signal(bool)

    def run(self):
        self.done.emit(fetch_sponsor_once())


# ---------------------------------------------------------------- 设置窗口
class SettingsDialog(QDialog):
    def __init__(self, parent, spec, hw_info, workers):
        super().__init__(parent)
        self.setWindowTitle("自定义参数设置")
        self.setMinimumWidth(720)
        self.setModal(True)
        self.working = spec_from_dict(spec.dump())
        self.result_action = "cancel"
        self.hw_info = hw_info
        self.workers_value = workers
        self.tabs = QTabWidget()
        self.tabs.addTab(self._tab_io(), "输出与文件名")
        self.tabs.addTab(self._tab_speed(), "变速")
        self.tabs.addTab(self._tab_loud(), "响度")
        self.tabs.addTab(self._tab_codec(), "编码")
        self.tabs.addTab(self._tab_adv(), "高级")
        note = QLabel("改动只应用到「本次」；想留成一套就用右边两个按钮。")
        note.setStyleSheet("color:#8b949e;font-size:12px;")
        b1 = QPushButton("另存为新预设…")
        b2 = QPushButton("保存到当前预设")
        b3 = QPushButton("仅本次应用")
        b3.setStyleSheet(PRIMARY_STYLE)
        b1.clicked.connect(lambda: self._finish("save_as"))
        b2.clicked.connect(lambda: self._finish("save"))
        b3.clicked.connect(lambda: self._finish("apply"))
        foot = QHBoxLayout()
        foot.addWidget(note)
        foot.addStretch(1)
        foot.addWidget(b1)
        foot.addWidget(b2)
        foot.addWidget(b3)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addLayout(foot)

    @staticmethod
    def _row(form, label, widget, helper, unit=None):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(widget)
        if unit:
            u = QLabel(unit)
            u.setStyleSheet("color:#8b949e;font-size:12px;")
            h.addWidget(u)
        h.addStretch(1)
        lab = QWidget()
        lh = QHBoxLayout(lab)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(0)
        lh.addWidget(QLabel(label))
        lh.addWidget(tip(helper))
        lh.addStretch(1)
        form.addRow(lab, box)

    def _tab_io(self):
        w = QWidget()
        form = QFormLayout(w)
        self.cb_naming = QComboBox()
        self.cb_naming.addItems(["源文件名", "源文件名 + 参数", "自定义模板"])
        self.cb_naming.setCurrentIndex({"name": 0, "params": 1, "template": 2}.get(self.working.naming, 0))
        self.cb_naming.setMinimumWidth(200)
        self.ed_tpl = QLineEdit(self.working.template)
        self.ed_tpl.setMinimumWidth(360)
        self._row(form, "文件名规则", self.cb_naming,
                  "源文件名（最干净）／源文件名+参数（如 第01章 [1.8x -13LUFS 64k].mp3，方便同一章跑多套参数对比）／自定义模板。")
        self._row(form, "模板", self.ed_tpl,
                  "只有选「自定义模板」时生效。变量：{name} {index} {speed} {lufs} {tp} {br} {codec} {date}")
        info = QLabel("输出目录和输出结构在「设置 → 输入输出设置」或主窗口上设置；重名冲突会在开始处理时弹窗询问。")
        info.setWordWrap(True)
        info.setStyleSheet("color:#8b949e;font-size:12px;")
        form.addRow(QLabel(""), info)
        return w

    def _tab_speed(self):
        w = QWidget()
        form = QFormLayout(w)
        self.sp_speed = QDoubleSpinBox()
        self.sp_speed.setRange(0.5, 3.0)
        self.sp_speed.setSingleStep(0.05)
        self.sp_speed.setDecimals(2)
        self.sp_speed.setValue(float(self.working.speed))
        self.cb_engine = QComboBox()
        self.cb_engine.addItems(["atempo（标准，快）", "rubberband（更平滑，慢）"])
        self.cb_engine.setCurrentIndex(1 if self.working.engine == "rubberband" else 0)
        self._row(form, "倍速", self.sp_speed,
                  "直接从数字框改。超过 2.0 自动拆成两级。游泳听有声书一般 1.5~2.0。", "倍")
        self._row(form, "变速引擎", self.cb_engine,
                  "atempo 和你原来用 ffmpeg 的做法一样，快。rubberband 更平滑但慢 1.5~3 倍。")
        return w

    def _tab_loud(self):
        w = QWidget()
        form = QFormLayout(w)
        self.sp_lufs = QDoubleSpinBox()
        self.sp_lufs.setRange(-30.0, -5.0)
        self.sp_lufs.setSingleStep(0.5)
        self.sp_lufs.setDecimals(1)
        self.sp_lufs.setValue(float(self.working.lufs))
        self.sp_tp = QDoubleSpinBox()
        self.sp_tp.setRange(-9.0, -0.1)
        self.sp_tp.setSingleStep(0.1)
        self.sp_tp.setDecimals(1)
        self.sp_tp.setValue(float(self.working.tp))
        self.chk_comp = QCheckBox("开启（更响、水下更清楚，代价是动态变扁）")
        self.chk_comp.setChecked(bool(self.working.compress))
        self.sp_thr = QDoubleSpinBox()
        self.sp_thr.setRange(-40.0, -5.0)
        self.sp_thr.setDecimals(1)
        self.sp_thr.setValue(float(self.working.comp_threshold))
        self.sp_ratio = QDoubleSpinBox()
        self.sp_ratio.setRange(1.0, 20.0)
        self.sp_ratio.setDecimals(1)
        self.sp_ratio.setValue(float(self.working.comp_ratio))
        self.chk_verify = QCheckBox("成品再测一次，显示实际响度与偏差（多约 25% 时间）")
        self.chk_verify.setChecked(bool(self.working.verify))
        self._row(form, "目标响度", self.sp_lufs,
                  "所有人都对齐到同一个响度。设了却感觉没变响，通常是撞上真峰值了，这时改开「轻度压缩」。", "LUFS")
        self._row(form, "真峰值上限", self.sp_tp,
                  "允许的最大瞬间峰值。MP3 解码后会比目标高约 1 dB，属编码器过冲，报告里会如实显示。", "dBTP")
        self._row(form, "轻度压缩", self.chk_comp,
                  "把朗读的平均电平抬起来、压低尖峰，再对齐响度——提升听感响度的正路。")
        self._row(form, "压缩阈值", self.sp_thr, "超过这个电平才开始压。有声书 -20 dB 左右比较温和。", "dB")
        self._row(form, "压缩比率", self.sp_ratio, "2.0~3.0 之间比较自然。", ": 1")
        self._row(form, "处理后回检", self.chk_verify,
                  "解码成品再测一次，表格里就会显示「成品 LUFS」和偏差。关掉只是省时间。")
        return w

    def _tab_codec(self):
        w = QWidget()
        form = QFormLayout(w)
        self.cb_fmt = QComboBox()
        self.cb_fmt.addItems(["mp3", "m4a", "opus", "flac", "wav"])
        self.cb_fmt.setCurrentText(self.working.fmt)
        self.sp_br = QSpinBox()
        self.sp_br.setRange(16, 320)
        self.sp_br.setSingleStep(8)
        self.sp_br.setValue(int(self.working.bitrate))
        self.cb_rate = QComboBox()
        self.cb_rate.addItems(["44100", "48000", "22050"])
        self.cb_rate.setCurrentText(str(self.working.sample_rate))
        self.cb_ch = QComboBox()
        self.cb_ch.addItems(["单声道（省一半空间）", "立体声", "只取左声道"])
        self.cb_ch.setCurrentIndex({"mono": 0, "stereo": 1, "left": 2}.get(self.working.channels, 0))
        self._row(form, "格式", self.cb_fmt, "防水 MP3 耳机基本只认 mp3。")
        self._row(form, "码率", self.sp_br, "语音单声道 64k 已经很干净。", "kbps CBR")
        self._row(form, "采样率", self.cb_rate, "44100 兼容性最好。", "Hz")
        self._row(form, "声道", self.cb_ch, "单声道足够；假立体声折叠可能相位抵消，改用「只取左声道」。")
        return w

    def _tab_adv(self):
        w = QWidget()
        form = QFormLayout(w)
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(0, 32)
        self.sp_workers.setValue(int(self.workers_value))
        self.sp_workers.setSpecialValueText("自动")
        self.btn_calib = QPushButton("重新标定…")
        self.btn_calib.clicked.connect(self._do_calibrate)
        self.chk_uw = QCheckBox("开启（高通 100Hz + 3kHz 提亮）")
        self.chk_uw.setChecked(bool(self.working.uw_enhance))
        self.sp_uw_hp = QSpinBox()
        self.sp_uw_hp.setRange(40, 400)
        self.sp_uw_hp.setSingleStep(10)
        self.sp_uw_hp.setValue(int(self.working.uw_hp))
        self.sp_uw_eqf = QSpinBox()
        self.sp_uw_eqf.setRange(1000, 8000)
        self.sp_uw_eqf.setSingleStep(250)
        self.sp_uw_eqf.setValue(int(self.working.uw_eq_f))
        self.sp_uw_eqg = QDoubleSpinBox()
        self.sp_uw_eqg.setRange(0.0, 9.0)
        self.sp_uw_eqg.setSingleStep(0.5)
        self.sp_uw_eqg.setDecimals(1)
        self.sp_uw_eqg.setValue(float(self.working.uw_eq_g))
        self.sp_margin = QDoubleSpinBox()
        self.sp_margin.setRange(0.0, 3.0)
        self.sp_margin.setSingleStep(0.5)
        self.sp_margin.setDecimals(1)
        self.sp_margin.setValue(float(self.working.tp_margin))
        hw = self.hw_info
        hybrid = ""
        if hw.get("hybrid"):
            hybrid = " · " + "+".join("%d%s核" % (n, k) for k, n in hw["hybrid"].items())
        lb_hw = QLabel("检测到 %d 物理核%s · 内存 %.0f GB · 建议 %d"
                       % (hw.get("physical", 0), hybrid, hw.get("ram_gb", 0),
                          hardware.suggest_workers(hw)))
        lb_hw.setStyleSheet("color:#8b949e;font-size:12px;")
        self._row(form, "并发数", self.sp_workers, "同时处理几个文件。0 = 按硬件自动。")
        form.addRow(QLabel(""), lb_hw)
        self._row(form, "自动标定", self.btn_calib,
                  "拿真实文件跑 2/4/6/8/10/12 路并发量吞吐，挑最快的。约 10~15 秒。")
        self._row(form, "水下增强", self.chk_uw,
                  "骨传导和入耳式水下耳机都适用：切掉水里传不过去的低频（省下的能量让中频更实），"
                  "再把 3kHz 附近提亮——语音清晰度主要靠这一段。属于「用音质换清晰度」。")
        self._row(form, "高通截止", self.sp_uw_hp,
                  "低于这个频率一律切掉。骨传导物理上就传不过低频，100Hz 起步；觉得人声太薄可以降到 70。", "Hz")
        self._row(form, "提亮频率", self.sp_uw_eqf, "语音清晰度最重要的频段，一般 2500~3500。", "Hz")
        self._row(form, "提亮增益", self.sp_uw_eqg, "3 dB 比较自然；超过 6 dB 会明显发尖、齿音变刺。", "dB")
        self._row(form, "编码过冲余量", self.sp_margin,
                  "压低内部目标只会让成品变轻而峰值降不了多少，默认 0。", "dB")
        return w

    def _do_calibrate(self):
        parent = self.parent()
        sample = parent.tasks[0]["path"] if getattr(parent, "tasks", None) else None
        if not sample:
            QMessageBox.information(self, "自动标定", "请先在主界面加一个文件。")
            return
        self.btn_calib.setEnabled(False)
        self.btn_calib.setText("标定中…")
        QApplication.processEvents()
        try:
            best, table = hardware.calibrate(engine, sample, self.collect_spec())
            self.sp_workers.setValue(int(best))
            lines = ["| 并发 | 耗时 | 吞吐 |", "|---|---|---|"]
            for row in table:
                lines.append("| %d | %.2fs | %.0f 倍实时 |" % (row["workers"], row["wall"], row["realtime"]))
            QMessageBox.information(self, "自动标定结果",
                                    "\n".join(lines) + "\n\n已把并发数设为 %d。" % best)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "自动标定失败", str(exc))
        finally:
            self.btn_calib.setEnabled(True)
            self.btn_calib.setText("重新标定…")

    def collect_spec(self):
        s = spec_from_dict(self.working.dump())
        s.speed = round(float(self.sp_speed.value()), 3)
        s.engine = "rubberband" if self.cb_engine.currentIndex() == 1 else "atempo"
        s.lufs = float(self.sp_lufs.value())
        s.tp = float(self.sp_tp.value())
        s.compress = self.chk_comp.isChecked()
        s.comp_threshold = float(self.sp_thr.value())
        s.comp_ratio = float(self.sp_ratio.value())
        s.verify = self.chk_verify.isChecked()
        s.fmt = self.cb_fmt.currentText()
        s.bitrate = int(self.sp_br.value())
        s.sample_rate = int(self.cb_rate.currentText())
        s.channels = ["mono", "stereo", "left"][self.cb_ch.currentIndex()]
        s.naming = ["name", "params", "template"][self.cb_naming.currentIndex()]
        s.template = self.ed_tpl.text().strip() or engine.Spec().template
        s.tp_margin = float(self.sp_margin.value())
        s.uw_enhance = self.chk_uw.isChecked()
        s.uw_hp = float(self.sp_uw_hp.value())
        s.uw_eq_f = float(self.sp_uw_eqf.value())
        s.uw_eq_g = float(self.sp_uw_eqg.value())
        return s

    def _finish(self, action):
        self.result_action = action
        self.accept()


class PresetDialog(QDialog):
    def __init__(self, parent, presets, current):
        super().__init__(parent)
        self.setWindowTitle("管理预设")
        self.setMinimumWidth(560)
        self.setModal(True)
        self.presets = presets
        self.list = QListWidget()
        self._refresh()
        row = QHBoxLayout()
        for label in ("新建（用当前参数）", "复制", "重命名", "删除", "改备注…"):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, name=label: self._act(name))
            row.addWidget(b)
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(self.list)
        lay.addLayout(row)
        lay.addWidget(close)

    def _refresh(self):
        self.list.clear()
        for name, d in sorted(self.presets.items()):
            spec = spec_from_dict(d.get("spec"))
            note = d.get("note", "")
            QListWidgetItem("%s    [%sx / %s LUFS / %dk %s]%s"
                            % (name, engine.num(spec.speed), engine.num(spec.lufs),
                               spec.bitrate, spec.fmt, ("  — " + note) if note else ""), self.list)

    def _selected_name(self):
        row = self.list.currentRow()
        return sorted(self.presets)[row] if row >= 0 else None

    def _act(self, label):
        name = self._selected_name()
        parent = self.parent()
        if label.startswith("新建"):
            new, ok = QInputDialog.getText(self, "新建预设", "名称：", text="新预设")
            if ok and new.strip():
                self.presets[new.strip()] = {"note": "", "spec": parent.spec.dump()}
                save_preset(new.strip(), self.presets[new.strip()])
                self._refresh()
        elif label == "复制" and name:
            new, ok = QInputDialog.getText(self, "复制预设", "新名称：", text=name + " 副本")
            if ok and new.strip():
                self.presets[new.strip()] = json.loads(json.dumps(self.presets[name]))
                save_preset(new.strip(), self.presets[new.strip()])
                self._refresh()
        elif label == "重命名" and name:
            new, ok = QInputDialog.getText(self, "重命名", "新名称：", text=name)
            if ok and new.strip() and new.strip() != name:
                new = new.strip()
                self.presets[new] = self.presets.pop(name)
                delete_preset(name)
                save_preset(new, self.presets[new])
                self._refresh()
        elif label == "删除" and name:
            if QMessageBox.question(self, "删除预设", "确定删除「%s」？" % name) == QMessageBox.StandardButton.Yes:
                self.presets.pop(name, None)
                delete_preset(name)
                self._refresh()
        elif label.startswith("改备注") and name:
            note, ok = QInputDialog.getText(self, "预设备注", "适用场景备注：",
                                            text=self.presets[name].get("note", ""))
            if ok:
                self.presets[name]["note"] = note
                save_preset(name, self.presets[name])
                self._refresh()


class ConflictDialog(QDialog):
    def __init__(self, parent, items):
        super().__init__(parent)
        self.setWindowTitle("目标文件已存在")
        self.setMinimumWidth(680)
        self.setModal(True)
        self.choice = "skip"
        head = QLabel("有 %d 个文件的目标位置已经存在：" % len(items))
        lst = QListWidget()
        for src, dst in items[:200]:
            QListWidgetItem("%s\n     → %s" % (Path(src).name, dst), lst)
        note = QLabel("覆盖/改名只发生在输出目录，源文件永远不动。想保留旧成品的话，点「先停下」，"
                      "去输出目录把旧文件移走，再点开始。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#8b949e;font-size:12px;")
        self.r_skip = QRadioButton("跳过这几个文件（其余照常处理）")
        self.r_over = QRadioButton("覆盖它们")
        self.r_rename = QRadioButton("自动改名（如 第01章-2.mp3）")
        self.r_skip.setChecked(True)
        g = QButtonGroup(self)
        for r in (self.r_skip, self.r_over, self.r_rename):
            g.addButton(r)
        self.chk_remember = QCheckBox("本批次不再询问")
        b_ok = QPushButton("继续")
        b_ok.setStyleSheet(PRIMARY_STYLE)
        b_ok.clicked.connect(self.accept)
        b_cancel = QPushButton("先停下，我去移走旧文件")
        b_cancel.clicked.connect(self.reject)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(b_cancel)
        foot.addWidget(b_ok)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(lst)
        lay.addWidget(self.r_skip)
        lay.addWidget(self.r_over)
        lay.addWidget(self.r_rename)
        lay.addWidget(self.chk_remember)
        lay.addWidget(note)
        lay.addLayout(foot)


# ---------------------------------------------------------------- 输入输出设置
class InputOutputDialog(QDialog):
    """三个按钮：打开（文件）/ 打开文件夹（递归）/ 保存到（输出目录）。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.main = parent
        self.setWindowTitle("输入输出设置")
        self.setMinimumWidth(680)
        self.setModal(True)
        self._syncing = False

        head = QLabel("<b>输入</b>：加入列表的文件会按当前参数处理；"
                      "列表里放什么就处理什么，不会偷偷扫描磁盘。")
        head.setWordWrap(True)
        self.lb_input = QLabel("")
        self.lb_input.setStyleSheet("color:#5b6470;font-size:12.5px;")
        b_open = QPushButton("打开…")
        b_open.setToolTip("多选音频文件加入列表")
        b_open.clicked.connect(self._open_files)
        b_dir = QPushButton("打开文件夹…")
        b_dir.setToolTip("选一个文件夹，递归加入其中所有音频")
        b_dir.clicked.connect(self._open_dir)
        inrow = QHBoxLayout()
        inrow.addWidget(b_open)
        inrow.addWidget(b_dir)
        inrow.addWidget(self.lb_input, 1)

        out_head = QLabel("<b>输出</b>：成品写到这里。建议放本机硬盘；源文件永远不动。")
        out_head.setWordWrap(True)
        self.ed_out = QLineEdit(self.main.ed_out.text())
        self.ed_out.setPlaceholderText("D:\\有声书成品")
        self.ed_out.setStyleSheet("font-family:Consolas,monospace;")
        self.ed_out.textChanged.connect(self._out_changed)
        self.main.ed_out.textChanged.connect(self._from_main)
        b_save = QPushButton("保存到…")
        b_save.clicked.connect(self._pick_out)
        outrow = QHBoxLayout()
        outrow.addWidget(self.ed_out, 1)
        outrow.addWidget(b_save)

        note = QLabel("这里的改动会立即同步到主窗口；主窗口改输出目录，这里也会跟着变。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#8b949e;font-size:12px;")

        close = QPushButton("完成")
        close.setStyleSheet(PRIMARY_STYLE)
        close.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addWidget(note, 1)
        foot.addWidget(close)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(head)
        lay.addLayout(inrow)
        lay.addSpacing(8)
        lay.addWidget(out_head)
        lay.addLayout(outrow)
        lay.addLayout(foot)
        self._refresh()

    def _refresh(self):
        n = len(self.main.tasks)
        dur = sum((t.get("dur") or 0) for t in self.main.tasks)
        size = sum((t.get("size") or 0) for t in self.main.tasks)
        txt = "已加入 %d 个文件" % n
        if size:
            txt += " · 源大小 %s" % fmt_size(size)
        if dur:
            txt += " · 总时长 %s" % fmt_hms(dur)
        self.lb_input.setText(txt)

    def _open_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "打开音频文件", self.main.cfg.get("last_dir", ""),
            "音频 (*.mp3 *.m4a *.m4b *.aac *.flac *.wav *.ogg *.opus *.wma *.aif *.aiff *.ape *.mp4);;全部 (*.*)")
        if files:
            self.main.cfg["last_dir"] = os.path.dirname(files[0])
            self.main._add_from_paths([Path(f) for f in files])
        self._refresh()

    def _open_dir(self):
        d = QFileDialog.getExistingDirectory(self, "打开文件夹", self.main.cfg.get("last_dir", ""))
        if d:
            self.main.cfg["last_dir"] = d
            self.main._add_from_dir(d)
        self._refresh()

    def _pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "保存到", self.main.ed_out.text() or "")
        if d:
            self.main.ed_out.setText(d)
            self.ed_out.setText(d)
        self._refresh()

    def _out_changed(self, text):
        if self._syncing:
            return
        self._syncing = True
        self.main.ed_out.setText(text)
        self._syncing = False

    def _from_main(self, text):
        if self._syncing or self.ed_out.text() == text:
            return
        self._syncing = True
        self.ed_out.setText(text)
        self._syncing = False

    def accept(self):
        self.main._update_counts()
        self.main._sync_start_enabled()
        super().accept()


# ---------------------------------------------------------------- 赞助
def sponsor_pixmap(size=150):
    """有远程赞助码就拼成一张双码图；否则用内置图。"""
    a = sponsor_image("alipay")
    w = sponsor_image("wechat")
    cached = (Path(a) != BUILTIN_SPONSOR_IMG and Path(w) != BUILTIN_SPONSOR_IMG)
    if cached:
        pix = QPixmap(262, 132)
        pix.fill(Qt.GlobalColor.white)
        p = QPainter(pix)
        for i, path in enumerate((a, w)):
            im = QPixmap(path).scaled(122, 122, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(6 + i * 128, 5, im)
        p.end()
        return pix
    return QPixmap(str(BUILTIN_SPONSOR_IMG)).scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation)


class SponsorDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("赞助泳听")
        self.setMinimumWidth(460)
        title = QLabel("<b style='font-size:17px'>赞助泳听</b>")
        text = QLabel(
            "泳听是免费、开源、无广告的小工具。<br>"
            "如果它帮你省下了调音量的时间，欢迎扫码赞助，请作者喝杯水。<br><br>"
            "<span style='color:#5b6470;font-size:12px'>赞助完全自愿，不影响任何功能。</span>")
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        img = QLabel()
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img.setPixmap(sponsor_pixmap(260))
        has_cache = (Path(sponsor_image("alipay")) != BUILTIN_SPONSOR_IMG)
        tip = QLabel("" if has_cache else
                     "赞助码尚未配置。当前显示的是内置说明图；作者上传后会通过 sponsor.json 自动更新。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#8b949e;font-size:12px;")
        b_weibo = QPushButton("微博联系作者")
        b_weibo.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(APP_WEIBO)))
        b_close = QPushButton("关闭")
        b_close.setStyleSheet(PRIMARY_STYLE)
        b_close.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addWidget(b_weibo)
        foot.addStretch(1)
        foot.addWidget(b_close)
        lay = QVBoxLayout(self)
        lay.addWidget(title)
        lay.addWidget(text)
        lay.addWidget(img)
        lay.addWidget(tip)
        lay.addLayout(foot)


class SponsorBar(QFrame):
    """右侧常驻（A）或底部常驻（B）的赞助栏；右键可切换位置。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.main = parent
        self.mode = "A"
        self.setObjectName("sponsorBar")
        self.setStyleSheet(
            "#sponsorBar{background:#fbfdff;border:1px solid #e3e9f0;border-radius:10px;}")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.box = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self.box.setContentsMargins(10, 10, 10, 10)
        self.box.setSpacing(6)
        self.lb_title = QLabel("赞助泳听")
        self.lb_title.setStyleSheet("color:#0f6cbd;font-weight:700;font-size:13px;")
        self.lb_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lb_img = QLabel()
        self.lb_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lb_note = QLabel("扫码请作者喝杯水")
        self.lb_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lb_note.setWordWrap(True)
        self.lb_note.setStyleSheet("color:#8390a0;font-size:11px;")
        self.btn_more = QPushButton("关于赞助…")
        self.btn_more.setFlat(True)
        self.btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_more.setStyleSheet("QPushButton{border:none;color:#0f6cbd;font-size:11px;}"
                                    "QPushButton:hover{text-decoration:underline;}")
        self.btn_more.clicked.connect(self._open_dialog)
        self.box.addWidget(self.lb_title)
        self.box.addWidget(self.lb_img)
        self.box.addWidget(self.lb_note)
        self.box.addWidget(self.btn_more)
        self.box.addStretch(1)
        self.set_mode("A")

    def set_mode(self, mode):
        self.mode = "B" if str(mode).upper() == "B" else "A"
        if self.mode == "B":
            self.box.setDirection(QBoxLayout.Direction.LeftToRight)
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            self.setMinimumHeight(96)
            self.setMaximumHeight(112)
            self.lb_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.lb_note.setText("扫码请作者喝杯水")
            self.lb_note.setStyleSheet("color:#8390a0;font-size:11px;")
        else:
            self.box.setDirection(QBoxLayout.Direction.TopToBottom)
            self.setMinimumWidth(166)
            self.setMaximumWidth(166)
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.lb_note.setText("扫码请作者\n喝杯水")
        self.refresh()

    def refresh(self):
        pix = sponsor_pixmap(150 if self.mode == "A" else 74)
        self.lb_img.setPixmap(pix)
        self.lb_img.setFixedSize(pix.size())

    def _open_dialog(self):
        SponsorDialog(self.main).exec()

    def _menu(self, pos):
        menu = QMenu(self)
        menu.addAction("赞助栏放右侧（A）", lambda: self.main._set_sponsor_layout("A"))
        menu.addAction("赞助栏放底部（B）", lambda: self.main._set_sponsor_layout("B"))
        menu.addSeparator()
        menu.addAction("关于赞助…", self._open_dialog)
        menu.exec(self.mapToGlobal(pos))


# ---------------------------------------------------------------- 关于
class AboutDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("关于泳听")
        self.setMinimumWidth(560)
        icon = QLabel()
        if Path(APP_ICON).is_file():
            icon.setPixmap(QPixmap(str(APP_ICON)).scaled(
                64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        name = QLabel("<div style='font-size:22px;font-weight:700'>泳听 "
                      "<span style='font-size:14px;color:#8390a0'>v%s</span></div>"
                      "<div style='color:#5b6470;font-size:12.5px'>为游泳爱好者听书准备的工具~</div>"
                      % APP_VER)
        head = QHBoxLayout()
        head.addWidget(icon)
        head.addSpacing(10)
        head.addWidget(name, 1)
        body = QLabel(
            "<table cellspacing='4' style='font-size:13px'>"
            "<tr><td style='color:#8390a0'>作者</td><td>%s</td></tr>"
            "<tr><td style='color:#8390a0'>版本</td><td>%s（构建 %s）</td></tr>"
            "<tr><td style='color:#8390a0'>许可证</td><td>%s</td></tr>"
            "<tr><td style='color:#8390a0'>项目主页</td><td><a href='%s'>%s</a></td></tr>"
            "<tr><td style='color:#8390a0'>源码</td><td><a href='%s'>%s</a></td></tr>"
            "<tr><td style='color:#8390a0'>微博</td><td><a href='%s'>@全唐人狂朝</a>（私信留言）</td></tr>"
            "</table>"
            "<p style='color:#5b6470;font-size:12.5px'>"
            "本项目以 GPL-3.0-or-later 发布。第三方组件：FFmpeg（GPL-3.0-or-later）、"
            "Qt/PySide6（LGPL-3.0）、Python（PSF-2.0）、PyInstaller（GPL-2.0+例外）。</p>"
            % (APP_AUTHOR, APP_VER, BUILD_DATE, APP_LICENSE,
               APP_HOME, APP_HOME.replace("https://", ""),
               APP_SOURCE, APP_SOURCE.replace("https://", ""), APP_WEIBO))
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setOpenExternalLinks(True)
        body.setWordWrap(True)

        b_home = QPushButton("项目主页")
        b_home.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(APP_HOME)))
        b_src = QPushButton("源码")
        b_src.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(APP_SOURCE)))
        b_third = QPushButton("第三方组件")
        b_third.clicked.connect(self._third_party)
        b_sponsor = QPushButton("赞助…")
        b_sponsor.clicked.connect(lambda: SponsorDialog(self).exec())
        b_close = QPushButton("关闭")
        b_close.setStyleSheet(PRIMARY_STYLE)
        b_close.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addWidget(b_home)
        foot.addWidget(b_src)
        foot.addWidget(b_third)
        foot.addWidget(b_sponsor)
        foot.addStretch(1)
        foot.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addWidget(body)
        lay.addLayout(foot)

    def _third_party(self):
        p = resource_path("THIRD-PARTY-NOTICES.md")
        try:
            txt = p.read_text(encoding="utf-8")
        except OSError:
            txt = "第三方组件：FFmpeg、Qt/PySide6、Python、PyInstaller。详见发布包内 THIRD-PARTY-NOTICES.md。"
        box = QMessageBox(self)
        box.setWindowTitle("第三方组件与许可")
        box.setText(txt[:3000])
        box.exec()


# ---------------------------------------------------------------- 软件更新
class UpdateDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.main = parent
        self.info = None
        self.worker = None
        self.setWindowTitle("软件更新")
        self.setMinimumWidth(560)
        self.lb_now = QLabel("当前版本：<b>v%s</b>（构建 %s）" % (APP_VER, BUILD_DATE))
        self.lb_status = QLabel("正在检查…")
        self.lb_status.setStyleSheet("color:#5b6470;font-size:12.5px;")
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(120)
        self.notes.setPlaceholderText("新版本说明会显示在这里。")
        self.chk_auto = QCheckBox("每天自动检查一次（只读静态 JSON，不上报任何信息）")
        self.chk_auto.setChecked(bool(self.main.cfg.get("check_updates", True)))
        self.chk_auto.toggled.connect(self._toggle_auto)
        self.btn_check = QPushButton("立即检查")
        self.btn_check.clicked.connect(lambda: self._check(True))
        self.btn_page = QPushButton("打开发布页")
        self.btn_page.clicked.connect(self._open_page)
        self.btn_page.setEnabled(False)
        b_close = QPushButton("关闭")
        b_close.setStyleSheet(PRIMARY_STYLE)
        b_close.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addWidget(self.btn_check)
        foot.addWidget(self.btn_page)
        foot.addStretch(1)
        foot.addWidget(b_close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.lb_now)
        lay.addWidget(self.lb_status)
        lay.addWidget(self.notes)
        lay.addWidget(self.chk_auto)
        lay.addLayout(foot)
        QTimer.singleShot(100, lambda: self._check(False))

    def _toggle_auto(self, on):
        self.main.cfg["check_updates"] = bool(on)
        save_config(self.main.cfg)

    def _check(self, manual):
        if self.worker and self.worker.isRunning():
            return
        self.btn_check.setEnabled(False)
        self.lb_status.setText("正在检查…" if manual else "正在后台检查…")
        self.worker = UpdateWorker(self)
        self.worker.done.connect(self._done)
        self.worker.start()

    def _done(self, info):
        self.btn_check.setEnabled(True)
        if not info:
            self.lb_status.setText("检查失败：网络不通或被拦截。可点「打开发布页」手动查看。")
            return
        self.info = info
        self.main.cfg["last_update_check"] = int(time.time())
        save_config(self.main.cfg)
        newer = ver_key(info.get("version")) > ver_key(APP_VER)
        if newer:
            self.lb_status.setText(
                "发现新版本 <b style='color:#0f6cbd'>v%s</b>（当前 v%s）"
                % (info.get("version"), APP_VER))
            self.notes.setPlainText(str(info.get("notes") or "（该版本没有填写说明）"))
            self.btn_page.setEnabled(True)
        else:
            self.lb_status.setText("已是最新版本（v%s）。" % APP_VER)
            self.notes.setPlainText(str(info.get("notes") or ""))

    def _open_page(self):
        url = (self.info or {}).get("url") or (APP_HOME + "/releases/latest")
        QDesktopServices.openUrl(QUrl(url))

    def closeEvent(self, ev):
        self._stop_worker()
        super().closeEvent(ev)

    def _stop_worker(self):
        th = self.worker
        if th and th.isRunning():
            if not th.wait(3000):
                th.terminate()
                th.wait(1000)


# ---------------------------------------------------------------- 主窗口
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("%s v%s" % (APP_NAME, APP_VER))
        self.resize(1180, 760)
        self.cfg = load_config()
        self.spec = spec_from_dict(self.cfg.get("spec"))
        self.presets = load_presets()
        self.tasks = []
        self.worker = None
        self.prober = None
        self.hw = hardware.detect_hw()
        self.workers_value = int(self.cfg.get("workers", 0)) or hardware.suggest_workers(self.hw)
        self._pending_start = False
        self._conflict_choice = None
        self._remember = False
        self._updating = False
        self._checked_list = []
        self.t0 = None
        self._probe_total = 0
        self._probe_done = 0
        self._update_worker = None
        self._sponsor_worker = None
        self.sponsor_mode = str(self.cfg.get("sponsor_layout", SPONSOR_LAYOUT)).upper()
        self._build()
        self._restore()
        QTimer.singleShot(4000, self._maybe_check_update)
        QTimer.singleShot(5000, self._refresh_sponsor)

    # -------- 界面
    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        self.root_grid = QGridLayout(central)
        self.root_grid.setContentsMargins(0, 0, 0, 0)
        self.root_grid.setSpacing(0)
        self.root_grid.setColumnStretch(0, 1)
        left = QWidget()
        self.root_grid.addWidget(left, 0, 0)
        lay = QVBoxLayout(left)
        lay.setContentsMargins(14, 10, 14, 8)
        lay.setSpacing(8)

        row = QHBoxLayout()
        row.addWidget(QLabel("预设"))
        self.cb_preset = QComboBox()
        self.cb_preset.setMinimumWidth(300)
        self.cb_preset.currentIndexChanged.connect(self._on_preset)
        row.addWidget(self.cb_preset)
        row.addWidget(tip("打开软件时默认载入「上次使用」，也就是上次点开始时的参数。预设只是参考值，改完不会自动覆盖。"))
        self.btn_settings = QPushButton("设置 ▾")
        menu = QMenu(self.btn_settings)
        menu.addAction("输入输出设置…", self._open_io_settings)
        menu.addAction("自定义参数设置…", self._open_settings)
        menu.addAction("预设管理…", self._manage_presets)
        menu.addSeparator()
        menu.addAction("软件更新…", self._open_update)
        menu.addAction("关于泳听…", self._open_about)
        self.btn_settings.setMenu(menu)
        row.addWidget(self.btn_settings)
        row.addStretch(1)
        self.lb_last = QLabel("")
        self.lb_last.setStyleSheet("color:#8b949e;font-size:12px;")
        row.addWidget(self.lb_last)
        lay.addLayout(row)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color:#eef1f4;")
        lay.addWidget(line)

        row = QHBoxLayout()
        k = QLabel("输出到")
        k.setFixedWidth(52)
        k.setStyleSheet("color:#5b6470;")
        row.addWidget(k)
        self.ed_out = QLineEdit()
        self.ed_out.setPlaceholderText("D:\\有声书成品")
        self.ed_out.setStyleSheet("font-family:Consolas,monospace;background:#fbfcfd;")
        row.addWidget(self.ed_out, 1)
        b = QPushButton("浏览…")
        b.clicked.connect(self._pick_out)
        row.addWidget(b)
        row.addWidget(QLabel("输出结构"))
        self.cb_structure = QComboBox()
        self.cb_structure.addItem("每个来源加一层（书名/章节）", "rootname")
        self.cb_structure.addItem("保留来源内相对路径", "relpath")
        self.cb_structure.addItem("全部平铺到输出根", "flat")
        row.addWidget(self.cb_structure)
        row.addWidget(tip("每个来源加一层：拖入「三体」文件夹，成品是 输出\\三体\\第01章.mp3；再拖「球状闪电」不会撞名。\n"
                          "保留相对路径：不加书名那一层。\n全部平铺：所有成品直接放输出目录。\n\n"
                          "鼠标停在列表任意一行上，能看到它最终落在哪个路径。"))
        lay.addLayout(row)

        self.btn_param = QPushButton("")
        self.btn_param.setStyleSheet(PARAM_STYLE)
        self.btn_param.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_param.clicked.connect(self._open_settings)
        lay.addWidget(self.btn_param)
        self._refresh_param_text()

        row = QHBoxLayout()
        for text, slot in (("＋ 添加文件", self._add_files), ("＋ 添加文件夹", self._add_dir),
                           ("移除", self._remove_selected), ("清空", self._clear)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        self.b_probe = QPushButton("预读文件")
        self.b_probe.clicked.connect(lambda: self._probe(False))
        row.addWidget(self.b_probe)
        self.b_audition = QPushButton("试听对比")
        self.b_audition.clicked.connect(self._audition)
        self.b_audition.setToolTip("用第一个文件的前 3 分钟生成三档响度样本，戴耳机听一遍再定参数")
        row.addWidget(self.b_audition)
        row.addStretch(1)
        self.b_start = QPushButton("▶  开始处理")
        self.b_start.setStyleSheet(PRIMARY_STYLE)
        self.b_start.clicked.connect(self._start)
        self.b_start.setEnabled(False)
        row.addWidget(self.b_start)
        self.b_stop = QPushButton("停止")
        self.b_stop.setEnabled(False)
        self.b_stop.clicked.connect(self._stop)
        row.addWidget(self.b_stop)
        lay.addLayout(row)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["", "文件名", "状态", "时长（原 → 处理后）",
                                              "响度（原 → 成品）", "倍速"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.itemChanged.connect(self._on_item_changed)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c, wd in ((0, 34), (2, 130), (3, 175), (4, 195), (5, 92)):
            self.table.setColumnWidth(c, wd)
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        self.chk_all = QCheckBox(self.table.horizontalHeader())
        self.chk_all.setTristate(True)
        self.chk_all.move(9, 7)
        self.chk_all.resize(18, 18)
        self.chk_all.setToolTip("全选 / 全不选（只影响本次是否处理）")
        self.chk_all.stateChanged.connect(self._toggle_all)
        lay.addWidget(self.table, 1)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        self.log.setVisible(False)
        self.log.setStyleSheet("font-family:Consolas,monospace;font-size:12px;background:#fbfcfd;")
        lay.addWidget(self.log)

        bottom = QHBoxLayout()
        self.pb_total = QProgressBar()
        self.pb_total.setMaximumWidth(190)
        bottom.addWidget(self.pb_total)
        self.lb_stat = QLabel("共 0 项 · 已勾选 0 项")
        self.lb_stat.setStyleSheet("color:#5b6470;font-size:12px;")
        bottom.addWidget(self.lb_stat, 1)
        self.b_outdir = QPushButton("打开输出目录")
        self.b_outdir.setEnabled(False)
        self.b_outdir.clicked.connect(self._open_outdir)
        bottom.addWidget(self.b_outdir)
        b = QPushButton("日志")
        b.clicked.connect(lambda: self.log.setVisible(not self.log.isVisible()))
        bottom.addWidget(b)
        b = QPushButton("帮助")
        b.clicked.connect(self._help)
        bottom.addWidget(b)
        lb_me = QLabel("<a href='%s' style='color:#0f6cbd;text-decoration:none'>@我</a>" % APP_WEIBO)
        lb_me.setToolTip("在微博上找作者：@全唐人狂朝")
        lb_me.setTextFormat(Qt.TextFormat.RichText)
        lb_me.setOpenExternalLinks(True)
        lb_me.setStyleSheet("font-size:12.5px;padding:0 6px;")
        bottom.addWidget(lb_me)
        lay.addLayout(bottom)

        self.sponsor = SponsorBar(self)
        self._apply_sponsor_layout(self.sponsor_mode)
        self._make_shortcuts()
        self.setAcceptDrops(True)

    def _apply_sponsor_layout(self, mode):
        mode = "B" if str(mode).upper() == "B" else "A"
        self.sponsor_mode = mode
        self.root_grid.removeWidget(self.sponsor)
        self.sponsor.set_mode(mode)
        if mode == "B":
            self.root_grid.addWidget(self.sponsor, 1, 0)
            self.root_grid.setRowStretch(1, 0)
            self.root_grid.setRowStretch(0, 1)
        else:
            self.root_grid.addWidget(self.sponsor, 0, 1)
            self.root_grid.setColumnStretch(1, 0)
            self.root_grid.setRowStretch(0, 1)
        self.sponsor.setVisible(True)

    def _set_sponsor_layout(self, mode):
        self.cfg["sponsor_layout"] = "B" if str(mode).upper() == "B" else "A"
        save_config(self.cfg)
        self._apply_sponsor_layout(self.cfg["sponsor_layout"])
        QTimer.singleShot(1100, self._refresh_sponsor)

    def _refresh_sponsor(self):
        if self._sponsor_worker and self._sponsor_worker.isRunning():
            return
        self._sponsor_worker = SponsorWorker(self)
        self._sponsor_worker.done.connect(self._on_sponsor_done)
        self._sponsor_worker.start()

    def _on_sponsor_done(self, changed):
        if changed:
            self.sponsor.refresh()

    # -------- 软件更新
    def _maybe_check_update(self):
        if not self.cfg.get("check_updates", True):
            return
        last = int(self.cfg.get("last_update_check", 0) or 0)
        if time.time() - last < 86400:
            return
        if self._update_worker and self._update_worker.isRunning():
            return
        self._update_worker = UpdateWorker(self)
        self._update_worker.done.connect(self._on_update_found)
        self._update_worker.start()

    def _on_update_found(self, info):
        self.cfg["last_update_check"] = int(time.time())
        save_config(self.cfg)
        if not info:
            return                      # 自动检查失败：静默
        if ver_key(info.get("version")) <= ver_key(APP_VER):
            return
        ver = info.get("version")
        box = QMessageBox(self)
        box.setWindowTitle("发现新版本")
        box.setText("泳听 v%s 已经发布了，当前版本 v%s。\n\n%s"
                    % (ver, APP_VER, str(info.get("notes") or "")[:500]))
        b_dl = box.addButton("打开发布页", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("稍后", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is b_dl:
            QDesktopServices.openUrl(QUrl(info.get("url") or (APP_HOME + "/releases/latest")))

    def _open_io_settings(self):
        InputOutputDialog(self).exec()

    def _open_update(self):
        UpdateDialog(self).exec()

    def _open_about(self):
        AboutDialog(self).exec()

    def _make_shortcuts(self):
        def sc(key, slot, parent=None):
            s = QShortcut(QKeySequence(key), parent or self)
            s.activated.connect(slot)
        sc(QKeySequence.StandardKey.Open, self._add_files)
        sc("Ctrl+Shift+O", self._add_dir)
        sc(QKeySequence.StandardKey.SelectAll, self.table.selectAll, self.table)
        sc(QKeySequence.StandardKey.Delete, self._remove_selected, self.table)
        sc(Qt.Key.Key_Space, self._toggle_selected_checked, self.table)
        sc(Qt.Key.Key_F5, lambda: self._probe(False))
        sc("Ctrl+Return", self._start)
        sc("Ctrl+Enter", self._start)
        sc(Qt.Key.Key_Escape, self._stop)
        sc("Ctrl+,", self._open_settings)
        sc(Qt.Key.Key_F1, self._help)
        sc(QKeySequence.StandardKey.Save, self._save_tasklist)

    # -------- 配置
    def _refresh_param_text(self):
        s = self.spec
        ch = {"mono": "单声道", "stereo": "立体声", "left": "取左声道"}[s.channels]
        naming = {"name": "源文件名", "params": "源文件名 + 参数", "template": "自定义模板"}[s.naming]
        self.btn_param.setText(
            "当前参数    %sx 倍速 · 目标 %s LUFS / 真峰值 %s dBTP · %s %dk %s %d Hz · 文件名：%s · 回检：%s%s        （点此调整）"
            % (engine.num(s.speed), engine.num(s.lufs), engine.num(s.tp), s.fmt, s.bitrate, ch,
               s.sample_rate, naming, "开" if s.verify else "关",
               " · 水下增强" if s.uw_enhance else ""))

    def _restore(self):
        self.cb_preset.blockSignals(True)
        self.cb_preset.addItem("上次使用")
        for name in sorted(self.presets):
            self.cb_preset.addItem(name)
        self.cb_preset.blockSignals(False)
        self.cb_preset.setCurrentIndex(0)
        self.ed_out.setText(self.cfg.get("out", ""))
        idx = self.cb_structure.findData(self.cfg.get("structure", "rootname"))
        self.cb_structure.setCurrentIndex(max(0, idx))
        if self.cfg.get("last_used"):
            self.lb_last.setText("上次使用：" + self.cfg["last_used"])
        self._sync_start_enabled()

    def _on_preset(self, idx):
        if idx <= 0:
            return
        d = self.presets.get(self.cb_preset.currentText())
        if d:
            self.spec = spec_from_dict(d.get("spec"))
            self._refresh_param_text()
            self._refresh_all_rows()

    def _manage_presets(self):
        PresetDialog(self, self.presets, self.cb_preset.currentText()).exec()
        self.presets = load_presets()
        cur = self.cb_preset.currentText()
        self.cb_preset.blockSignals(True)
        self.cb_preset.clear()
        self.cb_preset.addItem("上次使用")
        for name in sorted(self.presets):
            self.cb_preset.addItem(name)
        self.cb_preset.blockSignals(False)
        i = self.cb_preset.findText(cur)
        self.cb_preset.setCurrentIndex(i if i > 0 else 0)

    def _open_settings(self):
        dlg = SettingsDialog(self, self.spec, self.hw, self.workers_value)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.spec = dlg.collect_spec()
        self.workers_value = dlg.sp_workers.value() or hardware.suggest_workers(self.hw)
        self._refresh_param_text()
        self._refresh_all_rows()
        name = self.cb_preset.currentText()
        if dlg.result_action == "save" and name in self.presets:
            self.presets[name]["spec"] = self.spec.dump()
            save_preset(name, self.presets[name])
            self._say("已保存到预设「%s」" % name)
        elif dlg.result_action == "save_as":
            new, ok = QInputDialog.getText(self, "另存为预设", "名称：", text="我的预设")
            if ok and new.strip():
                new = new.strip()
                self.presets[new] = {"note": "", "spec": self.spec.dump()}
                save_preset(new, self.presets[new])
                self.cb_preset.blockSignals(True)
                self.cb_preset.addItem(new)
                self.cb_preset.blockSignals(False)
                self.cb_preset.setCurrentIndex(self.cb_preset.findText(new))
                self._say("已另存为预设「%s」" % new)

    # -------- 列表
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = [u.toLocalFile() for u in ev.mimeData().urls()]
        for p in paths:
            if os.path.isdir(p):
                self._add_from_dir(p)
            elif os.path.isfile(p):
                self._add_from_paths([Path(p)])

    @staticmethod
    def _probe_out(out):
        """真正写一个临时文件和临时目录，确认输出位置可用；返回错误字符串或 None。"""
        try:
            root = Path(out)
            root.mkdir(parents=True, exist_ok=True)
            f = root / ".write_probe.tmp"
            f.write_bytes(b"probe")
            f.unlink()
            d = root / ".write_probe_dir"
            d.mkdir(exist_ok=True)
            d.rmdir()
            return None
        except OSError as exc:
            return "%s: %s" % (type(exc).__name__, exc)

    def _pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出文件夹", self.ed_out.text() or "")
        if d:
            self.ed_out.setText(d)

    def _add_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "添加文件", self.cfg.get("last_dir", ""),
            "音频 (*.mp3 *.m4a *.m4b *.aac *.flac *.wav *.ogg *.opus *.wma);;全部 (*.*)")
        if files:
            self.cfg["last_dir"] = os.path.dirname(files[0])
            self._add_from_paths([Path(f) for f in files])

    def _add_dir(self):
        d = QFileDialog.getExistingDirectory(self, "添加文件夹", self.cfg.get("last_dir", ""))
        if d:
            self.cfg["last_dir"] = d
            self._add_from_dir(d)

    def _add_from_dir(self, d):
        root = Path(d)
        files = sorted(p for p in root.rglob("*")
                       if p.is_file() and p.suffix.lower() in engine.AUDIO_EXT
                       and not p.name.startswith("."))
        if not files:
            self._say("这个文件夹里没有音频文件")
            return
        self._add_from_paths(files, root=root)

    def _add_from_paths(self, paths, root=None):
        existing = {os.path.normcase(t["path"]) for t in self.tasks}
        added = []
        for p in paths:
            key = os.path.normcase(str(p.resolve()))
            if key in existing:
                continue
            existing.add(key)
            t = {"path": str(p), "root": str(root or p.parent), "name": p.name,
                 "size": p.stat().st_size if p.exists() else 0,
                 "dur": None, "dur_out": None, "lufs_in": None, "lufs_out": None,
                 "err": None, "status": STATUS_WAIT}
            self.tasks.append(t)
            added.append(t)
        for t in added:
            self._append_row(t)
        if added:
            self._say("已添加 %d 个文件" % len(added))
        self._update_counts()
        self._sync_start_enabled()

    def _append_row(self, t):
        r = self.table.rowCount()
        self._updating = True
        self.table.insertRow(r)
        chk = QTableWidgetItem()
        chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        chk.setCheckState(Qt.CheckState.Checked)
        self.table.setItem(r, 0, chk)
        t["chk"] = chk
        nm = QTableWidgetItem(t["name"])
        nm.setToolTip(t["path"] + "\n\n输出：" + self._preview_target(t))
        self.table.setItem(r, 1, nm)
        t["item"] = nm
        st = QTableWidgetItem(STATUS_WAIT)
        self.table.setItem(r, 2, st)
        t["status_item"] = st
        du = QTableWidgetItem("— → —")
        self.table.setItem(r, 3, du)
        t["dur_item"] = du
        lu = QTableWidgetItem("— → —")
        self.table.setItem(r, 4, lu)
        t["lufs_item"] = lu
        sp = QDoubleSpinBox()
        sp.setRange(0.5, 3.0)
        sp.setSingleStep(0.05)
        sp.setDecimals(2)
        sp.setValue(float(self.spec.speed))
        sp.setToolTip("只改这一行的倍速")
        sp.valueChanged.connect(lambda _v, item=t: self._refresh_row(item))
        self.table.setCellWidget(r, 5, sp)
        t["spin"] = sp
        self._updating = False

    def _load_demo(self):
        """仅用于截图/演示：塞几行假数据，不读盘、不处理。"""
        base = Path(r"D:\有声书\三体")
        self.ed_out.setText(r"D:\有声书成品")
        rows = [
            ("第01章 科学边界.mp3", 1934, -21.3, -13.4, "✔ 完成", 1.8),
            ("第02章 射手与农场主.mp3", 1685, -19.8, -13.1, "✔ 完成", 1.8),
            ("第03章 乱纪元.mp3", 2512, -23.1, -13.5, "✔ 完成", 1.8),
            ("第04章 智子.mp3", 2200, -20.4, None, "⏳ 处理中 62%", 1.8),
            ("第05章 三体游戏.m4a", 2650, -22.0, None, "· 待处理", 1.8),
        ]
        for name, dur, li, lo, status, speed in rows:
            t = {"path": str(base / name), "root": str(base), "name": name,
                 "size": 18 * 1024 * 1024, "dur": dur,
                 "dur_out": round(dur / speed, 1) if lo is not None else None,
                 "lufs_in": li, "lufs_out": lo,
                 "err": round(lo - self.spec.lufs, 1) if lo is not None else None,
                 "status": status}
            self.tasks.append(t)
            self._append_row(t)
            t["spin"].setValue(speed)
            t["status_item"].setText(status)
            self._refresh_row(t)
        self._update_counts()
        self._sync_start_enabled()
        self.pb_total.setValue(62)
        self.lb_stat.setText("共 5 项 · 已勾选 5 项 · 成品约 1:05:12")

    def _on_item_changed(self, item):
        if self._updating or item.column() != 0:
            return
        t = self.tasks[item.row()]
        checked = t["chk"].checkState() == Qt.CheckState.Checked
        if not checked and t["status"] in (STATUS_WAIT, STATUS_UNCHECKED):
            t["status"] = STATUS_UNCHECKED
        elif checked and t["status"] == STATUS_UNCHECKED:
            t["status"] = STATUS_WAIT
        t["status_item"].setText(t["status"])
        self._refresh_row(t)
        self._update_counts()
        self._sync_start_enabled()

    def _toggle_selected_checked(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        for r in rows:
            it = self.table.item(r, 0)
            it.setCheckState(Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked
                             else Qt.CheckState.Checked)

    def _toggle_all(self, state):
        if self._updating:
            return
        target = (Qt.CheckState.Unchecked if self.chk_all.checkState() == Qt.CheckState.Unchecked
                  else Qt.CheckState.Checked)
        self._updating = True
        for t in self.tasks:
            t["chk"].setCheckState(target)
        self._updating = False
        for t in self.tasks:
            checked = t["chk"].checkState() == Qt.CheckState.Checked
            if not checked and t["status"] in (STATUS_WAIT, STATUS_UNCHECKED):
                t["status"] = STATUS_UNCHECKED
            elif checked and t["status"] == STATUS_UNCHECKED:
                t["status"] = STATUS_WAIT
            t["status_item"].setText(t["status"])
            self._refresh_row(t)
        self._update_counts()
        self._sync_start_enabled()

    def _update_header_check(self):
        if not self.tasks:
            return
        n = sum(1 for t in self.tasks if t["chk"].checkState() == Qt.CheckState.Checked)
        self._updating = True
        self.chk_all.setCheckState(Qt.CheckState.Unchecked if n == 0 else
                                   Qt.CheckState.Checked if n == len(self.tasks) else
                                   Qt.CheckState.PartiallyChecked)
        self._updating = False

    def _remove_selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        for r in rows:
            self.table.removeRow(r)
            if 0 <= r < len(self.tasks):
                self.tasks.pop(r)
        self._update_counts()
        self._sync_start_enabled()

    def _clear(self):
        self.table.setRowCount(0)
        self.tasks = []
        self._update_counts()
        self._sync_start_enabled()

    def _context_menu(self, pos):
        idx = self.table.indexAt(pos)
        menu = QMenu(self)
        menu.addAction("添加文件…", self._add_files)
        menu.addAction("添加文件夹…", self._add_dir)
        menu.addSeparator()
        if idx.isValid():
            self.table.selectRow(idx.row())
            menu.addAction("从列表移除（不删文件）", self._remove_selected)
            menu.addAction("在资源管理器中显示", lambda: self._reveal(idx.row()))
            menu.addAction("单独设置这一行的倍速…", lambda: self._edit_speed(idx.row()))
            menu.addSeparator()
        menu.addAction("预读文件信息", lambda: self._probe(False))
        menu.addAction("全选", self.table.selectAll)
        menu.addAction("清空列表", self._clear)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _reveal(self, row):
        if 0 <= row < len(self.tasks):
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.tasks[row]["path"])))

    def _edit_speed(self, row):
        t = self.tasks[row]
        v, ok = QInputDialog.getDouble(self, "单独设置倍速", t["name"], t["spin"].value(), 0.5, 3.0, 2)
        if ok:
            t["spin"].setValue(v)

    # -------- 行渲染
    def _checked(self, t):
        return t["chk"].checkState() == Qt.CheckState.Checked

    def _refresh_row(self, t):
        dur = t["dur"]
        speed = t["spin"].value() if t["spin"] else self.spec.speed
        if not dur:
            self._set_dur(t, "— → —", False)
        elif t["dur_out"]:
            self._set_dur(t, "%s → %s" % (fmt_hms(dur), fmt_hms(t["dur_out"])), False)
        else:
            self._set_dur(t, "%s → ≈%s" % (fmt_hms(dur), fmt_hms(dur / speed if speed else dur)), True)
        li, lo = t["lufs_in"], t["lufs_out"]
        if li is None:
            self._set_lufs(t, "— → —")
        elif lo is None:
            self._set_lufs(t, "%.1f → —" % li)
        else:
            e = t["err"] if t.get("err") is not None else lo - self.spec.lufs
            self._set_lufs(t, "%.1f → %.1f (%+.1f)" % (li, lo, e), abs(e) > 0.5)
        if not self._checked(t):
            for key in ("item", "dur_item", "lufs_item"):
                it = t.get(key)
                if it:
                    it.setForeground(Qt.GlobalColor.gray)
        else:
            t["item"].setForeground(Qt.GlobalColor.black)

    def _set_dur(self, t, text, estimate):
        it = t["dur_item"]
        it.setText(text)
        f = QFont()
        f.setItalic(estimate)
        it.setFont(f)
        if self._checked(t):
            it.setForeground(Qt.GlobalColor.darkGray if estimate else Qt.GlobalColor.black)

    def _set_lufs(self, t, text, warn=False):
        it = t["lufs_item"]
        it.setText(text)
        if self._checked(t):
            it.setForeground(Qt.GlobalColor.darkYellow if warn else Qt.GlobalColor.black)

    def _refresh_all_rows(self):
        for t in self.tasks:
            if t.get("spin"):
                self._updating = True
                t["spin"].setValue(float(self.spec.speed))
                self._updating = False
            self._refresh_row(t)

    def _update_counts(self):
        n = len(self.tasks)
        c = sum(1 for t in self.tasks if self._checked(t))
        total = sum((t["dur"] or 0) for t in self.tasks if self._checked(t))
        txt = "共 %d 项 · 已勾选 %d 项" % (n, c)
        if total:
            out = sum((t["dur"] or 0) / max(t["spin"].value(), 0.01)
                      for t in self.tasks if self._checked(t))
            txt += " · 成品约 %s" % fmt_hms(out)
        self.lb_stat.setText(txt)
        self._update_header_check()

    def _sync_start_enabled(self):
        busy = bool(self.worker and self.worker.isRunning())
        n = sum(1 for t in self.tasks if self._checked(t))
        self.b_start.setEnabled(n > 0 and not busy)
        self.b_stop.setEnabled(busy)
        self.b_start.setToolTip("" if n else "没有勾选任何文件")

    # -------- 试听对比
    def _audition(self):
        if not self.tasks:
            QMessageBox.information(self, "试听对比", "先往列表里加一个文件。")
            return
        out = self.ed_out.text().strip()
        base = Path(out) if out else Path(self.tasks[0]["path"]).parent
        folder = base / "_试听"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "无法创建试听目录", friendly_error(str(exc)))
            return
        src = self.tasks[0]["path"]
        ffmpeg = engine.find_ffmpeg()
        ffprobe = engine.find_ffprobe(ffmpeg)
        snip = folder / "_样本_前3分钟.mp3"
        variants = [
            ("A_现在_-13LUFS_不压缩",
             dict(lufs=-13.0, tp=-1.0, compress=False, bitrate=64)),
            ("B_更响_-11LUFS_轻压缩",
             dict(lufs=-11.0, tp=-0.8, compress=True, comp_threshold=-18.0,
                  comp_ratio=3.0, comp_attack=5.0, comp_release=150.0, bitrate=96)),
            ("C_最响_-10LUFS_重压",
             dict(lufs=-10.0, tp=-0.5, compress=True, comp_threshold=-20.0,
                  comp_ratio=4.0, comp_attack=3.0, comp_release=120.0, bitrate=96)),
            ("D_更响+水下增强",
             dict(lufs=-11.0, tp=-0.8, compress=True, comp_threshold=-18.0,
                  comp_ratio=3.0, comp_attack=5.0, comp_release=150.0,
                  uw_enhance=True, bitrate=96)),
        ]
        made = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                            "-i", src, "-t", "180", "-c", "copy", str(snip)],
                           capture_output=True, **engine._sp())
            dur = engine.probe_duration(ffprobe, snip) or 180.0
            for label, patch in variants:
                sp = spec_from_dict(self.spec.dump())
                for k, v in patch.items():
                    setattr(sp, k, v)
                sp.verify = False
                dst = folder / (label + ".mp3")
                part = dst.with_name(dst.name + ".part")
                if part.exists():
                    part.unlink()
                m = engine.measure(ffmpeg, snip, sp)
                engine.run_encode(ffmpeg, snip, part, sp, m, dur / max(sp.speed, 0.01))
                os.replace(part, dst)
                made.append(dst.name)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "生成试听样本失败", friendly_error(str(exc)))
        finally:
            QApplication.restoreOverrideCursor()
        if made:
            self._say("已生成 %d 个试听样本 → %s" % (len(made), folder))
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # -------- 预读
    def _probe(self, only_checked):
        if self.prober and self.prober.isRunning():
            self.prober.stop()
            return
        targets = [(i, t) for i, t in enumerate(self.tasks)
                   if (not only_checked or self._checked(t)) and not t["dur"]]
        if not targets:
            if only_checked:
                self._after_probe()
            else:
                self._say("没有需要预读的文件")
            return
        self.b_probe.setEnabled(False)
        self._probe_total, self._probe_done = len(targets), 0
        self._say("预读中：0/%d" % len(targets))
        ffprobe = engine.find_ffprobe(engine.find_ffmpeg())
        self.prober = ProbeWorker(targets, ffprobe)
        self.prober.one.connect(self._on_probed)
        self.prober.finished_ok.connect(self._on_probe_done)
        self.prober.start()

    def _on_probed(self, idx, dur):
        if 0 <= idx < len(self.tasks):
            self.tasks[idx]["dur"] = dur or None
            self._refresh_row(self.tasks[idx])
        self._probe_done += 1
        self._say("预读中：%d/%d" % (self._probe_done, self._probe_total))

    def _on_probe_done(self, ok):
        self.b_probe.setEnabled(True)
        self._update_counts()
        self._say("预读完成" if ok else "预读已取消")
        if self._pending_start:
            self._pending_start = False
            if ok:
                self._after_probe()

    # -------- 开始 / 停止
    def _start(self):
        if self.worker and self.worker.isRunning():
            return
        out = self.ed_out.text().strip()
        checked = [t for t in self.tasks if self._checked(t)]
        if not checked:
            return
        if not out:
            QMessageBox.warning(self, "缺少输出目录", "请先选择输出文件夹。")
            return
        err = self._probe_out(out)
        if err:
            QMessageBox.warning(self, "输出目录不可写",
                                "输出目录：%s\n\n%s" % (out, friendly_error(err)))
            log_line("输出目录不可写：" + err)
            return
        self.spec.structure = self.cb_structure.currentData() or "rootname"
        self.cfg.update({"out": out, "spec": self.spec.dump(),
                         "workers": int(self.workers_value),
                         "structure": self.spec.structure,
                         "last_used": time.strftime("%Y-%m-%d %H:%M"),
                         "last_dir": self.cfg.get("last_dir", ""),
                         "sponsor_layout": self.sponsor_mode})
        save_config(self.cfg)
        self.lb_last.setText("上次使用：" + self.cfg["last_used"])
        self._pending_start = True
        engine.reset_cancel()
        self._probe(True)

    def _after_probe(self):
        out = self.ed_out.text().strip()
        checked = [t for t in self.tasks if self._checked(t)]
        conflicts = []
        for i, t in enumerate(checked, 1):
            target = engine.resolve_output(t["path"], t["root"], out, self.spec, i)
            if Path(target).exists():
                conflicts.append((t["path"], str(target)))
        choice = self._conflict_choice
        if conflicts and choice is None:
            dlg = ConflictDialog(self, conflicts)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                self._say("已取消：目标文件已存在")
                return
            choice = ("skip" if dlg.r_skip.isChecked()
                      else "overwrite" if dlg.r_over.isChecked() else "suffix")
            self._remember = dlg.chk_remember.isChecked()
        self.spec.on_exists = choice or "skip"
        self._conflict_choice = choice if self._remember else None
        self._run(checked, out)

    def _run(self, checked, out):
        overrides, file_list = {}, []
        for t in checked:
            file_list.append((t["path"], t["root"]))
            sp = t["spin"].value()
            if abs(sp - self.spec.speed) > 1e-9:
                overrides[t["path"]] = sp
            t["status"] = STATUS_WAIT
            t["status_item"].setText(STATUS_WAIT)
            t["dur_out"] = None
            t["lufs_in"] = t["lufs_out"] = t["err"] = None
            self._refresh_row(t)
        self._checked_list = checked
        removed = 0
        for t in checked:
            try:
                tgt = engine.resolve_output(t["path"], t["root"], out, self.spec,
                                            checked.index(t) + 1)
                part = Path(str(tgt) + ".part")
                if part.exists():
                    part.unlink()
                    removed += 1
            except OSError:
                pass
        if removed:
            self._say("已清理 %d 个上次残留的临时文件" % removed)
        self.log.setVisible(True)
        self._say("开始：%d 个文件，并发 %d" % (len(file_list), self.workers_value))
        self.t0 = time.time()
        self.pb_total.setValue(0)
        self.worker = BatchWorker(self.spec, out, file_list, overrides, self.workers_value)
        self.worker.file_start.connect(self._file_start)
        self.worker.file_prog.connect(self._file_prog)
        self.worker.file_done.connect(self._file_done)
        self.worker.file_fail.connect(self._file_fail)
        self.worker.log_line.connect(lambda m: self.log.appendPlainText(m))
        self.worker.all_done.connect(self._all_done)
        self.worker.start()
        self._sync_start_enabled()

    def _stop(self):
        if self.worker and self.worker.isRunning():
            engine.request_cancel()
            self._say("停止中：正在终止 ffmpeg…")
        elif self.prober and self.prober.isRunning():
            self.prober.stop()
            self._say("预读已取消")

    def _task_at(self, idx):
        if 0 <= idx < len(self._checked_list):
            return self._checked_list[idx]
        return None

    def _file_start(self, idx):
        t = self._task_at(idx)
        if t:
            t["status"] = "⏳ 处理中"
            t["status_item"].setText(t["status"])
            self.table.scrollToItem(t["item"])

    def _file_prog(self, idx, frac):
        t = self._task_at(idx)
        if not t:
            return
        t["status"] = "⏳ 处理中 %d%%" % int(frac * 100)
        t["status_item"].setText(t["status"])
        done = sum(1 for x in self._checked_list if x["status"].startswith("✔"))
        self.pb_total.setValue(int(100 * (done + frac) / max(1, len(self._checked_list))))

    def _file_done(self, idx, res):
        t = self._task_at(idx)
        if not t:
            return
        if isinstance(res, dict):
            t["dur"] = res.get("dur_in") or t["dur"]
            t["dur_out"] = res.get("dur_out")
            t["lufs_in"] = res.get("in_lufs")
            t["lufs_out"] = res.get("out_lufs")
            t["err"] = res.get("lufs_err")
        t["status"] = STATUS_DONE
        t["status_item"].setText(t["status"])
        self._refresh_row(t)
        done = sum(1 for x in self._checked_list if x["status"].startswith("✔"))
        self.pb_total.setValue(int(100 * done / max(1, len(self._checked_list))))
        self.lb_stat.setText("已完成 %d/%d · 已用 %s"
                             % (done, len(self._checked_list), fmt_hms(time.time() - self.t0)))

    def _file_fail(self, idx, msg):
        t = self._task_at(idx)
        if t:
            hint = friendly_error(msg)
            short = hint.split("\n")[0]
            t["status"] = "⚠ 失败：%s" % short[:34]
            t["status_item"].setText(t["status"])
            t["status_item"].setToolTip(hint + "\n\n原始报错：\n" + msg)
            log_line("失败 %s\n%s\n%s" % (t["name"], hint, msg))

    def _all_done(self, result):
        ok = result.get("ok", 0)
        skipped = result.get("skipped", 0)
        failed = result.get("failed") or []
        elapsed = time.time() - self.t0 if self.t0 else 0
        cancelled = engine.is_cancelled()
        size = sum(r.get("bytes", 0) for r in (result.get("results") or []))
        for t in self._checked_list:
            if t["status"] in (STATUS_WAIT, "⏳ 处理中"):
                t["status"] = STATUS_CANCELLED if cancelled else STATUS_SKIP
                t["status_item"].setText(t["status"])
        self._sync_start_enabled()
        self.b_outdir.setEnabled(True)
        if cancelled:
            self._say("已取消：完成 %d 个 · 用时 %s" % (ok, fmt_hms(elapsed)))
            return
        if not failed:
            self.pb_total.setValue(100)
            self._say("✔ 全部完成：%d 个文件 · 用时 %s · 输出 %s"
                      % (ok, fmt_hms(elapsed), fmt_size(size)))
            return
        self._say("完成 %d · 跳过 %d · 失败 %d · 用时 %s"
                  % (ok, skipped, len(failed), fmt_hms(elapsed)))
        lines = ["成功 %d 个，失败 %d 个。" % (ok, len(failed))]
        for f in failed[:12]:
            hint = friendly_error(f.get("error", ""))
            lines.append("  %s — %s" % (Path(f.get("src", "")).name, hint.split("\n")[0][:60]))
        if any("不可写" in friendly_error(f.get("error", "")) for f in failed):
            lines.append("")
            lines.append("提示：目标目录不可写。换一个普通文件夹（如 D:\\有声书成品）再试。")
        box = QMessageBox(self)
        box.setWindowTitle("有文件处理失败")
        box.setText("\n".join(lines))
        b_retry = box.addButton("重试失败项", QMessageBox.ButtonRole.AcceptRole)
        b_open = box.addButton("打开失败文件所在目录", QMessageBox.ButtonRole.ActionRole)
        box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is b_retry:
            self._retry_failed(failed)
        elif box.clickedButton() is b_open and failed:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(failed[0].get("src", ""))))

    def _retry_failed(self, failed):
        bad = {os.path.normcase(f.get("src", "")) for f in failed}
        self._updating = True
        for t in self.tasks:
            t["chk"].setCheckState(Qt.CheckState.Checked if os.path.normcase(t["path"]) in bad
                                   else Qt.CheckState.Unchecked)
        self._updating = False
        for t in self.tasks:
            if os.path.normcase(t["path"]) in bad:
                t["status"] = STATUS_WAIT
                t["status_item"].setText(STATUS_WAIT)
                t["dur_out"] = None
            self._refresh_row(t)
        self._update_counts()
        self._sync_start_enabled()
        self._say("已重新勾选 %d 个失败项，点开始重试" % len(bad))

    # -------- 其它
    def _preview_target(self, t):
        try:
            out = self.ed_out.text().strip() or "<输出目录>"
            spec = spec_from_dict(self.spec.dump())
            spec.structure = self.cb_structure.currentData() or "rootname"
            return str(engine.resolve_output(t["path"], t["root"], out, spec, 1))
        except Exception:
            return "（未设置输出目录）"

    def _open_outdir(self):
        out = self.ed_out.text().strip()
        if out and os.path.isdir(out):
            QDesktopServices.openUrl(QUrl.fromLocalFile(out))

    def _save_tasklist(self):
        if not self.tasks:
            return
        p, _ = QFileDialog.getSaveFileName(self, "保存任务清单", "任务清单.json", "任务清单 (*.json)")
        if not p:
            return
        data = [{"path": t["path"], "root": t["root"], "speed": t["spin"].value()}
                for t in self.tasks if self._checked(t)]
        Path(p).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        self._say("任务清单已保存：%s" % p)

    def _help(self):
        p = APP_DIR / "帮助.html"
        if p.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        else:
            QMessageBox.information(self, "操作说明",
                                    "1. 添加文件 / 添加文件夹 / 拖进来\n2. 选好输出目录\n3. 点开始处理")

    def _say(self, text):
        self.lb_stat.setText(text)
        self.log.appendPlainText(text)
        log_line(text)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "chk_all"):
            self.chk_all.move(9, 7)

    def closeEvent(self, ev):
        if self.prober and self.prober.isRunning():
            self.prober.stop()
            self.prober.wait(2000)
        if self.worker and self.worker.isRunning():
            engine.request_cancel()
            self.worker.wait(3000)
        for th in (self._update_worker, self._sponsor_worker):
            if th and th.isRunning():
                if not th.wait(3000):
                    th.terminate()
                    th.wait(1000)
        self.cfg.update({"out": self.ed_out.text().strip(), "spec": self.spec.dump(),
                         "workers": int(self.workers_value),
                         "sponsor_layout": self.sponsor_mode,
                         "structure": self.cb_structure.currentData() or "rootname"})
        save_config(self.cfg)
        super().closeEvent(ev)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        raise SystemExit(engine.main(sys.argv[2:]))
    if sys.platform == "win32":
        os.environ.setdefault("QT_QPA_PLATFORM", "windows:fontengine=freetype")
    app = QApplication(sys.argv)
    lock = QLockFile(str(DATA_DIR / "实例.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "已经在运行",
                                APP_NAME + " 已经有一个窗口在运行。\n"
                                "同时开两个会抢同一个输出目录，容易出错，请先关掉旧的。")
        return
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VER)
    app.setOrganizationName(APP_AUTHOR)
    if Path(APP_ICON).is_file():
        app.setWindowIcon(QIcon(str(APP_ICON)))
    app.setStyle("Fusion")
    app.setFont(QFont(os.environ.get("AB_FONT_FAMILY", "Microsoft YaHei UI"),
                      float(os.environ.get("AB_FONT_PT", "9"))))
    app.setStyleSheet("""
QWidget{font-family:'Microsoft YaHei UI','Microsoft YaHei',sans-serif;}
QTableWidget{gridline-color:#f3f5f7;border:1px solid #e3e6ea;border-radius:6px;}
QHeaderView::section{background:#fafbfc;border:none;border-bottom:1px solid #e3e6ea;padding:6px;color:#5b6470;font-weight:600;}
QPushButton{border:1px solid #ccd4dc;border-radius:6px;padding:5px 12px;background:#ffffff;}
QPushButton:hover{background:#f4f8fc;}
QLineEdit{border:1px solid #ccd4dc;border-radius:6px;padding:5px 8px;}
QComboBox{border:1px solid #ccd4dc;border-radius:6px;padding:4px 8px;}
QProgressBar{border:none;background:#eef1f4;border-radius:4px;}
QProgressBar::chunk{background:#0f6cbd;border-radius:4px;}
""")
    w = MainWindow()
    w.show()
    if "--demo" in sys.argv:
        w._load_demo()
    if "--sponsor-b" in sys.argv:
        w._apply_sponsor_layout("B")
    if "--shot" in sys.argv:
        out = sys.argv[sys.argv.index("--shot") + 1]

        def _grab():
            w.grab().save(out)
            app.quit()
        QTimer.singleShot(1800, _grab)
    if "--shot-dialog" in sys.argv:
        out = sys.argv[sys.argv.index("--shot-dialog") + 1]
        dlg = SettingsDialog(w, w.spec, w.hw, w.workers_value)
        dlg.show()

        def _grab2():
            dlg.grab().save(out)
            app.quit()
        QTimer.singleShot(1500, _grab2)
    if "--shot-about" in sys.argv:
        out = sys.argv[sys.argv.index("--shot-about") + 1]
        dlg = AboutDialog(w)
        dlg.show()

        def _grab3():
            dlg.grab().save(out)
            app.quit()
        QTimer.singleShot(1200, _grab3)
    if "--shot-io" in sys.argv:
        out = sys.argv[sys.argv.index("--shot-io") + 1]
        dlg = InputOutputDialog(w)
        dlg.show()

        def _grab4():
            dlg.grab().save(out)
            app.quit()
        QTimer.singleShot(1200, _grab4)
    if "--shot-sponsor" in sys.argv:
        out = sys.argv[sys.argv.index("--shot-sponsor") + 1]
        dlg = SponsorDialog(w)
        dlg.show()

        def _grab5():
            dlg.grab().save(out)
            app.quit()
        QTimer.singleShot(1200, _grab5)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
