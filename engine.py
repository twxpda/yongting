# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 全唐人狂朝
"""泳听处理引擎 v1.0.1

一次解码 -> 变速 -> 响度测量 -> 响度对齐 -> 一次编码（每章只发生一次有损编码）。
只用标准库；不修改源文件；原子写（先 .part 再改名）。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import threading
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".opus",
             ".wma", ".aif", ".aiff", ".ape", ".mp4", ".m4b"}

_CREATE_NO_WINDOW = 0x08000000


def _sp():
    """让 ffmpeg/ffprobe 在后台静默运行，不弹黑色命令行窗口。"""
    kw = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        kw["startupinfo"] = si
        kw["creationflags"] = _CREATE_NO_WINDOW
    return kw


_CANCEL = threading.Event()
_PROCS = set()
_PROCS_LOCK = threading.Lock()


class Cancelled(Exception):
    pass


def reset_cancel():
    _CANCEL.clear()


def is_cancelled():
    return _CANCEL.is_set()


def request_cancel(kill=True):
    """立刻取消：置标志并杀掉正在跑的 ffmpeg，不用等当前文件结束。"""
    _CANCEL.set()
    if kill:
        with _PROCS_LOCK:
            procs = list(_PROCS)
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass


def _register(proc):
    with _PROCS_LOCK:
        _PROCS.add(proc)


def _unregister(proc):
    with _PROCS_LOCK:
        _PROCS.discard(proc)
STATE_NAME = ".audiobook-state.json"
ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')


def _dec(raw):
    """ffmpeg 在 Windows 上按控制台代码页写 stderr：可能是 UTF-8，也可能是 GBK。"""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------- 可执行文件
def app_base():
    """打包成 exe 后，资源按 exe 所在目录找；源码运行时按本文件所在目录找。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def find_ffmpeg(explicit=None):
    cands = []
    if explicit:
        cands.append(explicit)
    if os.environ.get("AUDIOBOOK_FFMPEG"):
        cands.append(os.environ["AUDIOBOOK_FFMPEG"])
    here = app_base()
    cands += [here / "bin" / "ffmpeg.exe", here / "bin" / "ffmpeg", here / "ffmpeg.exe",
              here / "_internal" / "bin" / "ffmpeg.exe"]
    cands.append(Path(r"D:\Users\Desktop\ffmpeg-9.0.2-full_build\bin\ffmpeg.exe"))
    for c in cands:
        if Path(c).is_file():
            return str(c)
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise SystemExit("找不到 ffmpeg.exe：请放到程序目录的 bin 子目录下，或用 --ffmpeg 指定")


def find_ffprobe(ffmpeg_path):
    p = Path(ffmpeg_path)
    cand = p.with_name("ffprobe" + p.suffix)
    if cand.is_file():
        return str(cand)
    return shutil.which("ffprobe") or ""


# ---------------------------------------------------------------- 参数
@dataclass
class Spec:
    speed: float = 1.8
    engine: str = "atempo"          # atempo | rubberband
    lufs: float = -13.0
    tp: float = -1.0
    lra: float = 11.0
    tp_margin: float = 0.0          # 想给编码过冲留余量就设 0.5~1（会让成品变轻，实测不划算）
    compress: bool = False
    uw_enhance: bool = False       # 水下增强：高通 + 3kHz 提亮
    uw_hp: float = 100.0           # 高通截止频率 Hz
    uw_eq_f: float = 3000.0        # 提亮中心频率 Hz
    uw_eq_g: float = 3.0           # 提亮增益 dB
    comp_threshold: float = -20.0   # dB
    comp_ratio: float = 2.5
    comp_attack: float = 20.0       # ms
    comp_release: float = 250.0     # ms
    fmt: str = "mp3"
    bitrate: int = 64
    sample_rate: int = 44100
    channels: str = "mono"          # mono | stereo | left
    naming: str = "name"            # name | params | template
    template: str = "{name} [{speed}x {lufs}LUFS {br}]"
    verify: bool = False
    keep_tree: bool = True
    structure: str = "rootname"     # flat | relpath | rootname（C：每个来源加一层）
    on_exists: str = "skip"         # skip | overwrite | suffix

    def dump(self):
        return asdict(self)


def num(x):
    s = ("%.3f" % float(x)).rstrip("0").rstrip(".")
    return s if s else "0"


