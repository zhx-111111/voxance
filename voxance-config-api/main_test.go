package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/tianacloud/sdk-go/function"
)

func TestSanitizeLegacySecretsAndNullDelete(t *testing.T) {
	raw := json.RawMessage(`{"api_key":"sk-old","model":"m","providers":[{"id":"p","api_key":"sk-old","model":"m"}]}`)
	clean := sanitizeItem("llm", raw)
	var value map[string]any
	if json.Unmarshal(clean, &value) != nil {
		t.Fatal("清理后不是合法 JSON")
	}
	if _, ok := value["api_key"]; ok {
		t.Fatal("旧顶层 Key 未清理")
	}
	provider := value["providers"].([]any)[0].(map[string]any)
	if _, ok := provider["api_key"]; ok {
		t.Fatal("旧通道 Key 未清理")
	}
	if got := string(sanitizeItem("macros", json.RawMessage(`null`))); got != "null" {
		t.Fatalf("null 删除标记被改动：%s", got)
	}
	if err := validateItems(map[string]json.RawMessage{"macros": json.RawMessage(`null`)}); err != nil {
		t.Fatalf("显式删除应通过校验：%v", err)
	}
}

func TestRoutesRegisterOnce(t *testing.T) {
	defer func() {
		if recovered := recover(); recovered != nil {
			t.Fatalf("路由重复注册会导致启动 panic：%v", recovered)
		}
	}()
	_ = routes(&server{webOrigin: "https://console.example", limiter: newFailLimiter()})
}
func TestValidateItems(t *testing.T) {
	valid := map[string]json.RawMessage{"tts": json.RawMessage(`{"enabled":true}`)}
	if err := validateItems(valid); err != nil {
		t.Fatal(err)
	}
	cases := []map[string]json.RawMessage{
		{},
		{"unknown": json.RawMessage(`{}`)},
		{"tts": json.RawMessage(`broken`)},
		{"tts": json.RawMessage(`"` + strings.Repeat("x", maxKeyValue+1) + `"`)},
	}
	for i, items := range cases {
		if err := validateItems(items); err == nil {
			t.Fatalf("case %d should fail", i)
		}
	}
}

func TestFailLimiter(t *testing.T) {
	l := newFailLimiter()
	now := time.Now()
	for i := 0; i < 4; i++ {
		l.fail("ip|web", now)
	}
	if blocked, _ := l.blocked("ip|web", now); blocked {
		t.Fatal("四次不该锁")
	}
	l.fail("ip|web", now)
	if blocked, _ := l.blocked("ip|web", now); !blocked {
		t.Fatal("五次应锁定")
	}
	l.reset("ip|web")
	if blocked, _ := l.blocked("ip|web", now); blocked {
		t.Fatal("成功登录后要清零")
	}
	for i := 0; i < 5; i++ {
		l.fail("ip|web", now)
	}
	if blocked, _ := l.blocked("ip|web", now.Add(16*time.Minute)); blocked {
		t.Fatal("过期后应解锁")
	}
}

func TestOriginIsolation(t *testing.T) {
	s := &server{webOrigin: "https://console.example"}
	for _, tc := range []struct {
		name, client, origin string
		want                 int
	}{
		{"web ok", "web", "https://console.example", http.StatusOK},
		{"web wrong", "web", "https://evil.example", http.StatusForbidden},
		{"windows", "windows", "", http.StatusOK},
		{"windows browser", "windows", "https://console.example", http.StatusForbidden},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := httptest.NewRequest(http.MethodGet, "/state", nil)
			if tc.origin != "" {
				r.Header.Set("Origin", tc.origin)
			}
			w := httptest.NewRecorder()
			if got := s.allowOrigin(w, r, tc.client); got != (tc.want == http.StatusOK) {
				t.Fatalf("allow=%v want %d", got, tc.want)
			}
			if tc.want != http.StatusOK && w.Code != tc.want {
				t.Fatalf("status %d", w.Code)
			}
		})
	}
}

