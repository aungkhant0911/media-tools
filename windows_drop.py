import ctypes as ct
from ctypes import wintypes as wt
from uuid import UUID


# Windows Explorer sends drag feedback through IDropTarget on the UI thread.
HRESULT = ct.c_long
POINTER = ct.c_void_p
DWORD_POINTER = ct.POINTER(wt.DWORD)
GUID = ct.c_ubyte * 16
SUPPORTED_IIDS = {
    UUID("00000000-0000-0000-c000-000000000046").bytes_le,  # IUnknown
    UUID("00000122-0000-0000-c000-000000000046").bytes_le,  # IDropTarget
}
COPY = 1
NO_EFFECT = 0
CF_HDROP = 15
TYMED_HGLOBAL = 1


class FormatEtc(ct.Structure):
    _fields_ = [
        ("format", wt.WORD), ("target_device", POINTER), ("aspect", wt.DWORD),
        ("index", wt.LONG), ("medium", wt.DWORD),
    ]


class StorageMedium(ct.Structure):
    _fields_ = [("type", wt.DWORD), ("handle", POINTER), ("owner", POINTER)]


FILE_FORMAT = FormatEtc(CF_HDROP, None, 1, -1, TYMED_HGLOBAL)
QueryInterface = ct.WINFUNCTYPE(HRESULT, POINTER, ct.POINTER(GUID), ct.POINTER(POINTER))
Reference = ct.WINFUNCTYPE(wt.ULONG, POINTER)
DragEnter = ct.WINFUNCTYPE(HRESULT, POINTER, POINTER, wt.DWORD, wt.POINT, DWORD_POINTER)
DragOver = ct.WINFUNCTYPE(HRESULT, POINTER, wt.DWORD, wt.POINT, DWORD_POINTER)
DragLeave = ct.WINFUNCTYPE(HRESULT, POINTER)
GetData = ct.WINFUNCTYPE(HRESULT, POINTER, ct.POINTER(FormatEtc), ct.POINTER(StorageMedium))
QueryGetData = ct.WINFUNCTYPE(HRESULT, POINTER, ct.POINTER(FormatEtc))


class DropVTable(ct.Structure):
    _fields_ = [
        ("QueryInterface", QueryInterface), ("AddRef", Reference), ("Release", Reference),
        ("DragEnter", DragEnter), ("DragOver", DragOver), ("DragLeave", DragLeave), ("Drop", DragEnter),
    ]


class DropInterface(ct.Structure):
    _fields_ = [("methods", ct.POINTER(DropVTable))]


ole = ct.WinDLL("ole32")
ole.OleInitialize.argtypes = [POINTER]
ole.OleInitialize.restype = HRESULT
ole.OleUninitialize.argtypes = []
ole.OleUninitialize.restype = None
ole.RegisterDragDrop.argtypes = [wt.HWND, POINTER]
ole.RegisterDragDrop.restype = HRESULT
ole.RevokeDragDrop.argtypes = [wt.HWND]
ole.RevokeDragDrop.restype = HRESULT
ole.ReleaseStgMedium.argtypes = [ct.POINTER(StorageMedium)]
ole.ReleaseStgMedium.restype = None
drag_query_file = ct.WinDLL("shell32").DragQueryFileW
drag_query_file.argtypes = [POINTER, wt.UINT, wt.LPWSTR, wt.UINT]
drag_query_file.restype = wt.UINT


def method_address(interface, slot):
    return ct.cast(interface, ct.POINTER(ct.POINTER(POINTER))).contents[slot]


def dropped_file(data):
    medium = StorageMedium()
    get_data = GetData(method_address(data, 3))
    if get_data(data, ct.byref(FILE_FORMAT), ct.byref(medium)) < 0:
        return None
    try:
        if medium.type != TYMED_HGLOBAL or drag_query_file(medium.handle, 0xFFFFFFFF, None, 0) != 1:
            return None
        length = drag_query_file(medium.handle, 0, None, 0)
        if length:
            name = ct.create_unicode_buffer(length + 1)
            if drag_query_file(medium.handle, 0, name, len(name)):
                return name.value
        return None
    finally:
        ole.ReleaseStgMedium(ct.byref(medium))


class FileDropTarget:
    def __init__(self, widget, can_accept, on_hover, on_drop, additional_widgets=()):
        self.widget = widget
        self.can_accept = can_accept
        self.on_hover = on_hover
        self.on_drop = on_drop
        self.references = 1
        self.has_files = False
        self.hovering = False
        self.shown_hover = False
        self.pending_file = None
        self.windows = []
        self.methods = DropVTable(
            QueryInterface(self.query_interface), Reference(self.add_ref), Reference(self.release),
            DragEnter(self.enter), DragOver(self.over), DragLeave(self.leave), DragEnter(self.drop),
        )
        self.interface = DropInterface(ct.pointer(self.methods))
        result = ole.OleInitialize(None)
        self.check_result(result, "OleInitialize")
        try:
            for surface in (widget, *additional_widgets):
                hwnd = surface.winfo_id()
                result = ole.RegisterDragDrop(hwnd, ct.byref(self.interface))
                self.check_result(result, "RegisterDragDrop")
                self.windows.append(hwnd)
        except OSError:
            self.revoke_windows()
            ole.OleUninitialize()
            raise
        self.poll_handle = self.widget.after(20, self.dispatch)

    @staticmethod
    def check_result(result, operation):
        if result < 0:
            raise OSError(f"{operation} failed (0x{result & 0xFFFFFFFF:08X}).")

    def close(self):
        if self.windows:
            self.widget.after_cancel(self.poll_handle)
            self.revoke_windows()
            ole.OleUninitialize()

    def revoke_windows(self):
        for hwnd in self.windows:
            ole.RevokeDragDrop(hwnd)
        self.windows.clear()

    def query_interface(self, this, iid, out):
        if bytes(iid.contents) in SUPPORTED_IIDS:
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

    def dispatch(self):
        # OLE can call into Python while Tk is dispatching a native message.
        # Update widgets from a Tk event after the native callback has returned.
        self.poll_handle = self.widget.after(20, self.dispatch)
        if self.hovering != self.shown_hover:
            self.shown_hover = self.hovering
            self.on_hover(self.shown_hover)
        if self.pending_file is not None:
            path, self.pending_file = self.pending_file, None
            self.on_drop(path)

    def enter(self, this, data, keys, point, effect):
        self.has_files = QueryGetData(method_address(data, 5))(data, ct.byref(FILE_FORMAT)) == 0
        return self.over(this, keys, point, effect)

    def over(self, _this, _keys, _point, effect):
        accepted = bool(self.has_files and effect[0] & COPY and self.pending_file is None and self.can_accept())
        effect[0] = COPY if accepted else NO_EFFECT
        self.hovering = accepted
        return 0

    def leave(self, _):
        self.has_files = False
        self.hovering = False
        return 0

    def drop(self, this, data, _keys, _point, effect):
        accepted = self.has_files and effect[0] & COPY and self.pending_file is None and self.can_accept()
        effect[0] = NO_EFFECT
        self.leave(this)
        if accepted:
            path = dropped_file(data)
            if path:
                self.pending_file = path
                effect[0] = COPY
        return 0
