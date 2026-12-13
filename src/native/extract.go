package main

import (
	"archive/zip"
	"bytes"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// The archive is embedded at build time, not downloaded at runtime.
func unpack(blob []byte, root string) error {
	z, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		return err
	}
	if len(z.File) == 0 || len(z.File) > 30000 {
		return fmt.Errorf("invalid payload size")
	}
	seen := make(map[string]bool)
	var total uint64
	for _, f := range z.File {
		name := strings.TrimSuffix(f.Name, "/")
		if name == "" || strings.ContainsAny(name, "\\:\x00") || strings.HasPrefix(name, "/") {
			return fmt.Errorf("unsafe payload path: %q", name)
		}
		for _, part := range strings.Split(name, "/") {
			if part == "" || part == "." || part == ".." || strings.HasSuffix(part, ".") || strings.HasSuffix(part, " ") || strings.ContainsAny(part, "<>\"|?*") {
				return fmt.Errorf("unsafe path component")
			}
			base := strings.ToUpper(strings.Split(part, ".")[0])
			if base == "CON" || base == "PRN" || base == "AUX" || base == "NUL" || (len(base) == 4 && (strings.HasPrefix(base, "COM") || strings.HasPrefix(base, "LPT")) && base[3] >= '1' && base[3] <= '9') {
				return fmt.Errorf("reserved file name")
			}
		}
		key := strings.ToLower(name)
		if seen[key] {
			return fmt.Errorf("duplicate payload path")
		}
		seen[key] = true
		path := filepath.Join(root, filepath.FromSlash(name))
		if f.FileInfo().IsDir() {
			if err := os.MkdirAll(path, 0700); err != nil {
				return err
			}
			continue
		}
		if !f.Mode().IsRegular() {
			return fmt.Errorf("nonregular payload file")
		}
		if f.UncompressedSize64 > 512<<20 || total > 2<<30-f.UncompressedSize64 {
			return fmt.Errorf("payload too large")
		}
		total += f.UncompressedSize64
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			return err
		}
		r, err := f.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			r.Close()
			return err
		}
		n, e := io.Copy(out, io.LimitReader(r, int64(f.UncompressedSize64)+1))
		c := out.Close()
		r.Close()
		if e != nil {
			return e
		}
		if c != nil {
			return c
		}
		if uint64(n) != f.UncompressedSize64 {
			return fmt.Errorf("payload file size mismatch")
		}
	}
	return nil
}
