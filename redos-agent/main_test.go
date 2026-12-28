package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestLoadConfigDefaultsAndValidation(t *testing.T) {
	t.Setenv("GATEWAY_URL", "https://gateway-dev.example.lan")
	t.Setenv("AGENT_TOKEN", "tok")
	t.Setenv("HEARTBEAT_INTERVAL", "")
	t.Setenv("REPORT_INTERVAL", "")
	cfg, err := loadConfig()
	if err != nil {
		t.Fatalf("loadConfig: %v", err)
	}
	if cfg.Heartbeat != 30*time.Second || cfg.Report != 5*time.Minute {
		t.Fatalf("unexpected intervals: %v %v", cfg.Heartbeat, cfg.Report)
	}

	t.Setenv("AGENT_TOKEN", "")
	if _, err := loadConfig(); err == nil {
		t.Fatal("expected missing token error")
	}
	t.Setenv("AGENT_TOKEN", "tok")
	t.Setenv("REPORT_INTERVAL", "nope")
	if _, err := loadConfig(); err == nil {
		t.Fatal("expected invalid interval error")
	}
}

func TestReadFiles(t *testing.T) {
	dir := t.TempDir()
	mid := filepath.Join(dir, "machine-id")
	os.WriteFile(mid, []byte("abc123\n"), 0644)
	if got := readMachineID(mid); got != "abc123" {
		t.Fatalf("machine id: %q", got)
	}
	note := filepath.Join(dir, "note.txt")
	os.WriteFile(note, []byte("Room 5 printer PC"), 0644)
	if got := readNote(note); got != "Room 5 printer PC" {
		t.Fatalf("note: %q", got)
	}
	if got := readNote(filepath.Join(dir, "missing")); got != "" {
		t.Fatalf("missing note should be empty, got %q", got)
	}
	rel := filepath.Join(dir, "os-release")
	os.WriteFile(rel, []byte(`NAME="RedOS"`+"\n"+`PRETTY_NAME="RedOS 8.0"`+"\n"), 0644)
	if got := osVersion(rel); got != "RedOS 8.0" {
		t.Fatalf("os version: %q", got)
	}
	big := filepath.Join(dir, "big.txt")
	os.WriteFile(big, []byte(strings.Repeat("x", maxNoteBytes+100)), 0644)
	if n := len(readNote(big)); n != maxNoteBytes {
		t.Fatalf("note truncation: %d", n)
	}
}

func TestGatherReportAndHeartbeatPayload(t *testing.T) {
	version = "1.2.3"
	dir := t.TempDir()
	mid := filepath.Join(dir, "machine-id")
	note := filepath.Join(dir, "note.txt")
	os.WriteFile(mid, []byte("mid-1"), 0644)
	os.WriteFile(note, []byte("hello"), 0644)
	cfg := Config{GatewayURL: "http://192.168.0.121:18082", MachineIDPath: mid, NotePath: note, OSReleasePath: filepath.Join(dir, "none")}
	rep := gatherReport(cfg)
	if rep["machine_id"] != "mid-1" || rep["note"] != "hello" || rep["agent_version"] != "1.2.3" {
		t.Fatalf("unexpected report: %#v", rep)
	}
	if rep["hostname"] == "" || rep["ip"] == "" {
		t.Fatalf("expected hostname and ip, got %#v", rep)
	}
	hb := heartbeatPayload(cfg)
	if len(hb) != 1 || hb["machine_id"] != "mid-1" {
		t.Fatalf("heartbeat payload: %#v", hb)
	}
}

func TestHTTPClientIgnoresProxyEnv(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(200)
	}))
	defer srv.Close()
	t.Setenv("HTTP_PROXY", "http://127.0.0.1:1")
	t.Setenv("HTTPS_PROXY", "http://127.0.0.1:1")
	t.Setenv("NO_PROXY", "")
	if err := postJSON(newHTTPClient(2*time.Second), srv.URL, "tok", map[string]string{"machine_id": "m"}); err != nil {
		t.Fatalf("request should bypass proxy: %v", err)
	}
}

