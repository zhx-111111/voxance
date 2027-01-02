// voxance 配置同步：Windows 客户端与网页管理站之间的受限同步服务。
// 长期密码只在本机环境变量；云端仅保存 SYNC_TOKEN_SHA256 校验值；/state 只接受短期会话票。
// 会话票只存 SHA-256；网页请求必须来自 WEB_ORIGIN；API Key 只暂存设备公钥加密后的密文。
package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	tiana "github.com/tianacloud/sdk-go"
	tianasqlite "github.com/tianacloud/sdk-go-sqlite"
	"github.com/tianacloud/sdk-go/function"
)

var allowedKeys = map[string]bool{
	"macros": true, "marks": true, "apps": true, "aliases": true,
	"llm": true, "hotwords": true, "voiceprint": true, "tts": true,
}

const (
	maxBody       = 4 << 20
	maxKeyValue   = 256 << 10
	maxCiphertext = 16 << 10
	webSessionTTL = 12 * time.Hour
	appSessionTTL = 30 * 24 * time.Hour
)

type payload struct {
	Items         map[string]json.RawMessage `json:"items"`
	UpdatedAt     string                     `json:"updated_at,omitempty"`
	BaseUpdatedAt string                     `json:"base_updated_at,omitempty"`
}

type session struct {
	Hash     string
	DeviceID string
	Client   string
	Expiry   time.Time
}

type server struct {
	webOrigin string
	limiter   *failLimiter
}

func routes(s *server) *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) { writeJSON(w, http.StatusOK, map[string]any{"ok": true}) })
	mux.HandleFunc("/session", s.handleSession)
	mux.HandleFunc("/logout", s.handleLogout)
	mux.HandleFunc("/devices", s.handleDevices)
	mux.HandleFunc("/state", s.handleState)
	mux.HandleFunc("/key-deliveries", s.handleKeyDeliveries)
	mux.HandleFunc("/key-deliveries/ack", s.handleKeyAck)
	mux.HandleFunc("/crash", s.handleCrash)
	mux.HandleFunc("/macro-run", s.handleMacroRun)
	mux.HandleFunc("/macro-run/ack", s.handleMacroAck)
	return mux
}

func main() {
	s := &server{webOrigin: strings.TrimRight(os.Getenv("WEB_ORIGIN"), "/"), limiter: newFailLimiter()}
	if s.webOrigin == "" {
		s.webOrigin = "https://tiana-odnq0enxzm7d.pages.dev"
	}
	mux := routes(s)
	// 边缘同源代理不剥离 /api 前缀（见 tiana-web 公网托管说明），
	// 所以 /api/session 也要能进到 /session，否则网页登录直接 404。
	handler := stripAPIPrefix(mux)
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	log.Printf("listen on %s", port)
	if err := http.ListenAndServe(":"+port, handler); err != nil {
		panic(err)
	}
}

// stripAPIPrefix 让边缘同源代理透传的 /api/xxx 命中后端 /xxx 路由。
func stripAPIPrefix(mux *http.ServeMux) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/api/") {
			r2 := r.Clone(r.Context())
			r2.URL.Path = strings.TrimPrefix(r.URL.Path, "/api")
			r.URL = r2.URL
			mux.ServeHTTP(w, r2)
			return
		}
		mux.ServeHTTP(w, r)
	})
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func fail(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]any{"ok": false, "error": msg})
}

