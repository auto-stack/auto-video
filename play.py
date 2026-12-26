#!/usr/bin/env python3
"""Launch the Auto Video ACE desktop application with libmpv."""

import argparse
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import sysconfig
import time

ROOT = Path(__file__).resolve().parent
APP_ENTRY = ROOT / "src/front/app.at"


def configured_file(key: str) -> Path | None:
    raw = os.environ.get(key, "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"{key} not found: {path}")
    return path


def resolve_tool_bin() -> Path:
    explicit = configured_file("AUTO_UI_TOOL_BIN")
    if explicit:
        return explicit
    exe = "auto-ui-tool.exe" if sys.platform == "win32" else "auto-ui-tool"
    for target in (ROOT / "target/ace", ROOT.parent / "auto-os/.auto/desktop-runtime/target",
                   ROOT.parent / "auto-ui/target"):
        for mode in (("release", "debug") if target == ROOT / "target/ace" else ("debug", "release")):
            candidate = target / mode / exe
            if candidate.is_file():
                return candidate
    installed = shutil.which(exe)
    if installed:
        return Path(installed).resolve()
    raise FileNotFoundError("Set AUTO_UI_TOOL_BIN to an ACE build with auto-ui-runtime/mpv-widget.")


def resolve_mpv_lib() -> Path:
    explicit = configured_file("AUTO_MPV_LIB")
    if explicit:
        return explicit
    name = {"win32": "libmpv-2.dll", "darwin": "libmpv.2.dylib"}.get(sys.platform, "libmpv.so.2")
    directories = [resolve_tool_bin().parent]
    if sys.platform == "win32":
        directories.extend([ROOT.parent / "tools/mpv", ROOT.parent / "auto-ui/tools/mpv"])
    elif sys.platform == "darwin":
        directories.extend([Path("/opt/homebrew/lib"), Path("/usr/local/lib")])
    else:
        triplet = sysconfig.get_config_var("MULTIARCH") or ""
        for prefix in ("/usr/local/lib", "/usr/lib", "/lib", "/usr/lib64", "/lib64"):
            directories.extend([Path(prefix) / triplet, Path(prefix)])
    for directory in directories:
        candidate = directory / name
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"Install {name} or set AUTO_MPV_LIB to its absolute path.")


def try_native_surface(cmd: list[str], env: dict[str, str]) -> int | None:
    """Return None only for the early, fatal wgpu surface error seen on GB10."""
    started = time.monotonic()
    with subprocess.Popen(cmd, env=env, stderr=subprocess.PIPE) as proc:
        previous = signal.signal(signal.SIGTERM, lambda *_: proc.terminate())
        failed_surface = False
        configure_error = False
        recovery_exhausted = False
        try:
            for line in proc.stderr:
                sys.stderr.buffer.write(line)
                sys.stderr.buffer.flush()
                if b"In Surface::configure" in line:
                    configure_error = True
                if line.strip() == b"[auto-video] wgpu-surface-failed":
                    recovery_exhausted = True
                if (b"Surface is not configured for presentation" in line
                        or (configure_error and b"Invalid surface" in line)):
                    failed_surface = True
            status = proc.wait()
        finally:
            signal.signal(signal.SIGTERM, previous)
        known = (status == 78 and recovery_exhausted) or (
            status in (101, -signal.SIGSEGV) and failed_surface)
        if known and time.monotonic() - started < 20:
            return None
        return status


def linux_launch(cmd: list[str], env: dict[str, str]) -> int:
    os.chdir(ROOT)
    # Respect explicit driver choices. During profiling always keep the
    # player PID and expose the first failure to the benchmark.
    explicit = ("VK_DRIVER_FILES", "VK_ICD_FILENAMES", "WGPU_BACKEND")
    if (env.get("AUTO_VIDEO_METRICS") != "1" and env.get("XDG_SESSION_TYPE") == "x11"
            and not any(env.get(k) for k in explicit) and Path("/proc/driver/nvidia").exists()):
        mesa = next(Path("/usr/share/vulkan/icd.d").glob("lvp_icd*.json"), None)
        if mesa:
            status = try_native_surface(cmd, env)
            if status is not None:
                return status
            # execve guarantees at most one recovery.
            print("Vulkan 窗口初始化失败，改用 Mesa 绘制界面，CPU 占用可能上升。", file=sys.stderr)
            env["VK_DRIVER_FILES"] = str(mesa)
            # The override also affects libmpv's Vulkan instance. Keep GPU
            # presentation on the OpenGL driver and do not request HDR.
            if env.pop("AUTO_VIDEO_NATIVE_HINT", None):
                print("已撤销原生 HDR 请求，将输出至 SDR。", file=sys.stderr)
                env["AUTO_VIDEO_HDR"] = "auto"
            if env.get("AUTO_VIDEO_HWDEC") in ("vulkan", "nvdec"):
                env["AUTO_VIDEO_HWDEC"] = "auto-copy"
    os.execve(cmd[0], cmd, env)


