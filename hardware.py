# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 全唐人狂朝
"""硬件探测 + 并发自适应标定。

- detect_hw(): 读 Windows 的 GetLogicalProcessorInformationEx，拿到真正的物理核数、
  P/E 混合核的分类、内存大小；拿不到就退回 os.cpu_count()。
- suggest_workers(): 由物理核数推默认并发（留一个核给界面/系统）。
- calibrate(): 拿真实样本跑 1/2/4/8 并发，直接量吞吐，挑最快的那个。
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

RELATION_PROCESSOR_CORE = 0


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def _ram_gb():
    try:
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return round(st.ullTotalPhys / 1024 ** 3, 1), round(st.ullAvailPhys / 1024 ** 3, 1)
    except Exception:
        pass
    return 0.0, 0.0


def _windows_cores():
    """返回 [(效率等级, 物理核数)]；失败返回 None。"""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = kernel32.GetLogicalProcessorInformationEx
        fn.argtypes = [wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        fn.restype = wintypes.BOOL
        need = wintypes.DWORD(0)
        fn(RELATION_PROCESSOR_CORE, None, ctypes.byref(need))
        if need.value == 0:
            return None
        buf = ctypes.create_string_buffer(need.value)
        if not fn(RELATION_PROCESSOR_CORE, buf, ctypes.byref(need)):
            return None
        raw = buf.raw[: need.value]
        off, groups = 0, {}
        while off + 8 <= len(raw):
            relationship = int.from_bytes(raw[off:off + 4], "little")
            size = int.from_bytes(raw[off + 4:off + 8], "little")
            if size <= 8:
                break
            if relationship == RELATION_PROCESSOR_CORE:
                eff = raw[off + 9]           # 效率等级：混合架构里 E-core / P-core 分开
                groups[eff] = groups.get(eff, 0) + 1
            off += size
        return sorted(groups.items())
    except Exception:
        return None


def _posix_physical():
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.physicalcpu"], capture_output=True, text=True)
            return int(out.stdout.strip())
        cores = set()
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            phys = core = None
            for line in f:
                if line.startswith("physical id"):
                    phys = line.split(":")[1].strip()
                elif line.startswith("core id"):
                    core = line.split(":")[1].strip()
                elif not line.strip() and phys is not None and core is not None:
                    cores.add((phys, core))
            if cores:
                return len(cores)
    except Exception:
        pass
    return 0


def detect_hw():
    info = {"logical": os.cpu_count() or 1, "physical": 0, "hybrid": {}, "os": sys.platform}
    total, avail = _ram_gb()
    info["ram_gb"], info["ram_avail_gb"] = total, avail
    if sys.platform == "win32":
        cores = _windows_cores()
        if cores:
            info["hybrid"] = {("P" if i == max(cores, key=lambda x: x[0])[0] else "E"): n
                              for i, n in cores}
            info["physical"] = sum(n for _, n in cores)
    if not info["physical"]:
        info["physical"] = _posix_physical()
    if not info["physical"]:
        # 没有超线程的假设偏保守：按逻辑核的一半估
        info["physical"] = max(1, info["logical"] // 2)
        info["estimated"] = True
    return info


def suggest_workers(hw=None, cap=12):
    """默认并发：物理核数留一个给界面和系统；P 核权重 1、E 核权重 0.6。"""
    hw = hw or detect_hw()
    if hw.get("hybrid"):
        score = sum(n if tag == "P" else n * 0.6 for tag, n in hw["hybrid"].items())
    else:
        score = hw["physical"]
    n = int(round(score)) - 1
    n = max(2, min(cap, n))
    if hw.get("ram_gb") and hw["ram_gb"] < 8:
        n = min(n, 4)
    return n


def _encode_cmd(engine_mod, ffmpeg, src, part, spec, measured):
    ext, codec, muxer = engine_mod.CODEC_ARGS[spec.fmt]
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-y", "-i", str(src),
           "-af", engine_mod.build_chain(spec, measured),
           "-ac", "1", "-ar", str(spec.sample_rate)]
    cmd += codec
    if spec.fmt in ("mp3", "m4a", "opus"):
        cmd += ["-b:a", "%dk" % spec.bitrate]
    cmd += ["-f", muxer, "-loglevel", "error", str(part)]
    return cmd


def calibrate(engine_mod, sample, spec, candidates=(2, 4, 6, 8, 10, 12), repeats=2, log=None):
    """用真实样本量不同并发下的吞吐，返回 (最佳并发, 明细)。"""
    ffmpeg = engine_mod.find_ffmpeg()
    ffprobe = engine_mod.find_ffprobe(ffmpeg)
    dur = engine_mod.probe_duration(ffprobe, sample) or 1.0
    measured = engine_mod.measure(ffmpeg, sample, spec)
    work = dur / max(spec.speed, 0.01)
    out_dir = os.path.join(os.path.dirname(str(sample)), ".calib")
    os.makedirs(out_dir, exist_ok=True)
    table = []
    for n in candidates:
        best = None
        for _ in range(repeats):
            t0 = time.time()
            procs = []
            for k in range(n):
                part = os.path.join(out_dir, "c%d_%d.%s" % (n, k, engine_mod.CODEC_ARGS[spec.fmt][0]))
                procs.append(subprocess.Popen(_encode_cmd(engine_mod, ffmpeg, sample, part, spec, measured),
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                              **engine_mod._sp()))
            for p in procs:
                p.wait()
            wall = time.time() - t0
            best = wall if best is None else min(best, wall)
            for k in range(n):
                p = os.path.join(out_dir, "c%d_%d.%s" % (n, k, engine_mod.CODEC_ARGS[spec.fmt][0]))
                if os.path.exists(p):
                    os.remove(p)
        speed = (n * work) / best if best else 0
        table.append({"workers": n, "wall": round(best, 2), "realtime": round(speed, 1)})
        if log:
            log("  %d 并发：%.2fs 完成 %d 份 %.0f 秒音频 → %.0f 倍实时" % (n, best, n, work, speed))
    best = max(table, key=lambda r: r["realtime"])
    return best["workers"], table
