"""Project keys for one physical directory, independent of the Python version."""

import os
from pathlib import Path


def keys(path, kind="dir"):
    info = Path(path).stat()
    birth = getattr(info, "st_birthtime_ns", info.st_ctime_ns if os.name == "nt" else 0)
    pairs = [(info.st_dev, info.st_ino)]
    if os.name == "nt":
        pairs = windows_ids(path, pairs[0])
    return tuple(f"{kind}:{volume}:{inode}:{birth}:{path}" for volume, inode in pairs)


def windows_ids(path, observed):
    """Ask the same handle for both identities. Never guess an alias from a path or bit mask."""
    import ctypes as c
    from ctypes import wintypes as w

    class FileId(c.Structure):
        _fields_ = [("volume", c.c_ulonglong), ("identifier", w.BYTE * 16)]

    class FileInfo(c.Structure):
        _fields_ = [
            ("attributes", w.DWORD),
            ("times", w.FILETIME * 3),
            ("volume", w.DWORD),
            ("sizeHigh", w.DWORD),
            ("sizeLow", w.DWORD),
            ("links", w.DWORD),
            ("high", w.DWORD),
            ("low", w.DWORD),
        ]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    open_dir = kernel.CreateFileW
    open_dir.restype = w.HANDLE
    open_dir.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    file_name = path
    if not path.startswith("\\\\?\\"):
        file_name = "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path
    # Query metadata only. Share read, write and delete; OPEN_EXISTING, BACKUP_SEMANTICS.
    handle = open_dir(file_name, 0, 7, None, 3, 0x02000000, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    handle = w.HANDLE(handle)
    try:
        ids = []
        # Python 3.12+ can expose the 64-bit volume serial and 128-bit file ID.
        new = FileId()
        if kernel.GetFileInformationByHandleEx(handle, 18, c.byref(new), c.sizeof(new)):
            inode = int.from_bytes(bytes(new.identifier), "little")
            if inode:
                ids.append((new.volume, inode))
        old = FileInfo()
        if kernel.GetFileInformationByHandle(handle, c.byref(old)):
            ids.append((old.volume, (old.high << 32) | old.low))
        if observed not in ids:
            raise OSError("directory identity changed during lookup")
        return list(dict.fromkeys(ids))
    finally:
        kernel.CloseHandle(handle)
