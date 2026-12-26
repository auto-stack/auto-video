"""Build an isolated diagnostic copy to exercise GPU startup error paths.

Use the returned path as AUTO_UI_TOOL_BIN with tests/linux_startup.py.
Only this copy honors AUTO_TEST_BAD_VO and AUTO_TEST_BAD_SURFACE.
The regular release and debug binaries do not contain the injections.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def inject(file, original, replacement):
    text = file.read_text()
    if text.count(original) != 1:
        raise ValueError(f"source for fault test changed: {file.name}")
    file.write_text(text.replace(original, replacement))


def main():
    output = ROOT / "tmp/fault-test/auto-ui-tool"
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="auto-video-fault-") as temp:
        tools = Path(temp) / "tools"
        shutil.copytree(ROOT / "tools", tools)
        # A mismatched API/context makes libmpv fail through its own VO
        # initializer. Keep its actual log/event ordering and error codes.
        inject(tools / "linux/gpu_surface.rs", '("gpu-context", "x11vk"),', '''("gpu-context", {
            static ATTEMPT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
            let count = std::env::var("AUTO_TEST_BAD_VO").ok().and_then(|n| n.parse().ok()).unwrap_or(0);
            if ATTEMPT.fetch_add(1, std::sync::atomic::Ordering::Relaxed) < count {
                "x11egl"
            } else {
                "x11vk"
            }
        }),''')
        # Exercise the bounded compositor retry without modifying the driver.
        inject(tools / "ace-wgpu-recover.patch", "+        raw.configure(device, config);",
               '+        { static N: std::sync::atomic::AtomicU32 = '
               'std::sync::atomic::AtomicU32::new(0); let count = std::env::var("AUTO_TEST_BAD_SURFACE")'
               '.ok().and_then(|s| s.parse().ok()).unwrap_or(0); let mut c = config.clone(); '
               'if N.fetch_add(1, std::sync::atomic::Ordering::Relaxed) < count { c.width = 0; } raw.configure(device, &c); }')
        env = dict(os.environ)
        env.setdefault("AUTOSTACK_ROOT", str(ROOT.parent))
        subprocess.run([sys.executable, tools / "build_linux.py", *sys.argv[1:]], env=env, check=True)
        mode = "release" if "--release" in sys.argv else "debug"
        shutil.copy2(Path(temp) / f"target/ace/{mode}/auto-ui-tool", output)
    print(output)


if __name__ == "__main__":
    main()