def db2lin(db):
    return 10.0 ** (float(db) / 20.0)


def atempo_chain(speed):
    s = float(speed)
    parts = []
    while s > 2.0:
        parts.append("atempo=2")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    parts.append("atempo=" + num(s))
    return parts


def build_chain(spec, measured=None):
    parts = []
    if spec.engine == "rubberband":
        parts.append("rubberband=tempo=" + num(spec.speed))
    else:
        parts.extend(atempo_chain(spec.speed))
    if spec.channels == "left":
        parts.append("pan=mono|c0=c0")
    if spec.uw_enhance:
        parts.append("highpass=f=%s:poles=2" % num(spec.uw_hp))
        parts.append("equalizer=f=%s:t=q:w=1:g=%s" % (num(spec.uw_eq_f), num(spec.uw_eq_g)))
    if spec.compress:
        parts.append("acompressor=threshold=%.6f:ratio=%s:attack=%s:release=%s:makeup=1" % (
            db2lin(spec.comp_threshold), num(spec.comp_ratio),
            num(spec.comp_attack), num(spec.comp_release)))
    parts.append("aresample=" + str(spec.sample_rate))
    tp_eff = spec.tp - (spec.tp_margin if spec.fmt in ("mp3", "m4a", "opus") else 0.0)
    ln = "loudnorm=I=%s:TP=%s:LRA=%s" % (num(spec.lufs), num(tp_eff), num(spec.lra))
    if measured:
        ln += (":measured_I=%s:measured_TP=%s:measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true" % (
            measured["input_i"], measured["input_tp"], measured["input_lra"],
            measured["input_thresh"], measured["target_offset"]))
        parts.append(ln)
    else:
        parts.append(ln + ":print_format=json")
    return ",".join(parts)


# 格式 -> (扩展名, 编码参数, 封装格式名)
CODEC_ARGS = {
    "mp3": ("mp3", ["-c:a", "libmp3lame", "-write_xing", "1", "-id3v2_version", "3"], "mp3"),
    "m4a": ("m4a", ["-c:a", "aac"], "ipod"),
    "opus": ("opus", ["-c:a", "libopus"], "opus"),
    "flac": ("flac", ["-c:a", "flac"], "flac"),
    "wav": ("wav", ["-c:a", "pcm_s16le"], "wav"),
}


# ---------------------------------------------------------------- ffmpeg 调用
_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def probe_duration(ffprobe, path, ffmpeg=None):
    """有 ffprobe 就用它；没有就从 ffmpeg -i 的 stderr 里读（省掉 200MB 的 ffprobe.exe）。"""
    if ffprobe:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)], capture_output=True, **_sp())
        try:
            return float(_dec(out.stdout).strip())
        except ValueError:
            pass
    try:
        ff = ffmpeg or find_ffmpeg()
        r = subprocess.run([ff, "-nostdin", "-hide_banner", "-i", str(path)],
                           capture_output=True, **_sp())
        m = _DUR_RE.search(_dec(r.stderr))
        if m:
            h, mi, sec = m.groups()
            return int(h) * 3600 + int(mi) * 60 + float(sec)
    except Exception:
        pass
    return 0.0


_JSON_TAIL = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.S)


def parse_loudnorm(text):
    m = _JSON_TAIL.findall(text or "")
    if not m:
        return None
    try:
        return json.loads(m[-1])
    except json.JSONDecodeError:
        return None


def measure_output(ffmpeg, path, spec):
    """回检成品：只挂 loudnorm 测量，不带变速链（成品已经是变速后的）。"""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-i", str(path),
           "-af", "loudnorm=I=%s:TP=%s:LRA=%s:print_format=json" % (
               num(spec.lufs), num(spec.tp), num(spec.lra)),
           "-f", "null", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_sp())
    _register(proc)
    try:
        _, raw = proc.communicate()
    finally:
        _unregister(proc)
    err = _dec(raw)
    m = parse_loudnorm(err)
    if not m:
        raise RuntimeError("回检失败：" + "\n".join(err.strip().splitlines()[-2:]))
    return m


def measure(ffmpeg, src, spec):
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-i", str(src),
           "-af", build_chain(spec), "-f", "null", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_sp())
    _register(proc)
    try:
        _, raw = proc.communicate()
    finally:
        _unregister(proc)
    err = _dec(raw)
    m = parse_loudnorm(err)
    if not m:
        tail = "\n".join(err.strip().splitlines()[-3:])
        raise RuntimeError("测量失败：" + tail)
    return m


