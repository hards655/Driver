"""Read-only SetupAPI matching against an existing device, no driver staging."""
import ctypes as c
from ctypes import wintypes as w
import uuid
from pathlib import Path
D=w.DWORD;P=c.c_void_p;U=c.c_size_t;W=w.WCHAR
class Guid(c.Structure):
    _fields_=[('a',D),('b',w.WORD),('d',w.WORD),('e',c.c_ubyte*8)]
class Device(c.Structure):
    _fields_=[('size',D),('guid',Guid),('devinst',D),('reserved',U)]
class Params(c.Structure):
    _fields_=[('size',D),('flags',D),('flagsEx',D),('parent',P),('callback',P),
              ('context',P),('queue',P),('classReserved',U),('reserved',D),('path',W*260)]
class Driver(c.Structure):
    _fields_=[('size',D),('type',D),('reserved',U),('description',W*256),
              ('manufacturer',W*256),('provider',W*256),('date',w.FILETIME),('version',c.c_uint64)]
class Rank(c.Structure):
    _fields_=[('size',D),('rank',D),('flags',D),('private',U),('reserved',D)]
class Key(c.Structure):
    _fields_=[('guid',Guid),('pid',D)]
def sized(t):
    v=t();v.size=c.sizeof(t);return v
def filetime(t):return (t.dwHighDateTime<<32)|t.dwLowDateTime
def unpack_version(v):return tuple((v>>shift)&65535 for shift in (48,32,16,0))
def windows_prefers(rank,date,version,installed_rank,installed_date,installed_version):
    """Windows driver selection order: lower rank, then newer date, then higher version.
    Returns True/False, or None when the installed driver data is incomplete."""
    if installed_rank is None or installed_date is None or installed_version is None:return None
    if rank!=installed_rank:return rank<installed_rank
    if date!=installed_date:return date>installed_date
    return version>installed_version
def compare(rank,date,version,installed_rank,installed_date,installed_version,same_vendor=True,generic_installed=False):
    """Status of a candidate package for an installed device.
    same_vendor: candidate and installed driver come from the same vendor, so
    numeric versions are comparable.  generic_installed: the device runs a
    Microsoft inbox (class/generic) driver, where vendor versions are not
    numerically comparable and Windows ranking decides."""
    prefers=windows_prefers(rank,date,version,installed_rank,installed_date,installed_version)
    if same_vendor:
        if installed_version is None:return 'unknown'
        # Never recommend numeric downgrades even if Windows would prefer the package.
        if version<=installed_version:return 'current'
        if prefers is None:return 'outdated' if installed_rank is None and installed_date is None else 'unknown'
        # pnputil would stage but not select a package Windows ranks lower.
        return 'outdated' if prefers else 'unknown'
    if generic_installed:
        if prefers is None:return 'outdated' if installed_rank is None or rank<installed_rank else 'unknown'
        return 'outdated' if prefers else 'current'
    return 'unknown'
def query(instance,files):
    """Returns installed rank/date and best Windows match for each local INF."""
    api=c.WinDLL('setupapi',use_last_error=True)
    def fn(name,result,args):
        f=getattr(api,name);f.restype=result;f.argtypes=args;return f
    create=fn('SetupDiCreateDeviceInfoList',P,[P,P])
    destroy=fn('SetupDiDestroyDeviceInfoList',w.BOOL,[P])
    open_dev=fn('SetupDiOpenDeviceInfoW',w.BOOL,[P,w.LPCWSTR,P,D,P])
    prop=fn('SetupDiGetDevicePropertyW',w.BOOL,[P,P,P,P,P,D,P,D])
    get_params=fn('SetupDiGetDeviceInstallParamsW',w.BOOL,[P,P,P])
    set_params=fn('SetupDiSetDeviceInstallParamsW',w.BOOL,[P,P,P])
    build=fn('SetupDiBuildDriverInfoList',w.BOOL,[P,P,D])
    enum=fn('SetupDiEnumDriverInfoW',w.BOOL,[P,P,D,D,P])
    ranker=fn('SetupDiGetDriverInstallParamsW',w.BOOL,[P,P,P,P])
    clear=fn('SetupDiDestroyDriverInfoList',w.BOOL,[P,P,D])
    h=create(None,None)
    if not h or h==c.c_void_p(-1).value:raise c.WinError(c.get_last_error())
    dev=sized(Device);out=[];errors=[]
    try:
        if not open_dev(h,instance,None,0,c.byref(dev)):raise c.WinError(c.get_last_error())
        def property_value(pid,t,typ):
            k=Key(Guid.from_buffer_copy(uuid.UUID('a8b865dd-2e3d-4094-ad97-e593a70c75d6').bytes_le),pid)
            value=t();kind=D();need=D()
            if prop(h,c.byref(dev),c.byref(k),c.byref(kind),c.byref(value),c.sizeof(value),c.byref(need),0) and kind.value==typ:
                return value.value
        installed_rank=property_value(14,D,7)
        installed_date=property_value(2,c.c_uint64,16)
        for path in files:
            p=Path(path).resolve()
            if len(str(p))>=260:errors.append(p.name+': шлях >=260 символів');continue
            params=sized(Params)
            if not get_params(h,c.byref(dev),c.byref(params)):raise c.WinError(c.get_last_error())
            params.flags|=0x10000|0x800000 # DI_ENUMSINGLEINF | DI_QUIETINSTALL
            params.flagsEx|=0x800 # DI_FLAGSEX_ALLOWEXCLUDEDDRVS
            params.path=str(p)
            if not set_params(h,c.byref(dev),c.byref(params)):raise c.WinError(c.get_last_error())
            try:
                if not build(h,c.byref(dev),2):
                    err=c.get_last_error()
                    if err not in (0xe0000228,0x800f0228):errors.append(f'{p.name}: BuildDriverInfoList 0x{err:08X}')
                    continue # SPDIT_COMPATDRIVER
                for i in range(256):
                    drv=sized(Driver)
                    if not enum(h,c.byref(dev),2,i,c.byref(drv)):
                        err=c.get_last_error()
                        if err!=259:errors.append(f'{p.name}: EnumDriverInfo 0x{err:08X}')
                        break
                    rank=sized(Rank)
                    if ranker(h,c.byref(dev),c.byref(drv),c.byref(rank)):
                        out.append((rank.rank,filetime(drv.date),unpack_version(drv.version),p,drv.provider))
                    else:errors.append(f'{p.name}: GetDriverInstallParams 0x{c.get_last_error():08X}')
            finally:clear(h,c.byref(dev),2)
        # Packages often hold INFs for other architectures or devices; an error on
        # one of them must not hide a compatible INF found in another.
        if errors and not out:raise RuntimeError('; '.join(errors[:4]))
        return installed_rank,installed_date,out
    finally:destroy(h)
