// voxance 配置同步：给桌面上装着的 voxance 读写云端配置。
//
// 两个接口：
//
//	GET  /state  取回 {items:{macros,marks,apps,aliases,llm,hotwords}, updated_at}
//	POST /state  写入 {items:{...}}，逐键 upsert，updated_at 由服务端打
//
// 鉴权只有一道：请求头 X-Voxance-Token 必须等于参数 SYNC_TOKEN 里的值。
// 这里不认用户身份 —— 它就是给本人那台 Windows 用的单机同步接口，
// 不存别人的数据，也没有按用户隔离的必要。网页管理站也用这把口令做「进入密码」。
package main

import (
	"context"
	"crypto/subtle"
	"database/sql"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"os"
	"time"

	tiana "github.com/tianacloud/sdk-go"
	tianasqlite "github.com/tianacloud/sdk-go-sqlite"
	"github.com/tianacloud/sdk-go/function"
)

// llm 是网页「AI 模型」那一页的落点（base_url / model / api_key 等），
// 本机拿它当 data/llm.json，环境变量优先。
// hotwords 是网页「识别热词」那一页的落点，本机拿它当 data/hotwords.json。
// tts 是网页「语音朗读」那一页的落点（开关、音色关键字、语速），本机当 data/tts.json 用，
// 主循环按 mtime 热重载，改完 2 秒内生效。
// voiceprint 是网页「声纹」那一页的落点（开关、阈值、续说秒数、注册时间）；
// 声纹模板不上云，本机自己留，见 voxance/cloud.py 的 LOCAL_ONLY。
var allowedKeys = map[string]bool{
	"macros":     true,
	"marks":      true,
	"apps":       true,
	"aliases":    true,
	"llm":        true,
	"hotwords":   true,
	"voiceprint": true,
	"tts":       true,
}

type payload struct {
	Items     map[string]json.RawMessage `json:"items"`
	UpdatedAt string                     `json:"updated_at,omitempty"`
}

func main() {
	http.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{"ok": true})
	})
	http.HandleFunc("/state", handleState)
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	log.Printf("listen on %s", port)
	if err := http.ListenAndServe(":"+port, nil); err != nil {
		panic(err)
	}
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func fail(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]any{"ok": false, "error": msg})
}

// authorize 只做一件事：头里的 token 和参数里的秘密是否一致。
func authorize(w http.ResponseWriter, r *http.Request, params function.Config) bool {
	expected, err := params.Get("SYNC_TOKEN")
	if err != nil || expected == "" {
		fail(w, http.StatusInternalServerError, "服务端没配 SYNC_TOKEN")
		return false
	}
	got := r.Header.Get("X-Voxance-Token")
	if got == "" {
		got = r.URL.Query().Get("token")
	}
	if subtle.ConstantTimeCompare([]byte(got), []byte(expected)) != 1 {
		fail(w, http.StatusUnauthorized, "token 不对")
		return false
	}
	return true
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
	connector, err := tianasqlite.NewConnector(tianasqlite.Config{
		Gateway:        tiana.Config{Endpoint: endpoint, Token: token},
		RequestTimeout: 30 * time.Second,
	})
	if err != nil {
		return nil, errors.New("数据库连接失败")
	}
	db := sql.OpenDB(connector)
	// 表不存在就直接建：换库、重建库都不用人工初始化
	if _, err := db.ExecContext(
		context.Background(), "CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL, updated_at TEXT NOT NULL)",
	); err != nil {
		db.Close()
		return nil, errors.New("建表失败：" + err.Error())
	}
	return db, nil
}

func handleState(w http.ResponseWriter, r *http.Request) {
	params, err := function.ReadConfig()
	if err != nil {
		fail(w, http.StatusInternalServerError, "读参数失败")
		return
	}
	if !authorize(w, r, params) {
		return
	}
	db, err := connect(params)
	if err != nil {
		fail(w, http.StatusInternalServerError, err.Error())
		return
	}
	defer db.Close()

	switch r.Method {
	case http.MethodGet:
		getState(w, r, db)
	case http.MethodPost:
		postState(w, r, db)
	default:
		w.Header().Set("Allow", "GET, POST")
		fail(w, http.StatusMethodNotAllowed, "只支持 GET / POST")
	}
}

func getState(w http.ResponseWriter, r *http.Request, db *sql.DB) {
	rows, err := db.QueryContext(r.Context(), "SELECT key, value, updated_at FROM kv")
	if err != nil {
		fail(w, http.StatusInternalServerError, "查询失败："+err.Error())
		return
	}
	defer rows.Close()

	items := map[string]json.RawMessage{}
	newest := ""
	for rows.Next() {
		var key, value, updated string
		if err := rows.Scan(&key, &value, &updated); err != nil {
			fail(w, http.StatusInternalServerError, "读取行失败")
			return
		}
		if !allowedKeys[key] {
			continue
		}
		if json.Valid([]byte(value)) {
			items[key] = json.RawMessage(value)
		} else {
			items[key] = json.RawMessage("{}")
		}
		if updated > newest {
			newest = updated
		}
	}
	if err := rows.Err(); err != nil {
		fail(w, http.StatusInternalServerError, "结果不完整")
		return
	}
	writeJSON(w, http.StatusOK, payload{Items: items, UpdatedAt: newest})
}

func postState(w http.ResponseWriter, r *http.Request, db *sql.DB) {
	body, err := io.ReadAll(io.LimitReader(r.Body, 4<<20))
	if err != nil {
		fail(w, http.StatusBadRequest, "读请求体失败")
		return
	}
	var in payload
	if err := json.Unmarshal(body, &in); err != nil {
		fail(w, http.StatusBadRequest, "JSON 解析失败")
		return
	}
	if len(in.Items) == 0 {
		fail(w, http.StatusBadRequest, "items 是空的")
		return
	}
	now := time.Now().UTC().Format(time.RFC3339)
	saved := []string{}
	for key, raw := range in.Items {
		if !allowedKeys[key] || !json.Valid(raw) {
			continue
		}
		if _, err := db.ExecContext(r.Context(),
			"INSERT INTO kv (key, value, updated_at) VALUES (?, ?, ?) "+
				"ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
			key, string(raw), now,
		); err != nil {
			fail(w, http.StatusInternalServerError, "写入 "+key+" 失败")
			return
		}
		saved = append(saved, key)
	}
	if len(saved) == 0 {
		fail(w, http.StatusBadRequest, "没有可写的键")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "saved": saved, "updated_at": now})
}