def run_encode(ffmpeg, src, part, spec, measured, duration, progress_cb=None):
    ext, codec, muxer = CODEC_ARGS[spec.fmt]
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-y", "-i", str(src),
           "-af", build_chain(spec, measured), "-map_metadata", "0"]
    if spec.channels in ("mono", "left"):
        cmd += ["-ac", "1"]
    elif spec.channels == "stereo":
        cmd += ["-ac", "2"]
    cmd += codec
    if spec.fmt in ("mp3", "m4a", "opus"):
        cmd += ["-b:a", "%dk" % spec.bitrate]
    cmd += ["-ar", str(spec.sample_rate), "-f", muxer,
            "-progress", "pipe:1", "-nostats", str(part)]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_sp())
    _register(proc)
    for raw in proc.stdout:
        line = _dec(raw).strip()
        if line.startswith("out_time_us=") and progress_cb and duration > 0:
            try:
                us = int(line.split("=", 1)[1])
                progress_cb(min(1.0, (us / 1e6) / duration))
            except ValueError:
                pass
    err = _dec(proc.stderr.read())
    proc.wait()
    _unregister(proc)
    if is_cancelled():
        raise Cancelled()
    if proc.returncode != 0:
        tail = "\n".join(err.strip().splitlines()[-3:])
        raise RuntimeError("编码失败：" + tail)


# ---------------------------------------------------------------- 命名
def sanitize(name):
    name = ILLEGAL.sub("_", name).strip().rstrip(".")
    return name[:180] if len(name) > 180 else name


def build_name(src, spec, index):
    base = src.stem
    try:
        if spec.naming == "params":
            base = "%s [%sx %sLUFS %dk]" % (base, num(spec.speed), num(spec.lufs), spec.bitrate)
        elif spec.naming == "template":
            base = spec.template.format(
                name=base, index="%03d" % index, speed=num(spec.speed),
                lufs=num(spec.lufs), tp=num(spec.tp), br="%dk" % spec.bitrate,
                codec=spec.fmt, date=time.strftime("%Y%m%d"))
    except (KeyError, IndexError, ValueError):
        base = "%s [%sx %sLUFS %dk]" % (src.stem, num(spec.speed), num(spec.lufs), spec.bitrate)
    return sanitize(base)


def resolve_output(src, src_root, out_root, spec, index):
    """输出路径 = 输出目录 / 结构层 / 文件名。"""
    ext = CODEC_ARGS[spec.fmt][0]
    src = Path(src)
    src_root = Path(src_root)
    try:
        inner = src.parent.relative_to(src_root)
    except ValueError:
        inner = Path()
    if src_root.is_file():
        base_name = src_root.stem
    else:
        base_name = src_root.name
    if spec.structure == "flat":
        rel_dir = Path()
    elif spec.structure == "relpath":
        rel_dir = inner
    else:                       # rootname：每个来源文件夹加一层
        rel_dir = Path(base_name) / inner if base_name else inner
    target = Path(out_root) / rel_dir / (build_name(src, spec, index) + "." + ext)
    if os.path.normcase(os.path.abspath(target)) == os.path.normcase(os.path.abspath(src)):
        forced = Spec(**dict(spec.dump(), naming="params"))
        target = Path(out_root) / rel_dir / (build_name(src, forced, index) + "." + ext)
    return target


def unique_path(target, mode):
    target = Path(target)
    if not target.exists():
        return target
    if mode == "overwrite":
        return target
    if mode == "skip":
        return None
    i = 2
    while True:
        cand = target.with_name("%s-%d%s" % (target.stem, i, target.suffix))
        if not cand.exists():
            return cand
        i += 1


# ---------------------------------------------------------------- 断点
def load_state(root):
    p = Path(root) / STATE_NAME
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_state(root, state):
    p = Path(root) / STATE_NAME
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def state_key(src):
    st = Path(src).stat()
    return "%s|%d|%d" % (os.path.normcase(str(Path(src).resolve())), st.st_size, int(st.st_mtime))


