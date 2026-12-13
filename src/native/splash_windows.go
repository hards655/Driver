//go:build windows

package main

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

var gdi = syscall.NewLazyDLL("gdi32.dll")
var startup struct {
	sync.Mutex
	stage       string
	percent     int
	lines       []string
	log, status string
	last        string
	start       time.Time
}

func initStartup() {
	startup.start = time.Now()
	root, err := os.UserCacheDir()
	if err != nil {
		root = os.TempDir()
	}
	root = filepath.Join(root, "DriverFinder", "Logs")
	if os.MkdirAll(root, 0700) == nil {
		startup.log = filepath.Join(root, fmt.Sprintf("startup-%s-%d.log", time.Now().Format("20060102-150405"), os.Getpid()))
	}
}
func stage(percent int, msg string) {
	startup.Lock()
	defer startup.Unlock()
	startup.percent = percent
	startup.stage = msg
	line := time.Now().Format("15:04:05") + "  " + msg
	startup.lines = append(startup.lines, line)
	if len(startup.lines) > 3 {
		startup.lines = startup.lines[len(startup.lines)-3:]
	}
	if startup.log != "" {
		if f, e := os.OpenFile(startup.log, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600); e == nil {
			fmt.Fprintln(f, line)
			f.Close()
		}
	}
}
func pollStage() {
	startup.Lock()
	p, last := startup.status, startup.last
	startup.Unlock()
	if p == "" {
		return
	}
	b, e := os.ReadFile(p)
	if e != nil || len(b) > 4096 || string(b) == last {
		return
	}
	parts := strings.SplitN(string(b), "|", 2)
	if len(parts) != 2 {
		return
	}
	n, e := strconv.Atoi(parts[0])
	if e != nil || n < 0 || n > 100 {
		return
	}
	startup.Lock()
	startup.last = string(b)
	startup.Unlock()
	startup.Lock()
    startup.percent = n
    startup.stage = strings.TrimSpace(parts[1])
    startup.lines = append(startup.lines, time.Now().Format("15:04:05")+"  "+startup.stage)
    if len(startup.lines)>3 { startup.lines = startup.lines[len(startup.lines)-3:] }
    startup.Unlock()
}
func statusFile(path string) { startup.Lock(); startup.status = path; startup.Unlock() }
func logPath() string        { startup.Lock(); defer startup.Unlock(); return startup.log }

type rect struct{ Left, Top, Right, Bottom int32 }
type point struct{ X, Y int32 }
type msg struct {
	Hwnd           uintptr
	Message        uint32
	WParam, LParam uintptr
	Time           uint32
	Pt             point
	Private        uint32
}
type paintStruct struct {
	HDC                uintptr
	Erase              int32
	Paint              rect
	Restore, IncUpdate int32
	Reserved           [32]byte
}
type wndClass struct {
	Size, Style                                                uint32
	Proc                                                       uintptr
	ClsExtra, WndExtra                                         int32
	Instance, Icon, Cursor, Background, Menu, Class, SmallIcon uintptr
}

func wide(s string) *uint16         { p, _ := syscall.UTF16PtrFromString(s); return p }
func color(r, g, b uintptr) uintptr { return r | g<<8 | b<<16 }
func fill(hdc uintptr, r rect, c uintptr) {
	b, _, _ := gdi.NewProc("CreateSolidBrush").Call(c)
	user.NewProc("FillRect").Call(hdc, uintptr(unsafe.Pointer(&r)), b)
	gdi.NewProc("DeleteObject").Call(b)
}
func label(hdc uintptr, s string, x, y, w, h int32, size, weight int, c uintptr) {
	f, _, _ := gdi.NewProc("CreateFontW").Call(uintptr(-size), 0, 0, 0, uintptr(weight), 0, 0, 0, 1, 0, 0, 5, 0, uintptr(unsafe.Pointer(wide("Segoe UI"))))
	old, _, _ := gdi.NewProc("SelectObject").Call(hdc, f)
	gdi.NewProc("SetBkMode").Call(hdc, 1)
	gdi.NewProc("SetTextColor").Call(hdc, c)
	r := rect{x, y, x + w, y + h}
	p, _ := syscall.UTF16PtrFromString(s)
	user.NewProc("DrawTextW").Call(hdc, uintptr(unsafe.Pointer(p)), ^uintptr(0), uintptr(unsafe.Pointer(&r)), 0x00000800|0x00000020|0x00008000)
	gdi.NewProc("SelectObject").Call(hdc, old)
	gdi.NewProc("DeleteObject").Call(f)
}

var splashIcon uintptr

