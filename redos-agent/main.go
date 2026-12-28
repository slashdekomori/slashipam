package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

var version = "dev"

const maxNoteBytes = 4096

type Config struct {
	GatewayURL    string
	Token         string
	Heartbeat     time.Duration
	Report        time.Duration
	MachineIDPath string
	NotePath      string
	OSReleasePath string
	HTTPTimeout   time.Duration
	UpdateCheck   time.Duration
}

func loadConfig() (Config, error) {
	cfg := Config{
		GatewayURL:    strings.TrimSpace(os.Getenv("GATEWAY_URL")),
		Token:         os.Getenv("AGENT_TOKEN"),
		Heartbeat:     30 * time.Second,
		Report:        5 * time.Minute,
		MachineIDPath: "/etc/machine-id",
		NotePath:      "/etc/redos-agent/note.txt",
		OSReleasePath: "/etc/os-release",
		HTTPTimeout:   10 * time.Second,
		UpdateCheck:   24 * time.Hour,
	}
	if cfg.GatewayURL == "" {
		return cfg, errors.New("GATEWAY_URL is required")
	}
	if cfg.Token == "" {
		return cfg, errors.New("AGENT_TOKEN is required")
	}
	if v := strings.TrimSpace(os.Getenv("HEARTBEAT_INTERVAL")); v != "" {
		d, err := time.ParseDuration(v)
		if err != nil || d <= 0 {
			return cfg, fmt.Errorf("invalid HEARTBEAT_INTERVAL %q", v)
		}
		cfg.Heartbeat = d
	}
	if v := strings.TrimSpace(os.Getenv("REPORT_INTERVAL")); v != "" {
		d, err := time.ParseDuration(v)
		if err != nil || d <= 0 {
			return cfg, fmt.Errorf("invalid REPORT_INTERVAL %q", v)
		}
		cfg.Report = d
	}
	if v := strings.TrimSpace(os.Getenv("NOTE_PATH")); v != "" {
		cfg.NotePath = v
	}
	if v := strings.TrimSpace(os.Getenv("MACHINE_ID_PATH")); v != "" {
		cfg.MachineIDPath = v
	}
	if v := strings.TrimSpace(os.Getenv("UPDATE_CHECK_INTERVAL")); v != "" {
		d, err := time.ParseDuration(v)
		if err != nil || d <= 0 {
			return cfg, fmt.Errorf("invalid UPDATE_CHECK_INTERVAL %q", v)
		}
		cfg.UpdateCheck = d
	}
	return cfg, nil
}

func readMachineID(path string) string {
	b, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(b))
}

func readNote(path string) string {
	b, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	if len(b) > maxNoteBytes {
		b = b[:maxNoteBytes]
	}
	return string(b)
}

func osVersion(path string) string {
	b, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	for _, line := range strings.Split(string(b), "\n") {
		if strings.HasPrefix(line, "PRETTY_NAME=") {
			v := strings.TrimPrefix(line, "PRETTY_NAME=")
			v = strings.TrimSpace(v)
			v = strings.Trim(v, `"'`)
			return v
		}
	}
	return ""
}

type diskSerial struct {
	Name   string `json:"name"`
	Serial string `json:"serial"`
}

type loginEvent struct {
	User string `json:"user"`
	At   string `json:"at"`
}

var boardSerialPath = "/sys/class/dmi/id/board_serial"
var versionPattern = regexp.MustCompile(`\d+(?:\.\d+)+(?:-\d+)?`)

func isPlaceholderSerial(s string) bool {
	switch strings.ToLower(strings.TrimSpace(s)) {
	case "", "default string", "none", "not specified", "not applicable",
		"to be filled by o.e.m.", "to be filled by oem", "system serial number",
		"base board serial number", "unknown":
		return true
	}
	return false
}

func readBoardSerial(path string) string {
	b, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	s := strings.TrimSpace(string(b))
	if isPlaceholderSerial(s) {
		return ""
	}
	return s
}

func parseLsblkDisks(out string) []diskSerial {
	disks := make([]diskSerial, 0)
	for _, line := range strings.Split(out, "\n") {
		fields := strings.Fields(strings.TrimSpace(line))
		if len(fields) < 3 {
			continue
		}
		typ, name := fields[0], fields[1]
		serial := strings.Join(fields[2:], " ")
		if typ != "disk" || name == "" || isPlaceholderSerial(serial) {
			continue
		}
		if strings.HasPrefix(name, "zram") || strings.HasPrefix(name, "loop") {
			continue
		}
		disks = append(disks, diskSerial{Name: name, Serial: serial})
	}
	return disks
}