func TestPostJSONSendsTokenAndBody(t *testing.T) {
	var gotAuth, gotPath string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotAuth = r.Header.Get("Authorization")
		gotPath = r.URL.Path
		w.WriteHeader(200)
	}))
	defer srv.Close()
	hb, rep := endpoints(srv.URL + "/")
	if hb != srv.URL+"/heartbeat" || rep != srv.URL+"/report" {
		t.Fatalf("endpoints: %s %s", hb, rep)
	}
	if err := postJSON(srv.Client(), hb, "secret", map[string]string{"machine_id": "m"}); err != nil {
		t.Fatal(err)
	}
	if gotAuth != "Bearer secret" || gotPath != "/heartbeat" {
		t.Fatalf("auth=%q path=%q", gotAuth, gotPath)
	}
	errSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(401)
	}))
	defer errSrv.Close()
	if err := postJSON(errSrv.Client(), errSrv.URL, "bad", map[string]string{}); err == nil {
		t.Fatal("expected error for 401")
	}
}

func TestBoardAndDiskSerialParsing(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "board_serial")
	os.WriteFile(path, []byte("BR80H8011500709\n"), 0644)
	if got := readBoardSerial(path); got != "BR80H8011500709" {
		t.Fatalf("board serial: %q", got)
	}
	os.WriteFile(path, []byte("Default string\n"), 0644)
	if got := readBoardSerial(path); got != "" {
		t.Fatalf("placeholder board serial should be empty, got %q", got)
	}
	if got := readBoardSerial(filepath.Join(dir, "missing")); got != "" {
		t.Fatalf("missing board serial should be empty, got %q", got)
	}

	out := "rom  sr0     3522551_2E8043502766\n" +
		"disk zram0\n" +
		"disk nvme0n1 SZSM32011100006455\n" +
		"disk sda  A1270706130100015137\n" +
		"loop0\n"
	disks := parseLsblkDisks(out)
	if len(disks) != 2 || disks[0].Name != "nvme0n1" || disks[0].Serial != "SZSM32011100006455" ||
		disks[1].Name != "sda" || disks[1].Serial != "A1270706130100015137" {
		t.Fatalf("unexpected disks: %#v", disks)
	}
}

func TestUserParsing(t *testing.T) {
	who := "ivanov   pts/0        2026-12-28 09:00 (10.0.0.5)\n" +
		"слепокуров :0           2026-12-28 08:00 (:0)\n" +
		"ivanov   pts/1        2026-12-28 09:10 (10.0.0.6)\n" +
		"reboot   system boot  2026-12-28 07:00\n"
	users := parseWhoUsers(who)
	if len(users) != 2 || users[0] != "ivanov" || users[1] != "слепокуров" {
		t.Fatalf("who users: %#v", users)
	}
	loginctl := "c1 1000 ivanov seat0 tty1\nc2 1001 170\\\\ivanov - pts/0\n"
	users = parseLoginctlUsers(loginctl)
	if len(users) != 1 || users[0] != "ivanov" {
		t.Fatalf("loginctl users: %#v", users)
	}
	lastOut := "ivanov   pts/0  10.0.0.5  Mon Dec 28 09:10:00 2026   still logged in\n" +
		"слепокуров tty1 :0  Sun Dec 27 08:00:00 2026 - Mon Dec 28 09:00:00 2026  (1+01:00)\n" +
		"ivanov   pts/1  10.0.0.6  Sat Dec 26 12:00:00 2026 - Sat Dec 26 12:30:00 2026  (00:30)\n" +
		"reboot   system boot 6.1.0  Mon Dec 28 07:00:00 2026   still running\n" +
		"wtmp begins Mon Dec 01 00:00:00 2026\n"
	events := parseLastUsers(lastOut)
	if len(events) != 2 || events[0].User != "ivanov" || !strings.HasPrefix(events[0].At, "2026-12-28T09:10:00") {
		t.Fatalf("last events: %#v", events)
	}
	if events[1].User != "слепокуров" || !strings.HasPrefix(events[1].At, "2026-12-27T08:00:00") {
		t.Fatalf("last events: %#v", events)
	}
}

func TestKlnagentAndKeslParsing(t *testing.T) {
	for in, want := range map[string]string{
		"active\n":   "active",
		"inactive":   "inactive",
		"failed\n":   "failed",
		"":           "unknown",
		"garbage\n":  "unknown",
		"activating": "activating",
	} {
		if got := parseKlnagentStatus(in); got != want {
			t.Fatalf("klnagent %q: got %q want %q", in, got, want)
		}
	}
	for in, want := range map[string]string{
		"kesl-12.2.0-2412.x86_64\n":                                     "12.2.0-2412",
		"package kesl is not installed":                                 "",
		"Kaspersky Endpoint Security for Linux\nVersion: 12.2.0-2412\n": "12.2.0-2412",
	} {
		if got := parseKeslVersion(in); got != want {
			t.Fatalf("kesl %q: got %q want %q", in, got, want)
		}
	}
}