func paintSplash(hwnd uintptr) {
	var ps paintStruct
	dc, _, _ := user.NewProc("BeginPaint").Call(hwnd, uintptr(unsafe.Pointer(&ps)))
	defer user.NewProc("EndPaint").Call(hwnd, uintptr(unsafe.Pointer(&ps)))
	var r rect
	user.NewProc("GetClientRect").Call(hwnd, uintptr(unsafe.Pointer(&r)))
	// Double buffering keeps the progress display flicker-free.
	mem, _, _ := gdi.NewProc("CreateCompatibleDC").Call(dc)
	bmp, _, _ := gdi.NewProc("CreateCompatibleBitmap").Call(dc, uintptr(r.Right), uintptr(r.Bottom))
	old, _, _ := gdi.NewProc("SelectObject").Call(mem, bmp)
	defer func() {
		gdi.NewProc("BitBlt").Call(dc, 0, 0, uintptr(r.Right), uintptr(r.Bottom), mem, 0, 0, 0x00CC0020)
		gdi.NewProc("SelectObject").Call(mem, old)
		gdi.NewProc("DeleteObject").Call(bmp)
		gdi.NewProc("DeleteDC").Call(mem)
	}()
	startup.Lock()
	n, s, lines, elapsed := startup.percent, startup.stage, append([]string(nil), startup.lines...), time.Since(startup.start)
	startup.Unlock()
	fill(mem, r, color(17, 19, 22))
	fill(mem, rect{0, 0, r.Right, 4}, color(214, 248, 117))
	if splashIcon != 0 {
		user.NewProc("DrawIconEx").Call(mem, 28, 28, splashIcon, 56, 56, 0, 0, 3)
	}
	label(mem, "Driver finder", 100, 25, 400, 37, 29, 700, color(239, 242, 245))
	label(mem, "BY FILONENKO V2  /  STARTUP", 102, 65, 400, 20, 13, 600, color(146, 154, 166))
	label(mem, s, 28, 113, r.Right-56, 28, 19, 600, color(239, 242, 245))
	label(mem, fmt.Sprintf("%d%%    ·    %d с", n, int(elapsed.Seconds())), 28, 145, r.Right-56, 20, 14, 400, color(146, 154, 166))
	fill(mem, rect{28, 178, r.Right - 28, 186}, color(48, 53, 59))
	fill(mem, rect{28, 178, 28 + int32(n)*(r.Right-56)/100, 186}, color(214, 248, 117))
	fill(mem, rect{28, 207, r.Right - 28, 302}, color(25, 29, 34))
	for i, l := range lines {
		label(mem, l, 40, 216+int32(i)*24, r.Right-80, 22, 13, 400, color(180, 187, 196))
	}
	label(mem, "Журнал: %LOCALAPPDATA%\\DriverFinder\\Logs", 28, 316, r.Right-56, 20, 12, 400, color(146, 154, 166))
}
func splashProc(hwnd uintptr, m uint32, w, l uintptr) uintptr {
	switch m {
	case 0x000F:
		paintSplash(hwnd)
		return 0 // WM_PAINT
	case 0x0014:
		return 1 // WM_ERASEBKGND
	case 0x0113: // WM_TIMER
		pollStage()
		startup.Lock()
		n := startup.percent
		startup.Unlock()
		if n == 100 {
			user.NewProc("DestroyWindow").Call(hwnd)
		} else {
			user.NewProc("InvalidateRect").Call(hwnd, 0, 0)
		}
		return 0
	case 0x0010: // WM_CLOSE: hide only, never terminate a driver operation.
		user.NewProc("DestroyWindow").Call(hwnd)
		return 0
	case 0x0002:
		user.NewProc("PostQuitMessage").Call(0)
		return 0
	}
	v, _, _ := user.NewProc("DefWindowProcW").Call(hwnd, uintptr(m), w, l)
	return v
}
func splash(done <-chan struct{}) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	// DPI awareness for the standalone startup surface; the real UI remains unchanged.
	user.NewProc("SetProcessDPIAware").Call()
	inst, _, _ := kernel.NewProc("GetModuleHandleW").Call(0)
	splashIcon, _, _ = user.NewProc("LoadIconW").Call(inst, 32512)
	if splashIcon == 0 {
		splashIcon, _, _ = user.NewProc("LoadIconW").Call(0, 32512)
	}
	cursor, _, _ := user.NewProc("LoadCursorW").Call(0, 32512)
	class, _ := syscall.UTF16PtrFromString("DriverFinderStartup070")
	wc := wndClass{Size: uint32(unsafe.Sizeof(wndClass{})), Proc: syscall.NewCallback(splashProc), Instance: inst, Icon: splashIcon, SmallIcon: splashIcon, Cursor: cursor, Class: uintptr(unsafe.Pointer(class))}
	if v, _, _ := user.NewProc("RegisterClassExW").Call(uintptr(unsafe.Pointer(&wc))); v == 0 {
		return
	}
	sw, _, _ := user.NewProc("GetSystemMetrics").Call(0)
	sh, _, _ := user.NewProc("GetSystemMetrics").Call(1)
	const width, height = 560, 390
	hwnd, _, _ := user.NewProc("CreateWindowExW").Call(0, uintptr(unsafe.Pointer(class)), uintptr(unsafe.Pointer(wide("Driver finder by Filonenko v2 — запуск"))), 0x80CA0000, (sw-width)/2, (sh-height)/2, width, height, 0, 0, inst, 0)
	runtime.KeepAlive(class)
	if hwnd == 0 {
		return
	}
	user.NewProc("ShowWindow").Call(hwnd, 1)
	user.NewProc("UpdateWindow").Call(hwnd)
	user.NewProc("SetTimer").Call(hwnd, 1, 180, 0)
	go func() { <-done; user.NewProc("PostMessageW").Call(hwnd, 0x0010, 0, 0) }()
	var m msg
	for {
		r, _, _ := user.NewProc("GetMessageW").Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(r) <= 0 {
			break
		}
		user.NewProc("TranslateMessage").Call(uintptr(unsafe.Pointer(&m)))
		user.NewProc("DispatchMessageW").Call(uintptr(unsafe.Pointer(&m)))
	}
}
