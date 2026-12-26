"""Build a private mpv-enabled ACE tool without changing the AutoUI checkout."""
import argparse
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ("ace-package-theme.patch", "ace-media-rescan.patch", "ace-hdr.patch",
           "ace-playback.patch", "ace-gpu.patch", "ace-idle.patch",
           "ace-wgpu-recover.patch", "ace-video-lifecycle.patch", "ace-progress.patch",
           "ace-theme-cache.patch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true",
                        help="resolve the temporary lockfile from local Cargo caches only")
    parser.add_argument("--release", action="store_true",
                        help="optimize the player and all rendering and event-loop dependencies")
    parser.add_argument("--test-theme", action="store_true",
                        help="run semantic palette regressions in the patched temporary checkout")
    args = parser.parse_args()
    stack = Path(os.environ.get("AUTOSTACK_ROOT", ROOT.parent)).resolve()
    source = stack / "auto-ui"
    target = ROOT / "target/ace"
    if not (source / "Cargo.toml").is_file():
        raise SystemExit(f"Expected AutoUI at {source}. Set AUTOSTACK_ROOT to the checkout group.")
    with tempfile.TemporaryDirectory(prefix="auto-video-build-") as tmp:
        work = Path(tmp) / "auto-ui"
        shutil.copytree(source, work, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "target", "node_modules", "artifacts"))
        for name in ("auto-lang", "auto-web", "auto-down", "auto-parser", "auto-ai", "auto-man", "auto-os"):
            if (stack / name).is_dir():
                (work.parent / name).symlink_to(stack / name, target_is_directory=True)
        # Only the temporary checkout receives the runtime fixes.
        for name in PATCHES:
            patch = ROOT / "tools" / name
            if subprocess.run(["git", "apply", "--reverse", "--check", patch],
                              cwd=work, stderr=subprocess.DEVNULL).returncode:
                subprocess.run(["git", "apply", patch], cwd=work, check=True)
        shutil.copyfile(ROOT / "tools/linux/gpu_surface.rs",
                        work / "crates/auto-ui-runtime/src/ui/mpv/gpu_surface.rs")
        env = dict(os.environ)
        env.setdefault("CARGO_PROFILE_DEV_DEBUG", "0")
        env.setdefault("CARGO_PROFILE_RELEASE_OPT_LEVEL", "2")
        env.setdefault("CARGO_PROFILE_RELEASE_CODEGEN_UNITS", "32")
        options = [*(["--offline"] if args.offline else []), *(["--release"] if args.release else []),
                   "--target-dir", target]
        if args.test_theme:
            subprocess.run(["cargo", "test", *options, "-p", "auto-ui-compiler",
                            "--lib", "style::theme::tests::palette_"], cwd=work, env=env, check=True)
        subprocess.run([
            "cargo", "build", *options, "-p", "auto-ui-tools",
            "--bin", "auto-ui-tool", "--features", "ace-vue,linux-x11,auto-ui-runtime/mpv-widget",
        ], cwd=work, env=env, check=True)
    print(target / ("release" if args.release else "debug") / "auto-ui-tool")


if __name__ == "__main__":
    main()
