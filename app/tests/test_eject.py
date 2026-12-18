import pytest
from hibyloader.eject import EjectError, eject_drive, DRIVE_REMOVABLE

def test_rejects_non_drive_paths():
    for bad in ["E:\\", "E", "", "C:\\Users", None]:
        with pytest.raises(EjectError):
            eject_drive(bad, _type_fn=lambda d: DRIVE_REMOVABLE)

def test_rejects_fixed_drive():
    with pytest.raises(EjectError, match="not a removable drive"):
        eject_drive("C:", _type_fn=lambda d: 3)   # DRIVE_FIXED

class FakeK32:
    """Happy-path fake kernel32."""
    def __init__(self, lock_fails=0):
        self.calls = []
        self.lock_fails = lock_fails
    def CreateFileW(self, *a): return 42
    def CloseHandle(self, h): self.calls.append("close")
    def DeviceIoControl(self, h, code, *a):
        self.calls.append(code)
        if code == 0x00090018 and self.lock_fails > 0:   # FSCTL_LOCK_VOLUME
            self.lock_fails -= 1
            return 0
        return 1

def test_happy_path_sequence():
    k = FakeK32()
    eject_drive("E:", _k32=k, _type_fn=lambda d: DRIVE_REMOVABLE, _sleep=lambda s: None)
    assert [c for c in k.calls if c != "close"] == [
        0x00090018, 0x00090020, 0x002D4804, 0x002D4808]
    assert k.calls[-1] == "close"

def test_lock_retries_then_succeeds():
    k = FakeK32(lock_fails=2)
    eject_drive("E:", _k32=k, _type_fn=lambda d: DRIVE_REMOVABLE, _sleep=lambda s: None)
    assert k.calls.count(0x00090018) == 3

def test_busy_after_retries():
    k = FakeK32(lock_fails=99)
    with pytest.raises(EjectError, match="busy"):
        eject_drive("E:", _k32=k, _type_fn=lambda d: DRIVE_REMOVABLE, _sleep=lambda s: None)
    assert k.calls[-1] == "close"                      # handle always released