func runCommand(timeout time.Duration, name string, args ...string) (string, error) {
	return runCommandEnv(timeout, nil, name, args...)
}

func runCommandEnv(timeout time.Duration, env []string, name string, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, name, args...)
	if len(env) > 0 {
		cmd.Env = append(os.Environ(), env...)
	}
	out, err := cmd.Output()
	return strings.TrimSpace(string(out)), err
}

func collectDiskSerials() string {
	out, err := runCommand(3*time.Second, "lsblk", "-dn", "-o", "TYPE,NAME,SERIAL")
	if err != nil {
		return "[]"
	}
	b, err := json.Marshal(parseLsblkDisks(out))
	if err != nil {
		return "[]"
	}
	return string(b)
}

func parseKlnagentStatus(out string) string {
	fields := strings.Fields(out)
	if len(fields) == 0 {
		return "unknown"
	}
	state := strings.ToLower(fields[0])
	switch state {
	case "active", "inactive", "failed", "activating", "deactivating", "reloading", "maintenance":
		return state
	}
	return "unknown"
}

func collectKlnagentStatus() string {
	out, _ := runCommand(3*time.Second, "systemctl", "is-active", "klnagent64")
	return parseKlnagentStatus(out)
}

func parseKeslVersion(out string) string {
	for _, line := range strings.Split(out, "\n") {
		l := strings.TrimSpace(line)
		if strings.HasPrefix(l, "kesl-") {
			v := strings.TrimPrefix(l, "kesl-")
			if i := strings.LastIndex(v, "."); i > 0 {
				v = v[:i]
			}
			if v != "" {
				return v
			}
		}
	}
	for _, line := range strings.Split(out, "\n") {
		if strings.Contains(strings.ToLower(line), "version") {
			if m := versionPattern.FindString(line); m != "" {
				return m
			}
		}
	}
	return ""
}

func collectKeslVersion() string {
	out, _ := runCommand(3*time.Second, "rpm", "-q", "kesl")
	if v := parseKeslVersion(out); v != "" {
		return v
	}
	out, _ = runCommand(3*time.Second, "/opt/kaspersky/kesl/bin/kesl-control", "--app-info")
	return parseKeslVersion(out)
}

