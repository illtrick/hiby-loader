"""Safely eject a removable drive on Windows (lock -> dismount -> eject).
The Win32 calls are injectable so the guard logic is unit-testable."""
from __future__ import annotations
import ctypes
import re
import time

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value

FSCTL_LOCK_VOLUME = 0x00090018
FSCTL_DISMOUNT_VOLUME = 0x00090020
IOCTL_STORAGE_MEDIA_REMOVAL = 0x002D4804
IOCTL_STORAGE_EJECT_MEDIA = 0x002D4808

DRIVE_REMOVABLE = 2

_LETTER = re.compile(r"^[A-Za-z]:$")


class EjectError(RuntimeError):
    pass


def drive_type(drive: str) -> int:
    """DRIVE_REMOVABLE == 2. drive like 'E:'."""
    return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")


def is_removable(drive: str) -> bool:
    try:
        return drive_type(drive) == DRIVE_REMOVABLE
    except Exception:
        return False


def eject_drive(drive: str, *, _k32=None, _type_fn=None, _sleep=time.sleep) -> None:
    """Safely remove `drive` ('E:'). Raises EjectError with a user-facing
    message on any failure."""
    if not _LETTER.match(drive or ""):
        raise EjectError(f"not a drive letter: {drive!r}")
    type_fn = _type_fn or drive_type
    if type_fn(drive) != DRIVE_REMOVABLE:
        raise EjectError(f"{drive} is not a removable drive — not ejecting.")
    k32 = _k32 or ctypes.windll.kernel32

    handle = k32.CreateFileW(rf"\\.\{drive}", GENERIC_READ | GENERIC_WRITE,
                             FILE_SHARE_READ | FILE_SHARE_WRITE, None,
                             OPEN_EXISTING, 0, None)
    if handle == INVALID_HANDLE or handle is None:
        raise EjectError(f"could not open {drive} (is it still present?)")
    try:
        returned = ctypes.c_ulong(0)

        def ioctl(code, inbuf=None, insize=0) -> bool:
            return bool(k32.DeviceIoControl(handle, code, inbuf, insize,
                                            None, 0, ctypes.byref(returned), None))

        locked = False
        for _ in range(6):                 # apps may hold handles briefly
            if ioctl(FSCTL_LOCK_VOLUME):
                locked = True
                break
            _sleep(0.3)
        if not locked:
            raise EjectError(f"{drive} is busy — close anything using the Micro SD Card and try again.")
        if not ioctl(FSCTL_DISMOUNT_VOLUME):
            raise EjectError(f"could not dismount {drive}.")
        allow = ctypes.c_ubyte(0)          # PreventMediaRemoval = FALSE
        ioctl(IOCTL_STORAGE_MEDIA_REMOVAL, ctypes.byref(allow), 1)
        if not ioctl(IOCTL_STORAGE_EJECT_MEDIA):
            raise EjectError(f"Windows refused to eject {drive}.")
    finally:
        k32.CloseHandle(handle)
