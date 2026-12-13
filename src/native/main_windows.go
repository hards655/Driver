//go:build windows

package main

import (
	"crypto/rand"
	_ "embed"
	"encoding/hex"
 "encoding/json"
 "net/http"
 "regexp"
 "bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

//go:embed payload.zip
var payload []byte

var (
	kernel = syscall.NewLazyDLL("kernel32.dll")
	shell  = syscall.NewLazyDLL("shell32.dll")
	advapi = syscall.NewLazyDLL("advapi32.dll")
	user   = syscall.NewLazyDLL("user32.dll")
	ole    = syscall.NewLazyDLL("ole32.dll")
)

func box(s string) {
	m, _ := syscall.UTF16PtrFromString(s)
	t, _ := syscall.UTF16PtrFromString("Driver finder by Filonenko v2")
	user.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), 0x10)
}
func admin() bool { r, _, _ := shell.NewProc("IsUserAnAdmin").Call(); return r != 0 }

// Read the system's real Program Files location, not a user-controlled env var.
func programFiles() (string, error) {
	id := syscall.GUID{Data1: 0x6D809377, Data2: 0x6AF0, Data3: 0x444B, Data4: [8]byte{0x89, 0x57, 0xA3, 0x77, 0x3F, 0x02, 0x20, 0x0E}}
	var p *uint16
	r, _, _ := shell.NewProc("SHGetKnownFolderPath").Call(uintptr(unsafe.Pointer(&id)), 0, 0, uintptr(unsafe.Pointer(&p)))
	if int32(r) != 0 || p == nil {
		return "", fmt.Errorf("Program Files unavailable (0x%x)", r)
	}
	defer ole.NewProc("CoTaskMemFree").Call(uintptr(unsafe.Pointer(p)))
	return syscall.UTF16ToString(unsafe.Slice(p, 32768)), nil
}

// Use a separate, protected extraction directory for the privileged backend.
// The unelevated UI cannot modify its DLLs, scripts, or executable.
func protectedTemp() (string, error) {
	root, err := programFiles()
	if err != nil {
		return "", err
	}
	var token [16]byte
	if _, err = rand.Read(token[:]); err != nil {
		return "", err
	}
	path := filepath.Join(root, "DriverFinder-session-"+hex.EncodeToString(token[:]))
	sddl, _ := syscall.UTF16PtrFromString("O:BAG:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)")
	var sd uintptr
	r, _, e := advapi.NewProc("ConvertStringSecurityDescriptorToSecurityDescriptorW").Call(uintptr(unsafe.Pointer(sddl)), 1, uintptr(unsafe.Pointer(&sd)), 0)
	if r == 0 {
		return "", fmt.Errorf("protected ACL: %v", e)
	}
	defer kernel.NewProc("LocalFree").Call(sd)
	sa := syscall.SecurityAttributes{Length: uint32(unsafe.Sizeof(syscall.SecurityAttributes{})), SecurityDescriptor: sd}
	p, _ := syscall.UTF16PtrFromString(path)
	r, _, e = kernel.NewProc("CreateDirectoryW").Call(uintptr(unsafe.Pointer(p)), uintptr(unsafe.Pointer(&sa)))
	if r == 0 {
		return "", fmt.Errorf("protected directory: %v", e)
	}
	return path, nil
}
var callbackPattern = regexp.MustCompile("^http://127[.]0[.]0[.]1:[0-9]{1,5}/[A-Za-z0-9_-]{43}/$")
func reportBackend(event, message string) {
    if len(os.Args) != 3 || os.Args[1] != "--backend" || !callbackPattern.MatchString(os.Args[2]) {
        return
    }
    data, _ := json.Marshal(map[string]string{"event":event,"message":message})
    client := &http.Client{Timeout:2*time.Second, Transport:&http.Transport{Proxy:nil}, CheckRedirect:func(*http.Request,[]*http.Request) error {return http.ErrUseLastResponse}}
    response, err := client.Post(os.Args[2],"application/json",bytes.NewReader(data))
    if err == nil { response.Body.Close() }
}

