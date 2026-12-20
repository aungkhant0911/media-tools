import ctypes as ct
from collections import deque
from ctypes import wintypes as wt
from uuid import UUID

from windows_drop import GUID, HRESULT, POINTER, QueryInterface, Reference, method_address, ole


POSITION_TYPE = GUID()  # MFP_POSITIONTYPE_100NS
TICKS_PER_SECOND = 10_000_000
VT_I8 = 20
CALLBACK_IIDS = {
    UUID("00000000-0000-0000-c000-000000000046").bytes_le,
    UUID("766c8ffb-5fdb-4fea-a28d-b912996f51bd").bytes_le,
}

# Events and interface slots from the Windows SDK's mfplay.h.
PLAY, PAUSE, STOP, POSITION_SET = range(4)
MEDIA_ITEM_SET = 6
ERROR = 10
PLAYBACK_ENDED = 11


class PropVariant(ct.Structure):
    _fields_ = [("type", wt.WORD), ("reserved", wt.WORD * 3), ("value", ct.c_int64),
                ("padding", POINTER)]


class EventHeader(ct.Structure):
    _fields_ = [("kind", ct.c_int), ("status", HRESULT)]


MediaEvent = ct.WINFUNCTYPE(None, POINTER, ct.POINTER(EventHeader))


class CallbackTable(ct.Structure):
    _fields_ = [("query", QueryInterface), ("add_ref", Reference), ("release", Reference), ("event", MediaEvent)]


class CallbackInterface(ct.Structure):
    _fields_ = [("methods", ct.POINTER(CallbackTable))]


def check_result(result, operation):
    if result < 0:
        raise OSError(f"{operation} failed (0x{result & 0xFFFFFFFF:08X}).")


class WindowsPlayer:
    def __init__(self, hwnd, source):
        self.events = deque()
        self.references = 1
        self.player = POINTER()
        self.callback_table = CallbackTable(QueryInterface(self.query), Reference(self.add_ref),
                                            Reference(self.release), MediaEvent(self.receive_event))
        self.callback = CallbackInterface(ct.pointer(self.callback_table))
        create = ct.WinDLL("mfplay").MFPCreateMediaPlayer
        create.argtypes = [wt.LPCWSTR, wt.BOOL, wt.DWORD, POINTER, wt.HWND, ct.POINTER(POINTER)]
        create.restype = HRESULT
        check_result(ole.OleInitialize(None), "Initialize Windows media playback")
        try:
            result = create(str(source), False, 0, ct.byref(self.callback), hwnd, ct.byref(self.player))
            check_result(result, "Open video for playback")
        except OSError:
            ole.OleUninitialize()
            raise

    def query(self, this, iid, out):
        if bytes(iid.contents) in CALLBACK_IIDS:
            out[0] = this
            self.add_ref(this)
            return 0
        out[0] = None
        return -2147467262  # E_NOINTERFACE

    def add_ref(self, _):
        self.references += 1
        return self.references

    def release(self, _):
        self.references -= 1
        return self.references

    def receive_event(self, _, event):
        header = event.contents
        self.events.append((header.kind, header.status))

    def call(self, slot, types=(), arguments=(), result_type=HRESULT):
        method = ct.WINFUNCTYPE(result_type, POINTER, *types)(method_address(self.player, slot))
        return method(self.player, *arguments)

    def play(self):
        check_result(self.call(3), "Play video")

    def pause(self):
        check_result(self.call(4), "Pause video")

    def seek(self, seconds):
        value = PropVariant(type=VT_I8, value=round(seconds * TICKS_PER_SECOND))
        result = self.call(7, (ct.POINTER(GUID), ct.POINTER(PropVariant)), (ct.byref(POSITION_TYPE), ct.byref(value)))
        check_result(result, "Seek video")

    def position(self):
        value = PropVariant()
        result = self.call(8, (ct.POINTER(GUID), ct.POINTER(PropVariant)), (ct.byref(POSITION_TYPE), ct.byref(value)))
        return value.value / TICKS_PER_SECOND if result >= 0 and value.type == VT_I8 else None

    def has_video_output(self):
        size = wt.SIZE()
        result = self.call(25, (ct.POINTER(wt.SIZE), ct.POINTER(wt.SIZE)), (ct.byref(size), None))
        return result >= 0 and size.cx > 0 and size.cy > 0

    def repaint(self):
        self.call(32)

    def close(self):
        if self.player:
            self.call(38)
            self.call(2, result_type=wt.ULONG)
            self.player = POINTER()
            ole.OleUninitialize()
