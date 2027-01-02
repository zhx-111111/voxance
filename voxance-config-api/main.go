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
	"llm": true, "hotwords": true, "voiceprint": true, "tts": true, "wake": true,
}

const (
	maxBody       = 4 << 20
	maxKeyValue   = 256 << 10
	maxCiphertext = 16 << 10
	webSessionTTL = 72 * time.Hour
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
	mux.HandleFunc("/auth", s.handleAuth)
	mux.HandleFunc("/register", s.handleRegister)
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
		// 进入密码：网页第一次输入时注册，只存 SHA-256 摘要，留一行。
		`CREATE TABLE IF NOT EXISTS gate (id INTEGER PRIMARY KEY CHECK (id = 1), hash TEXT NOT NULL, created_at TEXT NOT NULL)`,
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
	if err != nil || len(expected) != 64 {
		return false
	}
	return matchHash(expected, got)
}

// matchHash 拿摘要和用户输入比，常量时间，长度不对直接否。
func matchHash(expected, got string) bool {
	if len(expected) != 64 || got == "" {
		return false
	}
	actual := digest(got)
	return subtle.ConstantTimeCompare([]byte(actual), []byte(expected)) == 1
}

// gateState 说明这把锁现在是哪种状态：
//
//	"db"   网页第一次输入时注册过的密码（正常状态，可在网页上重置）
//	"env"  0.2.0 之前留在 SYNC_TOKEN_SHA256 参数里的老口令，允许继续用，首次登录后自动写进库里
//	"none" 还没设过密码，网页登录页会切到「第一次使用：设置进入密码」
func gateState(ctx context.Context, db *sql.DB) (hash, source string) {
	var stored string
	err := db.QueryRowContext(ctx, "SELECT hash FROM gate WHERE id = 1").Scan(&stored)
	if err == nil {
		stored = strings.ToLower(strings.TrimSpace(stored))
		if len(stored) == 64 {
			return stored, "db"
		}
	} else if !errors.Is(err, sql.ErrNoRows) {
		return "", "none"
	}
	if params, err := function.ReadConfig(); err == nil {
		if v, err := params.Get("SYNC_TOKEN_SHA256"); err == nil {
			v = strings.ToLower(strings.TrimSpace(v))
			if len(v) == 64 {
				return v, "env"
			}
		}
	}
	return "", "none"
}

// validPassword 只要求够长、不是空白；口令由用户自己定，不做复杂度强迫。
func validPassword(p string) bool {
	runes := []rune(strings.TrimSpace(p))
	return len(runes) >= 8 && len(runes) <= 128
}

// handleAuth 让网页先问一句「这台后端设过密码吗」，决定显示登录框还是注册框。不泄露任何秘密。
func (s *server) handleAuth(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		fail(w, http.StatusMethodNotAllowed, "只支持 GET")
		return
	}
	if !s.allowOrigin(w, r, "web") {
		return
	}
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	_, source := gateState(r.Context(), db)
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "registered": source != "none", "source": source})
}

