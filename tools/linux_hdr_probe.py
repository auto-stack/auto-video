"""Read-only Linux HDR preflight. A candidate is never proof of HDR scanout.

Run python3 tools/linux_hdr_probe.py in the playback session. No display mode
changes, swapchains, windows, frames, serials, or raw EDID data in the report.
"""
import ctypes as C
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def edid_capabilities(data):
    """CTA-861 extended block 0x06, EOTF flags 2 (PQ) and 3 (HLG)."""
    unknown = {"edid": "invalid" if data else "missing", "pq": None, "hlg": None}
    if not data.startswith(b"\x00\xff\xff\xff\xff\xff\xff\x00") or len(data) < 128:
        return unknown
    if len(data) != 128 * (1 + data[126]):
        return unknown
    flags = 0
    warning = None
    for start in range(0, len(data), 128):
        block = data[start:start + 128]
        if sum(block) & 255:
            return unknown
        if block[0] != 2 or block[1] < 3:
            continue
        pos, end = 4, block[2] or 127
        if not pos <= end <= 127:
            return unknown
        while pos < end:
            tag, size = block[pos] >> 5, block[pos] & 31
            pos += 1
            if pos + size > end:
                # Some displays count the final byte of a Video Capability
                # block as part of the first timing descriptor. A non-HDR
                # tag at the end cannot declare an HDR transfer function.
                if tag == 7 and size == 2 and pos + 1 == end and block[pos] == 0:
                    warning = "truncated CTA video capability block"
                    break
                return unknown
            if tag == 7 and size and block[pos] == 6:
                if size < 3:
                    return unknown
                flags |= block[pos + 1]
            pos += size
    return {"edid": warning or "valid", "pq": bool(flags & 4), "hlg": bool(flags & 8)}


def xrandr_outputs(text):
    """Use only connected, enabled RandR outputs. Ignore Xwayland EDID."""
    result = []
    for group in re.split(r"(?m)(?=^\S)", text):
        active = re.match(r"(\S+) connected (?:primary )?(\d+x\d+)[+-]\d+[+-]\d+", group)
        if not active:
            continue
        edid = re.search(r"(?m)^\s*EDID:[ \t]*\n((?:[ \t]+[0-9A-Fa-f]{32}[ \t]*\n?)+)", group)
        raw = bytes.fromhex(edid[1]) if edid else b""
        result.append(dict(name=active[1], mode=active[2], **edid_capabilities(raw)))
    return result


def drm_outputs():
    outputs = []
    for connector in sorted(Path("/sys/class/drm").glob("card*-*")):
        try:
            if (connector / "status").read_text().strip() != "connected":
                continue
            if (connector / "enabled").read_text().strip() != "enabled":
                continue
            data = (connector / "edid").read_bytes()
        except OSError:
            continue
        outputs.append(dict(name=connector.name, **edid_capabilities(data)))
    return outputs


