package main

import (
	"bytes"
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
	"strings"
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

func gatherReport(cfg Config) map[string]string {
	ip := localIP(cfg.GatewayURL)
	return map[string]string{
		"machine_id":    readMachineID(cfg.MachineIDPath),
		"hostname":      fqdn(),
		"ip":            ip,
		"mac":           macForIP(ip),
		"os_version":    osVersion(cfg.OSReleasePath),
		"agent_version": version,
		"note":          readNote(cfg.NotePath),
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

func sendReport(client *http.Client, cfg Config) {
	_, rep := endpoints(cfg.GatewayURL)
	if err := postJSON(client, rep, cfg.Token, gatherReport(cfg)); err != nil {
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
	sendHeartbeat(client, cfg)
	sendReport(client, cfg)
	hb := time.NewTicker(cfg.Heartbeat)
	defer hb.Stop()
	rep := time.NewTicker(cfg.Report)
	defer rep.Stop()
	for {
		select {
		case <-hb.C:
			sendHeartbeat(client, cfg)
		case <-rep.C:
			sendReport(client, cfg)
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