# ---------------------------------------------------------------- 批处理
def collect(src_root):
    src_root = Path(src_root)
    if src_root.is_file():
        return [src_root], src_root.parent
    files = sorted(p for p in src_root.rglob("*")
                   if p.is_file() and p.suffix.lower() in AUDIO_EXT
                   and not p.name.startswith("."))
    return files, src_root


def process_one(ffmpeg, ffprobe, src, target, spec, progress_cb=None):
    t0 = time.time()
    duration_in = probe_duration(ffprobe, src)
    measured = measure(ffmpeg, src, spec)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    if part.exists():
        part.unlink()
    dur_out_expect = duration_in / spec.speed if spec.speed else duration_in
    run_encode(ffmpeg, src, part, spec, measured, dur_out_expect, progress_cb)
    if not part.exists() or part.stat().st_size == 0:
        raise RuntimeError("输出为空")
    os.replace(part, target)
    res = {
        "src": str(src), "out": str(target),
        "dur_in": round(duration_in, 3),
        "dur_out": round(probe_duration(ffprobe, target), 3),
        "in_lufs": float(measured["input_i"]), "in_tp": float(measured["input_tp"]),
        "in_lra": float(measured["input_lra"]),
        "bytes": target.stat().st_size,
        "seconds": round(time.time() - t0, 2),
    }
    res["speed_actual"] = round(res["dur_in"] / res["dur_out"], 4) if res["dur_out"] else 0
    if spec.verify:
        m2 = measure_output(ffmpeg, target, spec)
        res["out_lufs"] = float(m2["input_i"])
        res["out_tp"] = float(m2["input_tp"])
        res["lufs_err"] = round(res["out_lufs"] - spec.lufs, 2)
        res["tp_over"] = round(res["out_tp"] - spec.tp, 2)
    return res


