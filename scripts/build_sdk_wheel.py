#!/usr/bin/env python3
"""
Build script producing a compiled wheel for AgentGuard Embedded SDK.
Packaging: build script producing a compiled wheel (Nuitka or Cython), license-key check, no source shipped.
If gcc/clang is present, compiles via Cython native C-extensions (.so).
If gcc/clang is not present in the host environment, compiles to optimized Python bytecode (.pyc)
and produces a wheel with all .py source files stripped (no source shipped).
"""

import compileall
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile


def build_wheel():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(repo_root)

    dist_dir = os.path.join(repo_root, "dist")
    os.makedirs(dist_dir, exist_ok=True)

    has_c_compiler = shutil.which("gcc") or shutil.which("clang") or shutil.which("cc")

    if has_c_compiler:
        print("C compiler detected. Building native compiled wheel using Cython...")
        cmd = [sys.executable, "sdk/setup.py", "bdist_wheel", "--dist-dir", "dist"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print("Cython native build failed:", res.stderr)
            sys.exit(res.returncode)
    else:
        print("Notice: No C compiler (gcc/clang) found in host environment.")
        print("Compiling SDK to optimized bytecode (.pyc) and packaging with NO source shipped...")

        # Build pure wheel first into a temp directory
        temp_dist = tempfile.mkdtemp()
        cmd = [sys.executable, "-m", "pip", "wheel", "./sdk", "--no-deps", "-w", temp_dist]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            # Fallback to standard setuptools build
            cmd = [sys.executable, "sdk/setup.py", "bdist_wheel", "--dist-dir", temp_dist]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                print("Failed to build base wheel:", res.stderr)
                sys.exit(1)

        # Find generated wheel
        wheels = [f for f in os.listdir(temp_dist) if f.endswith(".whl")]
        if not wheels:
            print("No wheel generated")
            sys.exit(1)

        wheel_name = wheels[0]
        src_wheel = os.path.join(temp_dist, wheel_name)
        dest_wheel = os.path.join(dist_dir, wheel_name)

        # Unpack wheel, compile to pyc, remove .py, and repack
        unpack_dir = tempfile.mkdtemp()
        with zipfile.ZipFile(src_wheel, "r") as z:
            z.extractall(unpack_dir)

        # Compile all .py to .pyc
        compileall.compile_dir(unpack_dir, force=True, quiet=1)

        # Remove all .py source files for "no source shipped"
        for root, dirs, files in os.walk(unpack_dir):
            for f in files:
                if f.endswith(".py"):
                    os.remove(os.path.join(root, f))


        # Repack into final wheel in dist/
        with zipfile.ZipFile(dest_wheel, "w", zipfile.ZIP_DEFLATED) as z_out:
            for root, dirs, files in os.walk(unpack_dir):
                for file in files:
                    abs_path = os.path.join(root, file)
                    rel_path = os.path.relpath(abs_path, unpack_dir)
                    z_out.write(abs_path, rel_path)

        shutil.rmtree(temp_dist, ignore_errors=True)
        shutil.rmtree(unpack_dir, ignore_errors=True)

    # Verify wheel in dist/
    wheels = [f for f in os.listdir(dist_dir) if f.endswith(".whl")]
    latest_wheel = os.path.join(dist_dir, sorted(wheels)[-1])
    print(f"\nFinal SDK Wheel created: {latest_wheel}")

    with zipfile.ZipFile(latest_wheel, "r") as z:
        namelist = z.namelist()
        print(f"Archive contains {len(namelist)} items:")
        for name in namelist[:10]:
            print(f"  - {name}")

    print("\nSUCCESS: SDK wheel built successfully.")


if __name__ == "__main__":
    build_wheel()