def configure_output(args, env, parser, media=None):
    if args.renderer:
        env["AUTO_VIDEO_RENDERER"] = args.renderer
    if args.hwdec:
        env["AUTO_VIDEO_HWDEC"] = args.hwdec
    if args.hdr:
        env["AUTO_VIDEO_HDR"] = args.hdr
    env.pop("AUTO_VIDEO_NATIVE_HINT", None)
    hdr = env.get("AUTO_VIDEO_HDR", "auto")
    # Explicit direct modes imply a native GPU surface. Keep the embedded
    # texture default for untested driver stacks and other platforms.
    if hdr == "native" or env.get("AUTO_VIDEO_HWDEC") == "vulkan":
        if not sys.platform.startswith("linux"):
            parser.error("此构建的 Vulkan Video 和原生 HDR 入口仅支持 Linux")
        env.setdefault("AUTO_VIDEO_RENDERER", "gpu-next")
    direct = env.get("AUTO_VIDEO_RENDERER") == "gpu-next"
    if not direct and env.get("AUTO_VIDEO_HWDEC") in ("auto", "vaapi", "nvdec", "vulkan"):
        parser.error("直连解码需要 --renderer gpu-next，纹理模式请使用 -copy 选项")
    if direct and hdr == "off":
        parser.error("gpu-next 自行处理色彩，--hdr off 仅适用于 texture")
    if hdr == "native":
        if not direct:
            parser.error("原生 HDR 需要 --renderer gpu-next")
        from tools.linux_hdr_probe import can_request_native, probe
        if can_request_native(probe(), media):
            env["AUTO_VIDEO_NATIVE_HINT"] = "1"
            print("已请求 Vulkan 原生色彩信令，显示器输出状态尚未确认。", file=sys.stderr)
        else:
            env["AUTO_VIDEO_HDR"] = "auto"
            print("未确认片源与显示链路的 HDR 兼容性，回退至 SDR 色调映射。", file=sys.stderr)
    env.setdefault("AUTO_VIDEO_HWDEC", "vulkan" if "AUTO_VIDEO_NATIVE_HINT" in env else "auto-copy")
    if env.get("AUTO_VIDEO_SCREEN_OFF") == "1" and env.get("AUTO_VIDEO_HWDEC") == "vulkan":
        env.setdefault("ICED_PRESENT_MODE", "no_vsync")


def main() -> int:
    parser = argparse.ArgumentParser(description="用 Auto Video 打开本地影片或媒体目录")
    parser.add_argument("media", nargs="?", type=Path, help="视频文件或目录，默认使用 AUTO_MEDIA_ROOT")
    parser.add_argument("--renderer", choices=["texture", "gpu-next"],
                        help="texture 使用 AutoUI 纹理，gpu-next 在 X11 嵌入 GPU 视频窗口")
    parser.add_argument("--hwdec", choices=["auto", "vulkan", "nvdec", "vaapi", "auto-copy", "nvdec-copy", "vaapi-copy", "vdpau-copy", "no"],
                        help="vulkan 使用 Vulkan Video 直连，纹理模式需要 copy，no 强制软解")
    parser.add_argument("--hdr", choices=["auto", "off", "native"],
                        help="auto 映射至 SDR，native 在兼容的 Linux X11 显示链路请求 HDR")
    parser.add_argument("--metrics", action="store_true", help="定期向 stderr 输出实际解码和帧统计")
    args = parser.parse_args()
    default = os.environ.get("AUTO_OPEN_PATH") or os.environ.get("AUTO_MEDIA_ROOT")
    media = args.media or (Path(default) if default else None)
    try:
        tool = resolve_tool_bin()
        env = dict(os.environ, AUTO_UI_ENGINE="ace", AUTO_MPV_LIB=str(resolve_mpv_lib()))
        if args.metrics:
            env["AUTO_VIDEO_METRICS"] = "1"
        if media:
            media = media.expanduser().resolve()
            if media.is_file():
                env.pop("AUTO_MEDIA_ROOT", None)
                env["AUTO_OPEN_PATH"] = str(media)
            elif media.is_dir():
                env.pop("AUTO_OPEN_PATH", None)
                env["AUTO_MEDIA_ROOT"] = str(media)
            else:
                parser.error(f"找不到文件或目录 {media}")
        configure_output(args, env, parser, media)
        cmd = [str(tool), "--internal-vm-exec-ace", str(APP_ENTRY)]
        if sys.platform.startswith("linux"):
            return linux_launch(cmd, env)
        return subprocess.call(cmd, env=env, cwd=ROOT)
    except OSError as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
