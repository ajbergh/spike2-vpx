"""The SD-card cache folder and safe handling of app-owned files."""

import ctypes
from pathlib import Path
import stat
import struct


NATIVE_CACHE_NAME = "SPIKE2-VPX-SD-Cache"
NATIVE_CACHE_SETTING = "native_cache_parent"


def native_image_dir(data, settings):
    parent = settings.get(NATIVE_CACHE_SETTING)
    if isinstance(parent, str) and Path(parent).is_absolute():
        return Path(parent) / NATIVE_CACHE_NAME
    return data / "images"


def plain_directory(path):
    """Check each component before copying or removing app-owned files."""
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISDIR(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise RuntimeError(f"Cannot safely use the redirected or invalid folder {component}.")
    return True


def cached_raw_files(directory):
    return sorted(path for path in directory.iterdir()
                  if path.suffix.casefold() == ".raw" and not path.is_symlink() and path.is_file())


def set_sparse(file, *, unused=None):
    """Mark a Windows file sparse, or deallocate unused byte ranges in a sparse file."""
    import msvcrt
    from ctypes import wintypes

    device_io = ctypes.WinDLL("kernel32", use_last_error=True).DeviceIoControl
    device_io.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                          ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
    device_io.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(file.fileno())
    returned = wintypes.DWORD()
    if unused is None:
        if not device_io(handle, 0x900C4, None, 0, None, 0, ctypes.byref(returned), None):  # FSCTL_SET_SPARSE
            raise ctypes.WinError(ctypes.get_last_error())
        return
    for start, end in unused:
        bounds = struct.pack("<qq", start, end)
        if not device_io(handle, 0x980C8, bounds, len(bounds), None, 0, ctypes.byref(returned), None):
            raise ctypes.WinError(ctypes.get_last_error())  # FSCTL_SET_ZERO_DATA