def write_csv(out_root, results):
    path = Path(out_root) / ("报告-%s.csv" % time.strftime("%Y%m%d-%H%M%S"))
    cols = ["src", "out", "dur_in", "dur_out", "speed_actual", "in_lufs", "in_tp",
            "out_lufs", "out_tp", "lufs_err", "bytes", "seconds"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in results:
            w.writerow(r)
    return path


def run_batch(src_root, out_root, spec, ffmpeg=None, ffprobe=None,
              resume=True, log=print, on_file=None, workers=1,
              should_stop=None, speed_overrides=None, file_list=None):
    ffmpeg = ffmpeg or find_ffmpeg()
    ffprobe = ffprobe or find_ffprobe(ffmpeg)
    if file_list:
        files = [Path(p) for p, _r in file_list]
        root_of = {}
        for p, r in file_list:
            root_of[Path(p)] = Path(r)
        root = Path(src_root) if src_root else Path(".")
    else:
        files, root = collect(src_root)
        root_of = {}
    out_root = Path(out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    state = load_state(out_root) if resume else {}
    lock = threading.Lock()
    results, skipped, failed = [], 0, []
    todo = []

    for i, src in enumerate(files, 1):
        key = state_key(src)
        prev = state.get(key)
        if prev and Path(prev.get("out", "")).is_file():
            skipped += 1
            log("[%d/%d] 跳过（已完成） %s" % (i, len(files), src.name))
            continue
        target = resolve_output(src, root_of.get(src, root), out_root, spec, i)
        final = unique_path(target, spec.on_exists)
        if final is None:
            skipped += 1
            log("[%d/%d] 跳过（已存在） %s" % (i, len(files), src.name))
            continue
        todo.append((i, src, key, final))

    stopped = [0]

    def work(item):
        i, src, key, final = item
        if (should_stop and should_stop()) or is_cancelled():
            with lock:
                stopped[0] += 1
            return
        log("[%d/%d] 处理 %s" % (i, len(files), src.name))
        if on_file:
            on_file("start", i, len(files), src.name)
        cb = (lambda p: on_file("progress", i, len(files), src.name, p)) if on_file else None
        spec_i = spec
        if speed_overrides:
            sp = speed_overrides.get(str(src))
            if sp and abs(float(sp) - float(spec.speed)) > 1e-9:
                spec_i = Spec(**dict(spec.dump(), speed=float(sp)))
        try:
            res = process_one(ffmpeg, ffprobe, src, final, spec_i, cb)
        except Exception as exc:  # noqa: BLE001
            with lock:
                failed.append({"src": str(src), "error": str(exc)})
            log("    失败：%s" % exc)
            if on_file:
                on_file("fail", i, len(files), src.name, str(exc))
            return
        with lock:
            results.append(res)
            state[key] = {"out": str(final), "at": int(time.time())}
            save_state(out_root, state)
        if on_file:
            on_file("done", i, len(files), src.name, res)

    n = max(1, min(int(workers or 1), len(todo) or 1))
    if n == 1:
        for item in todo:
            work(item)
    else:
        with ThreadPoolExecutor(max_workers=n) as pool:
            list(pool.map(work, todo))

    results.sort(key=lambda r: r["src"])
    return {"ok": len(results), "skipped": skipped + stopped[0], "failed": failed,
            "results": results, "workers": n, "stopped": stopped[0] > 0}


# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description="有声书批处理引擎")
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--speed", type=float, default=1.8)
    ap.add_argument("--engine", default="atempo", choices=["atempo", "rubberband"])
    ap.add_argument("--lufs", type=float, default=-13.0)
    ap.add_argument("--tp", type=float, default=-1.0)
    ap.add_argument("--tp-margin", type=float, default=0.0)
    ap.add_argument("--compress", action="store_true")
    ap.add_argument("--uw", action="store_true", help="水下增强：高通 100Hz + 3kHz 提亮")
    ap.add_argument("--uw-hp", type=float, default=100.0)
    ap.add_argument("--uw-eq-f", type=float, default=3000.0)
    ap.add_argument("--uw-eq-g", type=float, default=3.0)
    ap.add_argument("--fmt", default="mp3", choices=list(CODEC_ARGS))
    ap.add_argument("--bitrate", type=int, default=64)
    ap.add_argument("--rate", type=int, default=44100)
    ap.add_argument("--channels", default="mono", choices=["mono", "stereo", "left"])
    ap.add_argument("--naming", default="name", choices=["name", "params", "template"])
    ap.add_argument("--template", default="{name} [{speed}x {lufs}LUFS {br}]")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--on-exists", default="skip", choices=["skip", "overwrite", "suffix"])
    ap.add_argument("--workers", type=int, default=0, help="并发数，0 = 按硬件自动")
    ap.add_argument("--structure", default="flat", choices=["flat", "relpath", "rootname"],
                    help="输出结构：flat=全部平铺(默认) relpath=保留来源内相对路径 rootname=每个来源加一层")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--ffmpeg")
    a = ap.parse_args(argv)
    spec = Spec(speed=a.speed, engine=a.engine, lufs=a.lufs, tp=a.tp, tp_margin=a.tp_margin,
                compress=a.compress, fmt=a.fmt, bitrate=a.bitrate,
                uw_enhance=a.uw, uw_hp=a.uw_hp, uw_eq_f=a.uw_eq_f, uw_eq_g=a.uw_eq_g,
                sample_rate=a.rate, channels=a.channels, naming=a.naming,
                template=a.template, verify=a.verify, on_exists=a.on_exists,
                structure=a.structure)
    workers = a.workers
    if workers <= 0:
        try:
            import hardware
            workers = hardware.suggest_workers()
        except Exception:
            workers = max(2, (os.cpu_count() or 4) // 2)
    print("并发数：%d" % workers)
    r = run_batch(a.src, a.out, spec, ffmpeg=a.ffmpeg, resume=not a.no_resume, workers=workers)
    print("")
    print("完成 %d | 跳过 %d | 失败 %d | 并发 %d" % (r["ok"], r["skipped"], len(r["failed"]), r.get("workers", 1)))
    if r["results"] and a.verify:
        errs = [abs(x["lufs_err"]) for x in r["results"] if "lufs_err" in x]
        if errs:
            print("响度偏差 最大 %.2f LU / 平均 %.2f LU" % (max(errs), sum(errs) / len(errs)))
        tp = [x["out_tp"] for x in r["results"] if "out_tp" in x]
        if tp:
            print("输出真峰值 最大 %.2f dBTP（上限 %.1f）" % (max(tp), spec.tp))
        sp = [x["speed_actual"] for x in r["results"] if x["speed_actual"]]
        if sp:
            print("实际倍速 %.4f ~ %.4f（目标 %.2f）" % (min(sp), max(sp), spec.speed))
    for f in r["failed"]:
        print("  失败：%s -> %s" % (f["src"], f["error"]))
    return 0 if not r["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
