"""Load our bundled OpenCV without the shared cv2 package's bootstrap state."""
import hashlib
import _imp
import importlib.machinery
import importlib.util
import os
from pathlib import Path, PurePosixPath
import platform
import sys
import tempfile
import zipfile


_dll_handles = []


def _bundled_wheel():
    wheels = sorted((Path(__file__).parent / "wheels").glob("opencv_python_headless-*.whl"))
    if len(wheels) != 1:
        raise ImportError("Image Construction's bundled OpenCV wheel is missing or duplicated. "
                          "Install the complete Image Construction ZIP for your operating system.")
    wheel = wheels[0]
    machine = platform.machine().lower()
    if os.name == "nt":
        compatible = machine in {"amd64", "x86_64"} and wheel.name.endswith("-win_amd64.whl")
    elif platform.system() == "Darwin":
        compatible = machine == "arm64" and wheel.name.endswith("_arm64.whl") and "-macosx_" in wheel.name
    else:
        compatible = False
    if not compatible:
        raise ImportError("This Image Construction ZIP does not match this Blender process's operating system/architecture. "
                          "Install the matching platform ZIP (Apple Silicon requires native ARM Blender).")
    return wheel


def _native_member(archive):
    # Select by Python's extension suffix priority, never by a shared cv2 spec.
    names = set(archive.namelist())
    for suffix in importlib.machinery.EXTENSION_SUFFIXES:
        name = "cv2/cv2" + suffix
        if name in names:
            return name
    raise ImportError("The bundled OpenCV wheel contains no native library compatible with this Blender Python.")


def _extract_bundle(wheel):
    # Content-addressed cache survives restarts; extraction is published atomically.
    # Extract the entire wheel to retain OpenCV's sibling DLL/dylib dependencies.
    with wheel.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    root = Path(tempfile.gettempdir()) / "image_construction_native"
    root.mkdir(parents=True, exist_ok=True)
    target = root / digest
    with zipfile.ZipFile(wheel) as archive:
        native = _native_member(archive)
        files = [info for info in archive.infolist() if not info.is_dir()]
        for info in files:
            path = PurePosixPath(info.filename)
            if path.is_absolute() or ".." in path.parts or "\\" in info.filename or ":" in info.filename:
                raise ImportError("Unsafe path in Image Construction's OpenCV wheel.")

        def complete(directory):
            try:
                return ((directory / ".complete").read_text() == digest and
                        all((directory / info.filename).is_file() and
                            (directory / info.filename).stat().st_size == info.file_size for info in files))
            except OSError:
                return False

        if not complete(target):
            staging = Path(tempfile.mkdtemp(prefix=digest[:12] + "-", dir=root))
            archive.extractall(staging)
            (staging / ".complete").write_text(digest)
            try:
                staging.rename(target)
            except OSError:
                # Another Blender may have published it, or an interrupted/cleared
                # cache may still exist. Never remove a library loaded by a process.
                target = target if complete(target) else staging
        return target, target / native


def load_native():
    wheel = _bundled_wheel()
    try:
        root, binary = _extract_bundle(wheel)
        if hasattr(os, "add_dll_directory"):
            for directory in (root / "cv2", root / "opencv_python_headless.libs", root / "x64" / "vc17" / "bin"):
                if directory.is_dir():
                    _dll_handles.append(os.add_dll_directory(str(directory)))
        # OpenCV requires the literal name cv2 and registers its submodules.
        # Isolate that initialization and restore the complete shared namespace.
        _imp.acquire_lock()
        saved = {name: value for name, value in list(sys.modules.items())
                 if name == "cv2" or name.startswith("cv2.")}
        try:
            for name in saved:
                del sys.modules[name]
            spec = importlib.util.spec_from_file_location("cv2", binary)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        finally:
            for name in list(sys.modules):
                if name == "cv2" or name.startswith("cv2."):
                    del sys.modules[name]
            sys.modules.update(saved)
            _imp.release_lock()
    except (OSError, zipfile.BadZipFile, ImportError) as error:
        raise ImportError("Image Construction could not load its bundled OpenCV library: " + str(error)) from error


# Preserve other add-ons' cv2 modules, search paths and bootstrap flags.
cv2 = load_native()