func TestPasswordUsesOnlyStoredDigest(t *testing.T) {
	params := function.Config{"SYNC_TOKEN_SHA256": function.Parameter{Kind: "plain", Value: digest("correct horse")}}
	if !checkPassword(params, "correct horse") || checkPassword(params, "wrong") || checkPassword(params, "") {
		t.Fatal("密码摘要校验结果不对")
	}
	legacy := function.Config{"SYNC_TOKEN": function.Parameter{Kind: "plain", Value: "correct horse"}}
	if checkPassword(legacy, "correct horse") {
		t.Fatal("不再接受云端明文密码参数")
	}
}

func TestSessionTicketOnlyDigestStored(t *testing.T) {
	raw, err := token(32)
	if err != nil || len(raw) < 40 {
		t.Fatalf("token %q %v", raw, err)
	}
	if digest(raw) == raw || len(digest(raw)) != 64 {
		t.Fatal("数据库值必须是 SHA-256，不能是原票")
	}
}

func TestStripAPIPrefix(t *testing.T) {
	s := &server{webOrigin: "https://console.example", limiter: newFailLimiter()}
	h := stripAPIPrefix(routes(s))
	for _, path := range []string{"/healthz", "/api/healthz"} {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
		if rec.Code != http.StatusOK {
			t.Fatalf("%s 期望 200，实际 %d", path, rec.Code)
		}
	}
	// /api/session 必须落到 /session（GET 只支持 POST → 405），不能是 404
	for _, path := range []string{"/session", "/api/session"} {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
		if rec.Code != http.StatusMethodNotAllowed {
			t.Fatalf("%s 期望 405，实际 %d", path, rec.Code)
		}
	}
}

func TestPasswordPolicyAndHashMatch(t *testing.T) {
	// 注册口令：8~128 位，首尾空白不算
	for _, ok := range []string{"12345678", "  teacher-pass  ", strings.Repeat("a", 128)} {
		if !validPassword(ok) {
			t.Fatalf("%q 应当合法", ok)
		}
	}
	for _, bad := range []string{"", "  ", "1234567", strings.Repeat("a", 129)} {
		if validPassword(bad) {
			t.Fatalf("%q 应当被拒", bad)
		}
	}
	// 摘要比对：常量时间、长度不对直接否
	h := digest("correct horse")
	if !matchHash(h, "correct horse") || matchHash(h, "wrong") || matchHash("short", "x") {
		t.Fatal("摘要比对结果不对")
	}
}

func TestAuthAndRegisterRoutesAreMounted(t *testing.T) {
	s := &server{webOrigin: "https://console.example", limiter: newFailLimiter()}
	h := stripAPIPrefix(routes(s))
	// 没连库时会 500，但绝不能是 404：404 说明网页「首次设置密码」这条路根本没接上
	for _, tc := range []struct{ path, method string }{
		{"/api/auth", http.MethodGet},
		{"/auth", http.MethodGet},
		{"/api/register", http.MethodPost},
	} {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest(tc.method, tc.path, strings.NewReader(`{"password":"12345678"}`))
		req.Header.Set("Origin", "https://console.example")
		h.ServeHTTP(rec, req)
		if rec.Code == http.StatusNotFound {
			t.Fatalf("%s %s 不该是 404", tc.method, tc.path)
		}
	}
	// GET /register 只支持 POST
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/register", nil))
	if rec.Code != http.StatusMethodNotAllowed {
		t.Fatalf("GET /register 期望 405，实际 %d", rec.Code)
	}
}

func TestWakeKeyAllowed(t *testing.T) {
	// 唤醒词要能随设备同步，白名单漏了就永远是 400
	if !allowedKeys["wake"] {
		t.Fatal("allowedKeys 里缺 wake")
	}
	if err := validateItems(map[string]json.RawMessage{"wake": json.RawMessage(`{"phrases":["希沃希沃"],"threshold":0.25}`)}); err != nil {
		t.Fatalf("wake 校验失败：%v", err)
	}
}