func run() error {
	args := os.Args[1:]
	backend := len(args) == 2 && args[0] == "--backend"
	test := len(args) == 1 && (args[0] == "--self-test" || args[0] == "--startup-test" || args[0] == "--gui-test")
	visible := !backend && !test
	if len(args) != 0 && !backend && !test {
		return fmt.Errorf("unknown arguments")
	}
	elevated := admin()
	if elevated && !backend && !test {
		return fmt.Errorf("Запустіть програму звичайним подвійним кліком, не від адміністратора. Права запитуються окремо для системного модуля.")
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	exe, err = filepath.Abs(exe)
	if err != nil {
		return err
	}
	if visible {
		stage(12, "Підготовка робочої папки")
	}
	var dir string
	if elevated {
        reportBackend("phase", "UAC: створення захищеної робочої папки")
		dir, err = protectedTemp()
	} else {
		dir, err = os.MkdirTemp("", "DriverFinder-runtime-")
	}
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)
	if visible {
		stage(22, "Розпакування вбудованих компонентів")
	}
	if backend { reportBackend("phase", "Розпакування системних компонентів") }
	if err = unpack(payload, dir); err != nil {
		return fmt.Errorf("cannot unpack: %w", err)
	}
	inner := filepath.Join(dir, "DriverFinderInternal.exe")
	if _, err = os.Stat(inner); err != nil {
		return fmt.Errorf("invalid package: %w", err)
	}
	if visible {
		stage(42, "Запуск системного середовища")
		statusFile(filepath.Join(dir, "startup.status"))
	}
	cmd := exec.Command(inner, args...)
	cmd.Dir = dir
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	for _, v := range os.Environ() {
		key := strings.ToUpper(strings.SplitN(v, "=", 2)[0])
		if key == "DRIVERFINDER_WRAPPER" || key == "DRIVERFINDER_STARTUP_STATUS" || key == "DRIVERFINDER_STARTUP_LOG" || strings.HasPrefix(key, "_PYI_") || strings.HasPrefix(key, "PYINSTALLER_") {
			continue
		}
		cmd.Env = append(cmd.Env, v)
	}
	cmd.Env = append(cmd.Env, "DRIVERFINDER_WRAPPER="+exe)
	if visible {
		cmd.Env = append(cmd.Env, "DRIVERFINDER_STARTUP_STATUS="+filepath.Join(dir, "startup.status"), "DRIVERFINDER_STARTUP_LOG="+logPath())
	}
	if backend { reportBackend("phase", "Запуск внутрішнього EXE") }
	if err = cmd.Start(); err != nil {
		return err
	}
	if visible {
		stage(48, "Завантаження внутрішнього модуля")
	}
	err = cmd.Wait()
	if visible {
		pollStage()
	}
	return err
}
func main() {
	if len(os.Args) > 1 {
		if err := run(); err != nil {
            if os.Args[1] == "--backend" {
                reportBackend("error", err.Error())
            } else if os.Args[1] != "--self-test" && os.Args[1] != "--startup-test" && os.Args[1] != "--gui-test" {
                box(err.Error())
            }
			os.Exit(1)
		}
		return
	}
	initStartup()
	stage(5, "Початок запуску")
	done := make(chan struct{})
	result := make(chan error, 1)
	go func() {
		e := run()
		if e != nil {
			stage(0, "Помилка запуску: "+e.Error())
		}
		result <- e
		close(done)
	}()
	splash(done)
	// The UI process owns the runtime directory until it exits. The splash may close earlier.
	err := <-result
	if err != nil {
		box(err.Error() + "\n\nЖурнал: " + logPath())
		time.Sleep(50 * time.Millisecond)
		os.Exit(1)
	}
}