func connect(params function.Config) (*sql.DB, error) {
	endpoint, err := params.Get("SQLITE_ENDPOINT")
	if err != nil || endpoint == "" {
		return nil, errors.New("缺 SQLITE_ENDPOINT")
	}
	secret, err := params.Get("SQLITE_TOKEN")
	if err != nil || secret == "" {
		return nil, errors.New("缺 SQLITE_TOKEN")
	}
	token, err := tiana.NewToken(secret)
	if err != nil {
		return nil, errors.New("SQLITE_TOKEN 无效")
	}
	connector, err := tianasqlite.NewConnector(tianasqlite.Config{Gateway: tiana.Config{Endpoint: endpoint, Token: token}, RequestTimeout: 30 * time.Second})
	if err != nil {
		return nil, errors.New("数据库连接失败")
	}
	db := sql.OpenDB(connector)
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL, updated_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS device_state (device_id TEXT PRIMARY KEY NOT NULL, updated_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS sessions (hash TEXT PRIMARY KEY NOT NULL, device_id TEXT NOT NULL, client TEXT NOT NULL, expires_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, public_key TEXT NOT NULL, last_seen TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS key_deliveries (id TEXT PRIMARY KEY NOT NULL, device_id TEXT NOT NULL, provider_id TEXT NOT NULL, ciphertext TEXT NOT NULL, created_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS crashes (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT NOT NULL, version TEXT NOT NULL, message TEXT NOT NULL, stack TEXT NOT NULL, created_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS macro_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT NOT NULL, name TEXT NOT NULL, step_index INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL)`,
	}
	for _, stmt := range stmts {
		if _, err := db.ExecContext(context.Background(), stmt); err != nil {
			db.Close()
			return nil, errors.New("初始化数据表失败：" + err.Error())
		}
	}
	if err := scrubSecrets(db); err != nil {
		db.Close()
		return nil, errors.New("清理旧明文失败：" + err.Error())
	}
	return db, nil
}

// sanitizeItem 在写入和响应前都剥离旧版 api_key；null 是显式删除标记。
func sanitizeItem(key string, raw json.RawMessage) json.RawMessage {
	if key != "llm" || string(raw) == "null" {
		return raw
	}
	var value map[string]any
	if json.Unmarshal(raw, &value) != nil {
		return raw
	}
	delete(value, "api_key")
	if providers, ok := value["providers"].([]any); ok {
		for _, item := range providers {
			if provider, ok := item.(map[string]any); ok {
				delete(provider, "api_key")
			}
		}
	}
	clean, err := json.Marshal(value)
	if err != nil {
		return json.RawMessage(`{}`)
	}
	return clean
}

func scrubSecrets(db *sql.DB) error {
	rows, err := db.Query(`SELECT key,value FROM kv WHERE key='llm' OR key LIKE '%:llm'`)
	if err != nil {
		return err
	}
	defer rows.Close()
	values := map[string]string{}
	for rows.Next() {
		var key, value string
		if err := rows.Scan(&key, &value); err != nil {
			return err
		}
		clean := string(sanitizeItem("llm", json.RawMessage(value)))
		if clean != value {
			values[key] = clean
		}
	}
	if err := rows.Err(); err != nil {
		return err
	}
	for key, value := range values {
		if _, err := db.Exec(`UPDATE kv SET value=? WHERE key=?`, value, key); err != nil {
			return err
		}
	}
	return nil
}

// 0.1.x 的未分设备数据只在第一台新客户端登记时迁移一次；不覆盖已有设备配置。
func migrateLegacy(r *http.Request, db *sql.DB, device string) error {
	for key := range allowedKeys {
		var value, updated string
		err := db.QueryRowContext(r.Context(), `SELECT value,updated_at FROM kv WHERE key=?`, key).Scan(&value, &updated)
		if errors.Is(err, sql.ErrNoRows) {
			continue
		}
		if err != nil {
			return err
		}
		clean := sanitizeItem(key, json.RawMessage(value))
		if _, err := db.ExecContext(r.Context(), `INSERT INTO kv(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO NOTHING`, device+":"+key, string(clean), updated); err != nil {
			return err
		}
		if _, err := db.ExecContext(r.Context(), `DELETE FROM kv WHERE key=?`, key); err != nil {
			return err
		}
		if updated != "" {
			_, _ = db.ExecContext(r.Context(), `INSERT INTO device_state(device_id,updated_at) VALUES(?,?) ON CONFLICT(device_id) DO UPDATE SET updated_at=MAX(updated_at,excluded.updated_at)`, device, updated)
		}
	}
	return nil
}

func (s *server) open(w http.ResponseWriter) (*sql.DB, bool) {
	params, err := function.ReadConfig()
	if err != nil {
		fail(w, http.StatusInternalServerError, "读参数失败")
		return nil, false
	}
	db, err := connect(params)
	if err != nil {
		fail(w, http.StatusInternalServerError, err.Error())
		return nil, false
	}
	return db, true
}

// ---- 来源限制与密码失败计数 -------------------------------------------------
func (s *server) allowOrigin(w http.ResponseWriter, r *http.Request, client string) bool {
	origin := r.Header.Get("Origin")
	w.Header().Set("Vary", "Origin")
	if client == "web" {
		sameOrigin := origin == "" && r.Header.Get("Sec-Fetch-Site") == "same-origin"
		if origin != s.webOrigin && !sameOrigin {
			fail(w, http.StatusForbidden, "网页来源不受允许")
			return false
		}
		w.Header().Set("Access-Control-Allow-Origin", s.webOrigin)
		w.Header().Set("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Voxance-Token, X-Voxance-Session, X-Voxance-Client")
		w.Header().Set("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
		return true
	}
	if origin != "" {
		fail(w, http.StatusForbidden, "客户端与网页会话不能混用")
		return false
	}
	return true
}

func remoteIP(r *http.Request) string {
	ip := strings.TrimSpace(strings.Split(r.Header.Get("X-Forwarded-For"), ",")[0])
	if ip == "" {
		ip = r.RemoteAddr
	}
	if len(ip) > 100 {
		ip = ip[:100]
	}
	return ip
}

type failWindow struct {
	Count int
	Until time.Time
}
type failLimiter struct {
	mu sync.Mutex
	m  map[string]failWindow
}

func newFailLimiter() *failLimiter { return &failLimiter{m: map[string]failWindow{}} }
func (l *failLimiter) blocked(key string, now time.Time) (bool, int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	v := l.m[key]
	if now.After(v.Until) {
		delete(l.m, key)
		return false, 0
	}
	return v.Count >= 5, int(v.Until.Sub(now).Seconds()) + 1
}
func (l *failLimiter) fail(key string, now time.Time) int {
	l.mu.Lock()
	defer l.mu.Unlock()
	v := l.m[key]
	if now.After(v.Until) {
		v = failWindow{Until: now.Add(15 * time.Minute)}
	}
	v.Count++
	if v.Count >= 5 {
		v.Until = now.Add(15 * time.Minute)
	}
	l.m[key] = v
	return v.Count
}
func (l *failLimiter) reset(key string) { l.mu.Lock(); delete(l.m, key); l.mu.Unlock() }

func checkPassword(params function.Config, got string) bool {
	// 云端只保存密码的 SHA-256 校验值，不保存可回读的密码明文。
	expected, err := params.Get("SYNC_TOKEN_SHA256")
	expected = strings.ToLower(strings.TrimSpace(expected))
	if err != nil || len(expected) != 64 || got == "" {
		return false
	}
	actual := digest(got)
	return subtle.ConstantTimeCompare([]byte(actual), []byte(expected)) == 1
}
func token(n int) (string, error) {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}
func digest(v string) string { h := sha256.Sum256([]byte(v)); return hex.EncodeToString(h[:]) }

var idPattern = regexp.MustCompile(`^[A-Za-z0-9_.:-]{1,100}$`)

func (s *server) handleSession(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		fail(w, http.StatusMethodNotAllowed, "只支持 POST")
		return
	}
	var in struct {
		DeviceID   string `json:"device_id"`
		DeviceName string `json:"device_name"`
		PublicKey  string `json:"public_key"`
		Password   string `json:"password"`
		Client     string `json:"client"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 32<<10)).Decode(&in); err != nil && err != io.EOF {
		fail(w, http.StatusBadRequest, "JSON 解析失败")
		return
	}
	client := r.Header.Get("X-Voxance-Client")
	if client == "" {
		client = in.Client
	}
	if client != "web" && client != "windows" {
		fail(w, http.StatusBadRequest, "客户端类型只能是 web 或 windows")
		return
	}
	if !s.allowOrigin(w, r, client) {
		return
	}
	key := remoteIP(r) + "|" + client
	if blocked, wait := s.limiter.blocked(key, time.Now()); blocked {
		w.Header().Set("Retry-After", fmt.Sprint(wait))
		fail(w, http.StatusTooManyRequests, "密码失败次数过多，15 分钟后再试")
		return
	}
	if client == "windows" && (!idPattern.MatchString(in.DeviceID) || len(in.PublicKey) < 64 || len(in.PublicKey) > 8192) {
		fail(w, http.StatusBadRequest, "设备 ID 或公钥格式不对")
		return
	}
	if in.DeviceID != "" && !idPattern.MatchString(in.DeviceID) {
		fail(w, http.StatusBadRequest, "设备 ID 格式不对")
		return
	}
	params, err := function.ReadConfig()
	if err != nil {
		fail(w, http.StatusInternalServerError, "读参数失败")
		return
	}
	password := r.Header.Get("X-Voxance-Token")
	if password == "" {
		password = in.Password
	}
	if !checkPassword(params, password) {
		s.limiter.fail(key, time.Now())
		fail(w, http.StatusUnauthorized, "密码不对")
		return
	}
	s.limiter.reset(key)
	raw, err := token(32)
	if err != nil {
		fail(w, http.StatusInternalServerError, "生成会话失败")
		return
	}
	ttl := webSessionTTL
	if client == "windows" {
		ttl = appSessionTTL
	}
	expires := time.Now().UTC().Add(ttl)
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	if client == "windows" {
		name := strings.TrimSpace(in.DeviceName)
		if name == "" {
			name = "Windows 电脑"
		}
		if len(name) > 100 {
			name = name[:100]
		}
		_, err = db.ExecContext(r.Context(), `INSERT INTO devices(id,name,public_key,last_seen) VALUES(?,?,?,?)
			ON CONFLICT(id) DO UPDATE SET name=excluded.name, public_key=excluded.public_key, last_seen=excluded.last_seen`, in.DeviceID, name, in.PublicKey, time.Now().UTC().Format(time.RFC3339))
		if err != nil {
			fail(w, http.StatusInternalServerError, "登记设备失败")
			return
		}
		if err := migrateLegacy(r, db, in.DeviceID); err != nil {
			fail(w, http.StatusInternalServerError, "迁移旧配置失败")
			return
		}
	}
	_, err = db.ExecContext(r.Context(), "INSERT INTO sessions(hash,device_id,client,expires_at) VALUES(?,?,?,?)", digest(raw), in.DeviceID, client, expires.Format(time.RFC3339))
	if err != nil {
		fail(w, http.StatusInternalServerError, "保存会话失败")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "session": raw, "expires_at": expires.Format(time.RFC3339), "device_id": in.DeviceID})
}

func (s *server) auth(w http.ResponseWriter, r *http.Request, db *sql.DB, want string) session {
	raw := r.Header.Get("X-Voxance-Session")
	if raw == "" || len(raw) > 200 {
		fail(w, http.StatusUnauthorized, "会话已失效，请重新登录")
		return session{}
	}
	var out session
	var exp string
	err := db.QueryRowContext(r.Context(), "SELECT hash,device_id,client,expires_at FROM sessions WHERE hash=?", digest(raw)).Scan(&out.Hash, &out.DeviceID, &out.Client, &exp)
	if err != nil {
		fail(w, http.StatusUnauthorized, "会话已失效，请重新登录")
		return session{}
	}
	out.Expiry, _ = time.Parse(time.RFC3339, exp)
	if time.Now().After(out.Expiry) || (want != "" && out.Client != want) {
		_, _ = db.ExecContext(r.Context(), "DELETE FROM sessions WHERE hash=?", out.Hash)
		fail(w, http.StatusUnauthorized, "会话已失效，请重新登录")
		return session{}
	}
	if !s.allowOrigin(w, r, out.Client) {
		return session{}
	}
	return out
}

func (s *server) handleLogout(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		fail(w, http.StatusMethodNotAllowed, "只支持 POST")
		return
	}
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	sess := s.auth(w, r, db, "")
	if sess.Hash == "" {
		return
	}
	_, _ = db.ExecContext(r.Context(), "DELETE FROM sessions WHERE hash=?", sess.Hash)
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}
