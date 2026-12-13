package main

import (
	"archive/zip"
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func archive(t *testing.T, names ...string) []byte {
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for _, n := range names {
		f, e := w.Create(n)
		if e != nil {
			t.Fatal(e)
		}
		if _, e = f.Write([]byte("test")); e != nil {
			t.Fatal(e)
		}
	}
	if e := w.Close(); e != nil {
		t.Fatal(e)
	}
	return b.Bytes()
}
func TestUnpack(t *testing.T) {
	d := t.TempDir()
	if e := unpack(archive(t, "DriverFinderInternal.exe", "_internal/test.txt"), d); e != nil {
		t.Fatal(e)
	}
	b, e := os.ReadFile(filepath.Join(d, "_internal", "test.txt"))
	if e != nil || string(b) != "test" {
		t.Fatal(e, string(b))
	}
}
func TestRejectedPaths(t *testing.T) {
	for _, n := range []string{"../escape", "/absolute", "C:/file", "_internal/../../x", "folder\\x", "NUL.txt", "name.", "x:stream"} {
		t.Run(n, func(t *testing.T) {
			if unpack(archive(t, n), t.TempDir()) == nil {
				t.Fatal("accepted unsafe path")
			}
		})
	}
}
func TestDuplicate(t *testing.T) {
	if unpack(archive(t, "a.txt", "A.txt"), t.TempDir()) == nil {
		t.Fatal("accepted case duplicate")
	}
}