def read(*cmd):
    try:
        return subprocess.check_output(cmd, text=True, errors="replace", stderr=subprocess.DEVNULL,
                                       env=dict(os.environ, LC_ALL="C"), timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None


def can_request_native(capabilities, media=None):
    """Limit a known input to a matching display transfer. Never force PQ.

    Only an initial local file can be checked before libmpv opens. With a
    picker or directory the renderer negotiates each stream at runtime.
    """
    if capabilities["session"] != "x11" or capabilities["native_hdr_candidate"] is not True:
        return False
    if media is None or not media.is_file():
        return True
    transfer = read("ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0",
                    "-show_entries", "stream=color_transfer", "-of", "csv=p=0", str(media.resolve()))
    # Ignore additional CSV fields for stream side data such as HDR metadata.
    key = {"smpte2084": "pq_candidate", "arib-std-b67": "hlg_candidate"}.get(
        (transfer or "").strip().split(",", 1)[0])
    return key is not None and capabilities.get(key) is True


# Only the Vulkan loader's query API is needed. Keep the native driver call
# in a bounded subprocess, separate from the launcher and the player.
Ptr, U32, U64 = C.c_void_p, C.c_uint32, C.c_uint64


class InstanceInfo(C.Structure):
    _fields_ = [("type", U32), ("next", Ptr), ("flags", U32), ("app", Ptr),
                ("layers", U32), ("layerNames", Ptr), ("count", U32),
                ("extensions", C.POINTER(C.c_char_p))]


class XlibSurfaceInfo(C.Structure):
    _fields_ = [("type", U32), ("next", Ptr), ("flags", U32), ("dpy", Ptr), ("window", C.c_ulong)]


class Extension(C.Structure):
    _fields_ = [("name", C.c_char * 256), ("version", U32)]


class SurfaceFormat(C.Structure):
    _fields_ = [("format", U32), ("space", U32)]


def _bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn


def _check(result):
    if result != 0:
        raise OSError(f"Vulkan query failed ({result})")


def _query(vk, name, item, *args):
    fn = _bind(vk, name, C.c_int, *(t for t, _ in args), Ptr, Ptr)
    values = [x for _, x in args]
    count = U32()
    _check(fn(*values, C.byref(count), None))
    items = (item * count.value)()
    _check(fn(*values, C.byref(count), items))
    return items[:count.value]


# VkColorSpaceKHR and VkFormat enum values. A 10-bit SDR format alone does
# not imply that the window system accepts HDR transfer characteristics.
PQ, HLG = 1000104008, 1000104010
HIGH_PRECISION = {58, 64, 97}  # A2R10G10B10, A2B10G10R10, RGBA16F


def surface_capabilities(formats):
    spaces = {f.space for f in formats if f.format in HIGH_PRECISION}
    return {"surface_colorspaces": sorted({f.space for f in formats}),
            "high_precision_formats": sorted({f.format for f in formats if f.format in HIGH_PRECISION}),
            "pq": PQ in spaces, "hlg": HLG in spaces}


def _x11_vulkan():
    vk = C.CDLL("libvulkan.so.1")
    x = C.CDLL("libX11.so.6")
    available = {e.name for e in _query(vk, "vkEnumerateInstanceExtensionProperties",
                                        Extension, (Ptr, None))}
    extensions = [b"VK_KHR_surface", b"VK_KHR_xlib_surface"]
    if not set(extensions).issubset(available):
        return {"error": "Vulkan Xlib surface extension unavailable"}
    color_ext = b"VK_EXT_swapchain_colorspace" in available
    if color_ext:
        extensions.append(b"VK_EXT_swapchain_colorspace")
    names = (C.c_char_p * len(extensions))(*extensions)
    info = InstanceInfo(type=1, count=len(names), extensions=names)
    with ExitStack() as stack:
        instance, surface = Ptr(), U64()
        create = _bind(vk, "vkCreateInstance", C.c_int, Ptr, Ptr, Ptr)
        _check(create(C.byref(info), None, C.byref(instance)))
        stack.callback(_bind(vk, "vkDestroyInstance", None, Ptr, Ptr), instance, None)
        # Xlib teardown may call into the driver. Close the display after
        # destroying its surface, while the Vulkan instance is still alive.
        dpy = _bind(x, "XOpenDisplay", Ptr, Ptr)(None)
        if not dpy:
            return {"error": "X11 unavailable"}
        stack.callback(_bind(x, "XCloseDisplay", C.c_int, Ptr), dpy)
        root = _bind(x, "XDefaultRootWindow", C.c_ulong, Ptr)(dpy)
        # Query the root visual, never create a swapchain or present to it.
        surface_info = XlibSurfaceInfo(type=1000004000, dpy=dpy, window=root)
        create_surface = _bind(vk, "vkCreateXlibSurfaceKHR", C.c_int, Ptr, Ptr, Ptr, Ptr)
        _check(create_surface(instance, C.byref(surface_info), None, C.byref(surface)))
        stack.callback(_bind(vk, "vkDestroySurfaceKHR", None, Ptr, U64, Ptr), instance, surface, None)
        devices = []
        for gpu in _query(vk, "vkEnumeratePhysicalDevices", Ptr, (Ptr, instance)):
            extensions = {e.name for e in _query(vk, "vkEnumerateDeviceExtensionProperties",
                                                Extension, (Ptr, gpu), (Ptr, None))}
            formats = _query(vk, "vkGetPhysicalDeviceSurfaceFormatsKHR", SurfaceFormat,
                             (Ptr, gpu), (U64, surface))
            devices.append({"swapchain": b"VK_KHR_swapchain" in extensions,
                            "hdr_metadata": b"VK_EXT_hdr_metadata" in extensions,
                            **surface_capabilities(formats)})
        return {"visual": "X11 root", "swapchain_colorspace": color_ext, "devices": devices}


def candidate(outputs, vulkan, transfer):
    """Require matching display and WSI capabilities on an unambiguous path."""
    if len(outputs) != 1:
        return None
    if outputs[0].get(transfer) is False or vulkan.get("swapchain_colorspace") is False:
        return False
    devices = vulkan.get("devices", [])
    if not devices:
        return None
    usable = [d["swapchain"] and d[transfer] for d in devices]
    if not any(usable):
        return False
    if not all(usable) or outputs[0].get(transfer) is None:
        return None
    return True


def probe():
    session = os.environ.get("XDG_SESSION_TYPE") or (
        "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11" if os.environ.get("DISPLAY") else "unknown")
    depth, color_protocol = None, None
    if session == "x11":
        outputs = xrandr_outputs(read("xrandr", "--current", "--props") or "")
        match = re.search(r"depth of root window:\s*(\d+)", read("xdpyinfo") or "")
        depth = int(match[1]) if match else None
        raw = read(sys.executable, str(Path(__file__).resolve()), "--x11-vulkan")
        try:
            vulkan = json.loads(raw or "")
        except json.JSONDecodeError:
            vulkan = {"error": "Vulkan query unavailable"}
    else:
        outputs = drm_outputs()
        if session == "wayland":
            info = read("wayland-info")
            color_protocol = "wp_color_manager_v1" in info if info is not None else None
        vulkan = {"error": "X11 WSI probe not applicable"}
    pq, hlg = (candidate(outputs, vulkan, trc) for trc in ("pq", "hlg"))
    native = True if pq or hlg else None
    if pq is False and hlg is False:
        native = False
    return {"session": session, "root_depth": depth, "wp_color_manager_v1": color_protocol,
            "outputs": outputs, "vulkan": vulkan, "pq_candidate": pq, "hlg_candidate": hlg,
            "native_hdr_candidate": native, "active_hdr": None}


if __name__ == "__main__":
    if sys.argv[1:] == ["--x11-vulkan"]:
        try:
            print(json.dumps(_x11_vulkan()))
        except (OSError, AttributeError) as error:
            print(json.dumps({"error": str(error)}))
    else:
        print(json.dumps(probe(), indent=2))