// handleRegister 首次设置进入密码：只允许一次，之后要换请用已登录的会话重置。
func (s *server) handleRegister(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		fail(w, http.StatusMethodNotAllowed, "只支持 POST")
		return
	}
	if !s.allowOrigin(w, r, "web") {
		return
	}
	var in struct {
		Password string `json:"password"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 16<<10)).Decode(&in); err != nil && err != io.EOF {
		fail(w, http.StatusBadRequest, "JSON 解析失败")
		return
	}
	password := r.Header.Get("X-Voxance-Token")
	if password == "" {
		password = in.Password
	}
	key := "register|" + remoteIP(r)
	if blocked, wait := s.limiter.blocked(key, time.Now()); blocked {
		w.Header().Set("Retry-After", fmt.Sprint(wait))
		fail(w, http.StatusTooManyRequests, "尝试太频繁，15 分钟后再试")
		return
	}
	if !validPassword(password) {
		s.limiter.fail(key, time.Now())
		fail(w, http.StatusBadRequest, "密码至少 8 位、最多 128 位")
		return
	}
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	if _, source := gateState(r.Context(), db); source != "none" {
		fail(w, http.StatusConflict, "已经设置过进入密码，请直接登录")
		return
	}
	_, err := db.ExecContext(r.Context(),
		"INSERT INTO gate(id, hash, created_at) VALUES(1, ?, ?) ON CONFLICT(id) DO NOTHING",
		digest(strings.TrimSpace(password)), time.Now().UTC().Format(time.RFC3339))
	if err != nil {
		fail(w, http.StatusInternalServerError, "保存密码失败")
		return
	}
	s.limiter.reset(key)
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "registered": true})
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
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	password := r.Header.Get("X-Voxance-Token")
	if password == "" {
		password = in.Password
	}
	hash, source := gateState(r.Context(), db)
	switch source {
	case "none":
		// 还没注册过：网页该显示「设置密码」，客户端该提示先上网页设一次。不算失败，不计数。
		fail(w, http.StatusForbidden, "这台后端还没设置进入密码，请先打开网页版设置一次")
		return
	}
	if !matchHash(hash, password) {
		s.limiter.fail(key, time.Now())
		fail(w, http.StatusUnauthorized, "密码不对")
		return
	}
	s.limiter.reset(key)
	if source == "env" {
		// 老口令平滑迁移：第一次登录成功就把同一个摘要写进库里，之后它才是唯一来源。
		if _, err := db.ExecContext(r.Context(),
			"INSERT INTO gate(id, hash, created_at) VALUES(1, ?, ?) ON CONFLICT(id) DO NOTHING",
			hash, time.Now().UTC().Format(time.RFC3339)); err != nil {
			log.Printf("迁移老口令失败：%v", err)
		}
	}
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

// ---- 设备与配置 -------------------------------------------------------------
func (s *server) handleDevices(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		fail(w, http.StatusMethodNotAllowed, "只支持 GET")
		return
	}
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	if sess := s.auth(w, r, db, "web"); sess.Hash == "" {
		return
	}
	rows, err := db.QueryContext(r.Context(), "SELECT id,name,public_key,last_seen FROM devices ORDER BY last_seen DESC")
	if err != nil {
		fail(w, http.StatusInternalServerError, "读取设备失败")
		return
	}
	defer rows.Close()
	list := []map[string]any{}
	for rows.Next() {
		var id, name, pub, seen string
		if rows.Scan(&id, &name, &pub, &seen) == nil {
			list = append(list, map[string]any{"id": id, "name": name, "public_key": pub, "last_seen": seen})
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "devices": list})
}

func requestedDevice(r *http.Request, sess session) (string, bool) {
	if sess.Client == "windows" {
		return sess.DeviceID, sess.DeviceID != ""
	}
	id := r.URL.Query().Get("device")
	return id, idPattern.MatchString(id)
}

func (s *server) handleState(w http.ResponseWriter, r *http.Request) {
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	sess := s.auth(w, r, db, "")
	if sess.Hash == "" {
		return
	}
	device, valid := requestedDevice(r, sess)
	if !valid {
		fail(w, http.StatusBadRequest, "先选择一台已登记的 Windows 设备")
		return
	}
	var registered int
	if err := db.QueryRowContext(r.Context(), `SELECT 1 FROM devices WHERE id=?`, device).Scan(&registered); err != nil {
		fail(w, http.StatusBadRequest, "这台设备尚未由 Windows 客户端登记")
		return
	}
	if sess.Client == "windows" {
		_, _ = db.ExecContext(r.Context(), "UPDATE devices SET last_seen=? WHERE id=?", time.Now().UTC().Format(time.RFC3339), device)
	}
	switch r.Method {
	case http.MethodGet:
		s.getState(w, r, db, device)
	case http.MethodPost:
		s.postState(w, r, db, device)
	default:
		w.Header().Set("Allow", "GET, POST")
		fail(w, http.StatusMethodNotAllowed, "只支持 GET / POST")
	}
}

func stateRows(r *http.Request, db *sql.DB, device string) (map[string]json.RawMessage, string, error) {
	rows, err := db.QueryContext(r.Context(), "SELECT key,value,updated_at FROM kv WHERE key LIKE ?", device+":%")
	if err != nil {
		return nil, "", err
	}
	defer rows.Close()
	items := map[string]json.RawMessage{}
	newest := ""
	for rows.Next() {
		var key, value, updated string
		if err := rows.Scan(&key, &value, &updated); err != nil {
			return nil, "", err
		}
		key = strings.TrimPrefix(key, device+":")
		if !allowedKeys[key] {
			continue
		}
		if json.Valid([]byte(value)) {
			items[key] = sanitizeItem(key, json.RawMessage(value))
		} else {
			items[key] = json.RawMessage("{}")
		}
		if updated > newest {
			newest = updated
		}
	}
	var global string
	if err := db.QueryRowContext(r.Context(), `SELECT updated_at FROM device_state WHERE device_id=?`, device).Scan(&global); err == nil && global != "" {
		newest = global
	} else if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return nil, "", err
	}
	return items, newest, rows.Err()
}
func (s *server) getState(w http.ResponseWriter, r *http.Request, db *sql.DB, device string) {
	items, newest, err := stateRows(r, db, device)
	if err != nil {
		fail(w, http.StatusInternalServerError, "查询失败")
		return
	}
	writeJSON(w, http.StatusOK, payload{Items: items, UpdatedAt: newest})
}
func validateItems(items map[string]json.RawMessage) error {
	if len(items) == 0 {
		return errors.New("items 是空的")
	}
	for key, raw := range items {
		if !allowedKeys[key] || !json.Valid(raw) {
			return fmt.Errorf("有不允许或格式错误的键：%s", key)
		}
		if len(raw) > maxKeyValue {
			return fmt.Errorf("%s 超过 256 KiB 单键上限", key)
		}
	}
	return nil
}
func (s *server) postState(w http.ResponseWriter, r *http.Request, db *sql.DB, device string) {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBody+1))
	if err != nil || len(body) > maxBody {
		fail(w, http.StatusRequestEntityTooLarge, "请求体超过 4 MiB")
		return
	}
	var in payload
	if err := json.Unmarshal(body, &in); err != nil {
		fail(w, http.StatusBadRequest, "JSON 解析失败")
		return
	}
	for key, raw := range in.Items {
		in.Items[key] = sanitizeItem(key, raw)
	}
	if err := validateItems(in.Items); err != nil {
		fail(w, http.StatusBadRequest, err.Error())
		return
	}
	_, current, err := stateRows(r, db, device)
	if err != nil {
		fail(w, http.StatusInternalServerError, "读取版本失败")
		return
	}
	if in.BaseUpdatedAt != current {
		items, _, _ := stateRows(r, db, device)
		writeJSON(w, http.StatusConflict, map[string]any{"ok": false, "error": "conflict", "current_updated_at": current, "items": items})
		return
	}
	now := time.Now().UTC().Format(time.RFC3339Nano)
	saved := []string{}
	tx, err := db.BeginTx(r.Context(), nil)
	if err != nil {
		fail(w, http.StatusInternalServerError, "开启写入失败")
		return
	}
	defer tx.Rollback()
	for key, raw := range in.Items {
		if string(raw) == "null" {
			if _, err := tx.ExecContext(r.Context(), `DELETE FROM kv WHERE key=?`, device+":"+key); err != nil {
				fail(w, http.StatusInternalServerError, "删除配置失败")
				return
			}
		} else if _, err := tx.ExecContext(r.Context(), `INSERT INTO kv(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at`, device+":"+key, string(raw), now); err != nil {
			fail(w, http.StatusInternalServerError, "写入失败")
			return
		}
		saved = append(saved, key)
	}
	if _, err := tx.ExecContext(r.Context(), `INSERT INTO device_state(device_id,updated_at) VALUES(?,?) ON CONFLICT(device_id) DO UPDATE SET updated_at=excluded.updated_at`, device, now); err != nil {
		fail(w, http.StatusInternalServerError, "保存版本失败")
		return
	}
	if err := tx.Commit(); err != nil {
		fail(w, http.StatusInternalServerError, "提交写入失败")
		return
	}
	sort.Strings(saved)
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "saved": saved, "updated_at": now})
}

// ---- API Key 密文一次性投递 -------------------------------------------------
func (s *server) handleKeyDeliveries(w http.ResponseWriter, r *http.Request) {
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	sess := s.auth(w, r, db, "")
	if sess.Hash == "" {
		return
	}
	switch r.Method {
	case http.MethodGet:
		if sess.Client != "windows" {
			fail(w, http.StatusForbidden, "只有目标 Windows 设备能取密文")
			return
		}
		rows, err := db.QueryContext(r.Context(), "SELECT id,provider_id,ciphertext,created_at FROM key_deliveries WHERE device_id=? ORDER BY created_at", sess.DeviceID)
		if err != nil {
			fail(w, http.StatusInternalServerError, "读取投递失败")
			return
		}
		defer rows.Close()
		list := []map[string]any{}
		for rows.Next() {
			var id, provider, cipher, at string
			if rows.Scan(&id, &provider, &cipher, &at) == nil {
				list = append(list, map[string]any{"id": id, "provider_id": provider, "ciphertext": cipher, "created_at": at})
			}
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "deliveries": list})
	case http.MethodPost:
		if sess.Client != "web" {
			fail(w, http.StatusForbidden, "只有网页能发起投递")
			return
		}
		var in struct {
			DeviceID   string `json:"device_id"`
			ProviderID string `json:"provider_id"`
			Ciphertext string `json:"ciphertext"`
		}
		if err := json.NewDecoder(io.LimitReader(r.Body, 32<<10)).Decode(&in); err != nil {
			fail(w, http.StatusBadRequest, "JSON 解析失败")
			return
		}
		if !idPattern.MatchString(in.DeviceID) || !idPattern.MatchString(in.ProviderID) || len(in.Ciphertext) == 0 || len(in.Ciphertext) > maxCiphertext {
			fail(w, http.StatusBadRequest, "设备、通道或密文格式不对")
			return
		}
		var exists int
		if db.QueryRowContext(r.Context(), "SELECT 1 FROM devices WHERE id=?", in.DeviceID).Scan(&exists) != nil {
			fail(w, http.StatusNotFound, "目标设备不存在")
			return
		}
		id, _ := token(18)
		_, err := db.ExecContext(r.Context(), "INSERT INTO key_deliveries(id,device_id,provider_id,ciphertext,created_at) VALUES(?,?,?,?,?)", id, in.DeviceID, in.ProviderID, in.Ciphertext, time.Now().UTC().Format(time.RFC3339))
		if err != nil {
			fail(w, http.StatusInternalServerError, "保存密文失败")
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "id": id})
	default:
		fail(w, http.StatusMethodNotAllowed, "只支持 GET / POST")
	}
}
func (s *server) handleKeyAck(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		fail(w, http.StatusMethodNotAllowed, "只支持 POST")
		return
	}
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	sess := s.auth(w, r, db, "windows")
	if sess.Hash == "" {
		return
	}
	var in struct {
		IDs []string `json:"ids"`
	}
	if json.NewDecoder(io.LimitReader(r.Body, 32<<10)).Decode(&in) != nil || len(in.IDs) == 0 || len(in.IDs) > 100 {
		fail(w, http.StatusBadRequest, "确认列表格式不对")
		return
	}
	for _, id := range in.IDs {
		if idPattern.MatchString(id) {
			_, _ = db.ExecContext(r.Context(), "DELETE FROM key_deliveries WHERE id=? AND device_id=?", id, sess.DeviceID)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

// ---- 崩溃报告（只有用户当次同意才调用） ------------------------------------
func (s *server) handleCrash(w http.ResponseWriter, r *http.Request) {
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	sess := s.auth(w, r, db, "")
	if sess.Hash == "" {
		return
	}
	switch r.Method {
	case http.MethodPost:
		if sess.Client != "windows" {
			fail(w, http.StatusForbidden, "只有 Windows 客户端能上报")
			return
		}
		var in struct {
			Version string `json:"version"`
			Message string `json:"message"`
			Stack   string `json:"stack"`
		}
		if json.NewDecoder(io.LimitReader(r.Body, 128<<10)).Decode(&in) != nil || strings.TrimSpace(in.Message) == "" {
			fail(w, http.StatusBadRequest, "报告格式不对")
			return
		}
		if len(in.Message) > 2000 {
			in.Message = in.Message[:2000]
		}
		if len(in.Stack) > 60000 {
			in.Stack = in.Stack[:60000]
		}
		if len(in.Version) > 40 {
			in.Version = in.Version[:40]
		}
		_, err := db.ExecContext(r.Context(), "INSERT INTO crashes(device_id,version,message,stack,created_at) VALUES(?,?,?,?,?)", sess.DeviceID, in.Version, in.Message, in.Stack, time.Now().UTC().Format(time.RFC3339))
		if err != nil {
			fail(w, http.StatusInternalServerError, "保存报告失败")
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true})
	case http.MethodGet:
		if sess.Client != "web" {
			fail(w, http.StatusForbidden, "只有网页能查看报告")
			return
		}
		rows, err := db.QueryContext(r.Context(), "SELECT id,device_id,version,message,stack,created_at FROM crashes ORDER BY id DESC LIMIT 50")
		if err != nil {
			fail(w, http.StatusInternalServerError, "读取报告失败")
			return
		}
		defer rows.Close()
		list := []map[string]any{}
		for rows.Next() {
			var id int
			var device, version, message, stack, at string
			if rows.Scan(&id, &device, &version, &message, &stack, &at) == nil {
				list = append(list, map[string]any{"id": id, "device_id": device, "version": version, "message": message, "stack": stack, "created_at": at})
			}
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "reports": list})
	case http.MethodDelete:
		if sess.Client != "web" {
			fail(w, http.StatusForbidden, "只有网页能清空报告")
			return
		}
		_, _ = db.ExecContext(r.Context(), "DELETE FROM crashes")
		writeJSON(w, http.StatusOK, map[string]any{"ok": true})
	default:
		fail(w, http.StatusMethodNotAllowed, "只支持 GET / POST / DELETE")
	}
}

// 网页明确点「试跑这一步」后才生成一次性请求；Windows 轮询执行并回执。
func (s *server) handleMacroRun(w http.ResponseWriter, r *http.Request) {
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	sess := s.auth(w, r, db, "")
	if sess.Hash == "" {
		return
	}
	if r.Method == http.MethodGet {
		if sess.Client != "windows" {
			fail(w, http.StatusForbidden, "只有 Windows 能取操作请求")
			return
		}
		rows, err := db.QueryContext(r.Context(), "SELECT id,name,step_index,created_at FROM macro_runs WHERE device_id=? AND status='queued' ORDER BY id LIMIT 10", sess.DeviceID)
		if err != nil {
			fail(w, http.StatusInternalServerError, "读取操作请求失败")
			return
		}
		defer rows.Close()
		items := []map[string]any{}
		for rows.Next() {
			var id, step int
			var name, at string
			if rows.Scan(&id, &name, &step, &at) == nil {
				items = append(items, map[string]any{"id": id, "name": name, "step_index": step, "created_at": at})
			}
		}
		rows.Close()
		for _, item := range items {
			_, _ = db.ExecContext(r.Context(), `UPDATE macro_runs SET status='running' WHERE id=? AND device_id=? AND status='queued'`, item["id"], sess.DeviceID)
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "items": items})
		return
	}
	if r.Method != http.MethodPost || sess.Client != "web" {
		fail(w, http.StatusForbidden, "只有网页能发起单步试跑")
		return
	}
	var in struct {
		DeviceID  string `json:"device_id"`
		Name      string `json:"name"`
		StepIndex int    `json:"step_index"`
	}
	if json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&in) != nil || !idPattern.MatchString(in.DeviceID) || strings.TrimSpace(in.Name) == "" || in.StepIndex < 0 || in.StepIndex > 999 {
		fail(w, http.StatusBadRequest, "试跑请求格式不对")
		return
	}
	if len(in.Name) > 100 {
		fail(w, http.StatusBadRequest, "操作名过长")
		return
	}
	var registered int
	if err := db.QueryRowContext(r.Context(), `SELECT 1 FROM devices WHERE id=?`, in.DeviceID).Scan(&registered); err != nil {
		fail(w, http.StatusBadRequest, "目标设备尚未登记，不能试跑")
		return
	}
	_, err := db.ExecContext(r.Context(), "INSERT INTO macro_runs(device_id,name,step_index,status,created_at) VALUES(?,?,?,'queued',?)", in.DeviceID, in.Name, in.StepIndex, time.Now().UTC().Format(time.RFC3339))
	if err != nil {
		fail(w, http.StatusInternalServerError, "保存试跑请求失败")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

func (s *server) handleMacroAck(w http.ResponseWriter, r *http.Request) {
	db, ok := s.open(w)
	if !ok {
		return
	}
	defer db.Close()
	sess := s.auth(w, r, db, "windows")
	if sess.Hash == "" {
		return
	}
	var in struct {
		ID     int    `json:"id"`
		Status string `json:"status"`
	}
	if r.Method != http.MethodPost || json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&in) != nil || in.ID <= 0 || (in.Status != "done" && in.Status != "failed") {
		fail(w, http.StatusBadRequest, "回执格式不对")
		return
	}
	_, err := db.ExecContext(r.Context(), "UPDATE macro_runs SET status=? WHERE id=? AND device_id=?", in.Status, in.ID, sess.DeviceID)
	if err != nil {
		fail(w, http.StatusInternalServerError, "保存回执失败")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}
