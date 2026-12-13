"""Enumerate present device instances and their ordered ID lists using SetupAPI."""
import ctypes as c
from ctypes import wintypes as w

from winmatch import Device, sized


def read_devices():
    api = c.WinDLL('setupapi', use_last_error=True)
    def bind(name, result, *args):
        fn = getattr(api, name)
        fn.restype, fn.argtypes = result, args
        return fn

    ptr = c.c_void_p
    get_set = bind('SetupDiGetClassDevsW', ptr, ptr, w.LPCWSTR, ptr, w.DWORD)
    enum = bind('SetupDiEnumDeviceInfo', w.BOOL, ptr, w.DWORD, ptr)
    instance_id = bind('SetupDiGetDeviceInstanceIdW', w.BOOL, ptr, ptr, w.LPWSTR, w.DWORD, ptr)
    prop = bind('SetupDiGetDeviceRegistryPropertyW', w.BOOL, ptr, ptr, w.DWORD, ptr, ptr, w.DWORD, ptr)
    destroy = bind('SetupDiDestroyDeviceInfoList', w.BOOL, ptr)
    present, all_classes = 0x02, 0x04
    handle = get_set(None, None, None, present | all_classes)
    if handle == ptr(-1).value:
        raise c.WinError(c.get_last_error())

    def strings(dev, key):
        size, kind = w.DWORD(), w.DWORD()
        prop(handle, c.byref(dev), key, c.byref(kind), None, 0, c.byref(size))
        if not size.value:
            return []
        buf = c.create_string_buffer(size.value)
        if not prop(handle, c.byref(dev), key, c.byref(kind), buf, len(buf), c.byref(size)):
            return []
        if kind.value not in (1, 7):  # REG_SZ / REG_MULTI_SZ
            return []
        return [s for s in buf.raw[:size.value].decode('utf-16-le').split('\0') if s]

    records = []
    try:
        index = 0
        while True:
            dev = sized(Device)
            if not enum(handle, index, c.byref(dev)):
                error = c.get_last_error()
                if error == 259:
                    break
                raise c.WinError(error)
            index += 1
            ident = c.create_unicode_buffer(201)  # MAX_DEVICE_ID_LEN + terminator
            if not instance_id(handle, c.byref(dev), ident, len(ident), None):
                continue  # The device may have been unplugged during enumeration.
            records.append(dict(Instance=ident.value, Ids=strings(dev, 1),
                                CompatibleIds=strings(dev, 2), NativeMatch=True,
                                Name=next(iter(strings(dev, 12) or strings(dev, 0)), ident.value)))
    finally:
        destroy(handle)
    return records


def merge_ids(rows, native):
    devices = {r['Instance'].casefold(): r for r in rows if r.get('Instance')}
    for item in native:
        row = devices.setdefault(item['Instance'].casefold(), item.copy())
        for field in ('Ids', 'CompatibleIds'):
            if item[field]:
                row[field] = item[field]
    return list(devices.values())