func normalizeLogin(s string) string {
	s = strings.TrimSpace(s)
	if i := strings.LastIndex(s, `\`); i >= 0 {
		s = s[i+1:]
	}
	if i := strings.Index(s, "@"); i > 0 {
		s = s[:i]
	}
	return strings.TrimSpace(s)
}

func parseWhoUsers(out string) []string {
	seen := map[string]bool{}
	var users []string
	for _, line := range strings.Split(out, "\n") {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		user := normalizeLogin(fields[0])
		key := strings.ToLower(user)
		switch key {
		case "", "reboot", "shutdown", "wtmp", "btmp", "runlevel", "login":
			continue
		}
		if !seen[key] {
			seen[key] = true
			users = append(users, user)
		}
	}
	return users
}

func parseLoginctlUsers(out string) []string {
	seen := map[string]bool{}
	var users []string
	for _, line := range strings.Split(out, "\n") {
		fields := strings.Fields(line)
		if len(fields) < 3 {
			continue
		}
		user := normalizeLogin(fields[2])
		key := strings.ToLower(user)
		if key == "" || seen[key] {
			continue
		}
		seen[key] = true
		users = append(users, user)
	}
	return users
}

func parseLastUsers(out string) []loginEvent {
	byUser := map[string]loginEvent{}
	order := []string{}
	weekdays := map[string]bool{
		"Mon": true, "Tue": true, "Wed": true, "Thu": true, "Fri": true, "Sat": true, "Sun": true,
	}
	for _, line := range strings.Split(out, "\n") {
		fields := strings.Fields(line)
		if len(fields) < 9 {
			continue
		}
		user := normalizeLogin(fields[0])
		key := strings.ToLower(user)
		switch key {
		case "", "reboot", "shutdown", "wtmp", "btmp", "runlevel", "login":
			continue
		}
		idx := -1
		for i := 3; i < len(fields)-5; i++ {
			if weekdays[fields[i]] {
				idx = i
				break
			}
		}
		if idx < 0 {
			continue
		}
		stamp := strings.Join(fields[idx:idx+5], " ")
		var parsed time.Time
		var err error
		for _, layout := range []string{"Mon Jan _2 15:04:05 2006", "Mon Jan 2 15:04:05 2006"} {
			if parsed, err = time.ParseInLocation(layout, stamp, time.Local); err == nil {
				break
			}
		}
		if err != nil {
			continue
		}
		event := loginEvent{User: user, At: parsed.Format(time.RFC3339)}
		prev, ok := byUser[key]
		if !ok {
			order = append(order, key)
			byUser[key] = event
		} else if parsed.After(mustParseTime(prev.At)) {
			byUser[key] = event
		}
	}
	events := make([]loginEvent, 0, len(order))
	for _, key := range order {
		events = append(events, byUser[key])
	}
	// Keep the 10 users with the most recent login, newest first.
	for i := 0; i < len(events); i++ {
		for j := i + 1; j < len(events); j++ {
			if mustParseTime(events[j].At).After(mustParseTime(events[i].At)) {
				events[i], events[j] = events[j], events[i]
			}
		}
	}
	if len(events) > 10 {
		events = events[:10]
	}
	return events
}

func mustParseTime(s string) time.Time {
	t, _ := time.Parse(time.RFC3339, s)
	return t
}

func collectCurrentUsers() string {
	var users []string
	if out, err := runCommand(3*time.Second, "who"); err == nil {
		users = parseWhoUsers(out)
	}
	if len(users) == 0 {
		if out, err := runCommand(3*time.Second, "loginctl", "list-sessions", "--no-legend", "--no-pager"); err == nil {
			users = parseLoginctlUsers(out)
		}
	}
	if users == nil {
		users = []string{}
	}
	b, err := json.Marshal(users)
	if err != nil {
		return "[]"
	}
	return string(b)
}

func collectLastUsers() string {
	out, err := runCommand(3*time.Second, "last", "-w", "-F", "-n", "100")
	if err != nil {
		return "[]"
	}
	events := parseLastUsers(out)
	b, err := json.Marshal(events)
	if err != nil {
		return "[]"
	}
	return string(b)
}

func exitCode(err error) int {
	if err == nil {
		return 0
	}
	var ee *exec.ExitError
	if errors.As(err, &ee) {
		return ee.ExitCode()
	}
	return -1
}

func parseLastInstallTime(out string) string {
	var maxEpoch int64
	for _, line := range strings.Split(out, "\n") {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		n, err := strconv.ParseInt(fields[0], 10, 64)
		if err == nil && n > maxEpoch {
			maxEpoch = n
		}
	}
	if maxEpoch <= 0 {
		return ""
	}
	return time.Unix(maxEpoch, 0).UTC().Format(time.RFC3339)
}

func collectLastPkgChange() string {
	out, err := runCommand(5*time.Second, "rpm", "-qa", "--qf", "%{INSTALLTIME}\n")
	if err != nil {
		return ""
	}
	return parseLastInstallTime(out)
}

type kernelEntry struct {
	Name    string `json:"name"`
	Version string `json:"version"`
}

var kernelPackagePattern = regexp.MustCompile(`(?i)^kernel(?:-(?:core|rt|rt-core|pae|pae-core|debug|debug-core|lt|lt-core))?$`)

func parseKernels(out string) []kernelEntry {
	kernels := make([]kernelEntry, 0)
	for _, line := range strings.Split(out, "\n") {
		fields := strings.Fields(strings.TrimSpace(line))
		if len(fields) != 2 || !kernelPackagePattern.MatchString(fields[0]) {
			continue
		}
		kernels = append(kernels, kernelEntry{Name: fields[0], Version: fields[1]})
	}
	sort.Slice(kernels, func(i, j int) bool {
		if kernels[i].Name != kernels[j].Name {
			return kernels[i].Name < kernels[j].Name
		}
		return kernels[i].Version < kernels[j].Version
	})
	return kernels
}

func collectKernels() string {
	out, err := runCommand(5*time.Second, "rpm", "-qa", "--qf", "%{NAME} %{VERSION}-%{RELEASE}.%{ARCH}\n")
	if err != nil {
		return "[]"
	}
	b, err := json.Marshal(parseKernels(out))
	if err != nil {
		return "[]"
	}
	return string(b)
}

func hasDigit(s string) bool {
	for i := 0; i < len(s); i++ {
		if s[i] >= '0' && s[i] <= '9' {
			return true
		}
	}
	return false
}

func countCheckUpdatePackages(out string) int {
	n := 0
	for _, line := range strings.Split(out, "\n") {
		l := strings.TrimSpace(line)
		if l == "" {
			continue
		}
		low := strings.ToLower(l)
		if strings.HasPrefix(low, "obsoleting") || strings.HasPrefix(low, "security:") ||
			strings.HasPrefix(low, "last metadata") || strings.HasPrefix(low, "loading") {
			continue
		}
		fields := strings.Fields(l)
		if len(fields) < 3 || !strings.Contains(fields[0], ".") || !hasDigit(fields[1]) {
			continue
		}
		n++
	}
	return n
}

func updateinfoAvailable(out string) bool {
	low := strings.ToLower(out)
	for _, phrase := range []string{
		"no update information available",
		"no advisory information",
		"updateinfo not available",
	} {
		if strings.Contains(low, phrase) {
			return false
		}
	}
	return true
}

func countSecurityUpdates(out string) int {
	seen := map[string]bool{}
	for _, line := range strings.Split(out, "\n") {
		l := strings.TrimSpace(line)
		if l == "" {
			continue
		}
		low := strings.ToLower(l)
		if strings.HasPrefix(low, "no ") || strings.HasPrefix(low, "loading") || strings.HasPrefix(low, "last metadata") {
			continue
		}
		fields := strings.Fields(l)
		if len(fields) < 3 {
			continue
		}
		seen[fields[len(fields)-1]] = true
	}
	return len(seen)
}

const updateCheckTimeout = 2 * time.Minute

func checkPackageUpdates(now time.Time) (pending, security, status string) {
	dnf := "dnf"
	if _, err := exec.LookPath("dnf"); err != nil {
		dnf = "yum"
		if _, err := exec.LookPath("yum"); err != nil {
			return "", "", "error"
		}
	}
	out, err := runCommandEnv(updateCheckTimeout, []string{"LC_ALL=C"}, dnf, "-q", "check-update")
	if err != nil && exitCode(err) != 100 {
		return "", "", "error"
	}
	pending = strconv.Itoa(countCheckUpdatePackages(out))
	if dnf != "dnf" {
		return pending, "", "partial"
	}
	secOut, secErr := runCommandEnv(updateCheckTimeout, []string{"LC_ALL=C"}, "dnf", "-q", "updateinfo", "list", "--security")
	if secErr != nil || !updateinfoAvailable(secOut) {
		return pending, "", "partial"
	}
	return pending, strconv.Itoa(countSecurityUpdates(secOut)), "ok"
}

type updateState struct {
	mu        sync.RWMutex
	pending   string
	security  string
	status    string
	checkedAt string
}

func newUpdateState() *updateState {
	return &updateState{}
}

func (u *updateState) snapshot() (pending, security, status, checkedAt string) {
	u.mu.RLock()
	defer u.mu.RUnlock()
	return u.pending, u.security, u.status, u.checkedAt
}

func (u *updateState) check(now time.Time) {
	pending, security, status := checkPackageUpdates(now)
	u.mu.Lock()
	defer u.mu.Unlock()
	u.status = status
	if status != "error" {
		u.pending = pending
		u.security = security
		u.checkedAt = now.UTC().Format(time.RFC3339)
	}
}

func (u *updateState) loop(cfg Config) {
	u.check(time.Now())
	t := time.NewTicker(cfg.UpdateCheck)
	defer t.Stop()
	for range t.C {
		u.check(time.Now())
	}
}

func fqdn() string {
	if out, err := exec.Command("hostname", "-f").Output(); err == nil {
		if h := strings.TrimSpace(string(out)); h != "" {
			return h
		}
	}
	h, _ := os.Hostname()
	return h
}

func localIP(gatewayURL string) string {
	if u, err := url.Parse(gatewayURL); err == nil && u.Hostname() != "" {
		host := u.Hostname()
		port := u.Port()
		if port == "" {
			port = "80"
			if u.Scheme == "https" {
				port = "443"
			}
		}
		if conn, err := net.DialTimeout("udp", net.JoinHostPort(host, port), 2*time.Second); err == nil {
			ip := conn.LocalAddr().(*net.UDPAddr).IP.String()
			conn.Close()
			if v4 := net.ParseIP(ip).To4(); v4 != nil {
				return v4.String()
			}
		}
	}
	ifaces, err := net.Interfaces()
	if err != nil {
		return ""
	}
	for _, iface := range ifaces {
		if iface.Flags&net.FlagUp == 0 || iface.Flags&net.FlagLoopback != 0 {
			continue
		}
		addrs, _ := iface.Addrs()
		for _, addr := range addrs {
			if ipnet, ok := addr.(*net.IPNet); ok {
				if v4 := ipnet.IP.To4(); v4 != nil {
					return v4.String()
				}
			}
		}
	}
	return ""
}

func macForIP(ip string) string {
	ifaces, err := net.Interfaces()
	if err != nil {
		return ""
	}
	var fallback string
	for _, iface := range ifaces {
		if iface.Flags&net.FlagLoopback != 0 || len(iface.HardwareAddr) == 0 {
			continue
		}
		mac := strings.ToLower(iface.HardwareAddr.String())
		if fallback == "" {
			fallback = mac
		}
		addrs, _ := iface.Addrs()
		for _, addr := range addrs {
			if ipnet, ok := addr.(*net.IPNet); ok && ipnet.IP.String() == ip {
				return mac
			}
		}
	}
	return fallback
}

func gatherReport(cfg Config, upd *updateState) map[string]string {
	if upd == nil {
		upd = newUpdateState()
	}
	ip := localIP(cfg.GatewayURL)
	pending, security, status, checkedAt := upd.snapshot()
	return map[string]string{
		"machine_id":         readMachineID(cfg.MachineIDPath),
		"hostname":           fqdn(),
		"ip":                 ip,
		"mac":                macForIP(ip),
		"os_version":         osVersion(cfg.OSReleasePath),
		"agent_version":      version,
		"note":               readNote(cfg.NotePath),
		"motherboard_serial": readBoardSerial(boardSerialPath),
		"disk_serials":       collectDiskSerials(),
		"klnagent_status":    collectKlnagentStatus(),
		"kesl_version":       collectKeslVersion(),
		"current_users":      collectCurrentUsers(),
		"last_users":         collectLastUsers(),
		"pending_updates":    pending,
		"security_updates":   security,
		"updates_status":     status,
		"updates_checked_at": checkedAt,
		"last_pkg_change_at": collectLastPkgChange(),
		"kernels":            collectKernels(),
	}
}

func heartbeatPayload(cfg Config) map[string]string {
	return map[string]string{"machine_id": readMachineID(cfg.MachineIDPath)}
}

func postJSON(client *http.Client, endpoint, token string, payload map[string]string) error {
	body, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	req, err := http.NewRequest(http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, resp.Body)
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("%s: HTTP %d", endpoint, resp.StatusCode)
	}
	return nil
}

func endpoints(gatewayURL string) (string, string) {
	base := strings.TrimRight(gatewayURL, "/")
	return base + "/heartbeat", base + "/report"
}

func sendHeartbeat(client *http.Client, cfg Config) {
	hb, _ := endpoints(cfg.GatewayURL)
	if err := postJSON(client, hb, cfg.Token, heartbeatPayload(cfg)); err != nil {
		log.Printf("heartbeat failed: %v", err)
	}
}

func sendReport(client *http.Client, cfg Config, upd *updateState) {
	_, rep := endpoints(cfg.GatewayURL)
	if err := postJSON(client, rep, cfg.Token, gatherReport(cfg, upd)); err != nil {
		log.Printf("report failed: %v", err)
	}
}

func newHTTPClient(timeout time.Duration) *http.Client {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil // the gateway is internal; never use HTTP(S)_PROXY
	return &http.Client{Timeout: timeout, Transport: transport}
}

func run(cfg Config) {
	client := newHTTPClient(cfg.HTTPTimeout)
	upd := newUpdateState()
	go upd.loop(cfg)
	sendHeartbeat(client, cfg)
	sendReport(client, cfg, upd)
	hb := time.NewTicker(cfg.Heartbeat)
	defer hb.Stop()
	rep := time.NewTicker(cfg.Report)
	defer rep.Stop()
	for {
		select {
		case <-hb.C:
			sendHeartbeat(client, cfg)
		case <-rep.C:
			sendReport(client, cfg, upd)
		}
	}
}

func main() {
	cfg, err := loadConfig()
	if err != nil {
		log.Fatalf("config: %v", err)
	}
	run(cfg)
}
