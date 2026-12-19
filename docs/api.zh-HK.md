# API

[English](api.md)

橋接核心嘅 HTTP JSON API。Muse adapter 係呢個 API 嘅一個 client；
你自己嘅 agent 可以係另一個。閘道 webhook 只入唔出，唔係
agent-facing 介面嘅一部分。

> 呢份文件描述目前合約（v0.2，包括 opt-in 自我更新）。如果隨附 code 同呢份文件唔一致，
> 其中一個有 bug——請連同你運行緊嘅版本一齊報告。欄位層面嘅
> schema 應該對照你部署嘅 release 確認。

## 認證同 scope

每個 `/api/*` 請求都需要 bearer token：

```http
Authorization: Bearer <token>
```

| Scope | Token | 可以 |
|---|---|---|
| `read` | `READ_TOKEN` | status、pending、messages、media |
| `write` | `WRITE_TOKEN` | claim、heartbeat、handover、complete、fail、reply（文字） |
| `admin` | `ADMIN_TOKEN` | allowlist、discovered IDs、cleanup、media replies（連 `approved=true`）、自我更新 status／check／apply／push／rollback |

規則：

- 俾每個使用者佢需要嘅最小 scope。Status dashboard 攞 `read`；
  agent 攞 `write`（如果佢輪詢就加 `read`）；`admin` 留俾營運者。
- 可選嘅 IP 白名單（`IP_ALLOWLIST`，留空 = 停用）做第二層執行。
  佢補充 token；唔取代 token。
- 橋接預設 bind `127.0.0.1`；任何非 loopback bind 需要
  `ALLOW_PUBLIC_BIND=true`。佢唔可以暴露俾公開互聯網。經
  loopback 或者私人網絡去接觸佢。
- Token 用 constant time 比較；認證失敗回傳 `401`（無/無效
  token）或者 `403`（token 有效、scope 唔夠或者來源 IP 唔喺
  白名單）。唔好記錄 token。

`GET /healthz` 唔需要認證，只回傳 liveness——無任務、群組或者
設定資料。如果你加 health 細節，保持咁樣；將細節放喺需要
`read` scope 嘅 `GET /api/status` 後面。

## Endpoint

### Health 同 status

| Method | Path | Scope | 用途 |
|---|---|---|---|
| `GET` | `/healthz` | — | Liveness probe。無敏感資料。 |
| `GET` | `/api/status` | read | 橋接/閘道 status、隊列深度、版本、uptime。 |

### 任務

| Method | Path | Scope | 用途 |
|---|---|---|---|
| `GET` | `/api/pending` | read | 列出 pending（未認領）任務。 |
| `POST` | `/api/pending/claim` | write | 認領一個 pending 任務；回傳任務連上下文同附件參照。 |
| `POST` | `/api/tasks/{id}/heartbeat` | write | 為你持有嘅任務續期認領租約。 |
| `POST` | `/api/tasks/{id}/handover` | write | 將已認領任務交返 pending 隊列。 |
| `POST` | `/api/tasks/{id}/complete` | write | 將已認領任務標記完成（可選摘要）。 |
| `POST` | `/api/tasks/{id}/fail` | write | 將已認領任務標記失敗（可選原因）。 |
| `POST` | `/api/heartbeat` | write | Worker 層面 liveness，獨立於任何任務。 |

認領語義：

- 認領係獨佔同有租約嘅。如果認領逾時之內無心跳到，任務會自動
  交返 pending。
- `handover` 係同一件事嘅主動版本（關機、超出範圍嘅任務）。
  寧願用佢，都唔好等租約到期。
- `complete` / `fail` 係終結狀態。完成咗嘅任務唔會重新排隊；
  如果群組需要更多工作，佢哋觸發一個新任務。
- 只有認領嘅 worker 先應該為佢嘅任務 heartbeat/complete/fail；
  喺 schema 要求嘅地方，喺請求入面包括你嘅 worker 身份，
  俾審計記錄可以歸屬動作。Worker 名最長 **64 個字元**。

### 訊息同媒體

| Method | Path | Scope | 用途 |
|---|---|---|---|
| `GET` | `/api/messages` | read | 白名單群組嘅儲存上下文，**最舊行先**，上限係最近 `CONTEXT_LIMIT` 條訊息（預設 20，範圍 1–200；`limit` 參數只可以要求更少，唔可以多過上限）。白名單群組入面所有訊息都會儲存；呢個 endpoint 只回傳嗰個近期窗口。 |
| `GET` | `/api/media` | read | 攞任務/訊息參照嘅附件。 |
| `POST` | `/api/reply` | write | 為已認領任務 send 文字回覆，去佢嘅群組。回覆文字最長 **16000 個字元**。 |
| `POST` | `/api/reply/media` | admin | Send 媒體回覆。需要請求 body 入面 `approved=true` **同** admin token **兩樣齊**；得一樣會被拒絕。 |

回覆係以任務為範圍嘅：你回覆任務嚟自嘅群組，唔係任意聊天。
無通用嘅「send 去任何號碼/群組」endpoint，加一個會改變項目嘅
風險概況——見 [adapter-development.zh-HK.md](adapter-development.zh-HK.md)。

出站速率限制會喺 send 之前原子咁預留一個位置，所以並行回覆
唔可以競逐衝過上限。確認同 pending 提醒唔計入 agent 回覆上限。

### 閘道 webhook（入站）

| Method | Path | Auth | 用途 |
|---|---|---|---|
| `POST` | `/webhook/waha` | HMAC 簽名 | 閘道事件（訊息、session 狀態）。 |

- 用 `WEBHOOK_HMAC_SECRET` 驗證簽名係**必須**嘅。無簽名或者
  簽錯嘅事件會被拒絕。無設定可以停用呢樣。
- Session 同設定嘅 session（`WAHA_SESSION`）唔吻合嘅事件會被忽略。
- 白名單群組入面所有訊息都會儲存做上下文（包括經 `message.any`
  手動 send 嗰啲，嗰啲永遠唔觸發）。只有有效觸發（@ 橋接、
  或者回覆橋接訊息——永遠開住，無開關）先建立任務。非白名單
  內容唔會儲存；喺只限設定用嘅 discovery 模式，只記錄
  chat ID + 到期時間。
- 呢個 endpoint 係俾你私人網絡上面嘅閘道用，唔係俾公開互聯網。

### Admin

| Method | Path | Scope | 用途 |
|---|---|---|---|
| `POST` | `/api/admin/allowlist` | admin | 將群組加入白名單（持久化），或者用 `{"action": "remove"}` 移除運行時加入嘅群組；env 設定嘅群組需要改 env + 重啟。 |
| `GET` | `/api/admin/discovered` | admin | 完整 discovered chat id（只限 discovery opt-in），俾營運者可以將佢哋加入白名單；status 輸出會遮蔽 id。 |
| `POST` | `/api/admin/cleanup` | admin | 按 ingest 時間刪除舊過 `RETENTION_DAYS` 嘅記錄。**唔係自動**——自己排程；無排程就咩都唔刪除。唔刪除 WAHA 儲存（`/app/.media`）入面嘅附件檔案；嗰啲分開清理。 |

白名單更改同清理運行都有審計記錄，下面所有自我更新動作都一樣。

### 自我更新（admin，opt-in，預設關閉）

自我更新（v0.2）未設定 `SELF_UPDATE_ENABLED=true` 之前係停用嘅；
停用嗰陣呢啲 endpoint 乜都唔安裝。來源（GitHub／私人 Gitea／
agent 推送）同簽名公鑰只可寫死喺環境變數——無 API 呼叫可以改
更新嚟自邊度、或者要用邊條金鑰簽。更新包係有簽名嘅 `tar.gz`
（`manifest.json` + `manifest.json.sig`）；未簽／簽錯嘅包拒絕，
fail closed。完整指南：[self-update.zh-HK.md](self-update.zh-HK.md)。

| Method | Path | Scope | 用途 |
|---|---|---|---|
| `GET` | `/api/admin/update/status` | admin | 目前 version／commit、模式（`manual`／`agent`／`auto`）、已設定來源、保留俾回滾嘅上一版、上次檢查／更新結果。 |
| `POST` | `/api/admin/update/check` | admin | 檢查已設定來源有無更新嘅有簽名更新包。唔安裝任何嘢；`manual` 模式唯一可用嘅更新動作。 |
| `POST` | `/api/admin/update/apply` | admin | 由已設定來源下載同安裝：`{"source": "github"}` 或者 `{"source": "gitea"}`。 |
| `POST` | `/api/admin/update/push` | admin | 直接上載有簽名更新包，raw `tar.gz` body 或者 JSON `{"package_base64": "..."}`。需要 `SELF_UPDATE_AGENT_PUSH_ENABLED=true`。 |
| `POST` | `/api/admin/update/rollback` | admin | 切返去保留嘅上一版並重啟。 |

成功嘅 apply／push／rollback 會備份舊 code 同資料庫、原子切換
`current` symlink、重啟橋接（exit code 75），所以程序退出嗰陣
連線可能中斷；經 `GET /api/admin/update/status` 同
`GET /healthz` 確認。新版本健康檢查唔過或者 crash-loop 就自動
回滾。自我更新係遠端執行 code：admin token 要同日常 agent
token 分開保管。無審計 API endpoint；審計
記錄存喺橋接資料庫，喺 host 上面本地檢查。移除群組會即刻停止
嚟自佢嘅新任務；明確決定佢現有任務同儲存上下文點處理，同埋
尊重成員嘅刪除要求（見 [risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)）。

## 典型 agent 迴圈

```text
loop:
  GET  /api/pending                 (read)
  if a task is waiting:
    POST /api/pending/claim         (write)   -> task + context + media refs
    GET  /api/media ...             (read)    -> attachments, if needed
    ... do the work, POST /api/tasks/{id}/heartbeat while it runs ...
    POST /api/reply                 (write)   -> answer in group
    POST /api/tasks/{id}/complete   (write)
  POST /api/heartbeat               (write)   -> worker liveness
```

Muse adapter 用 30 / 0 / 300 時間包裝呢個迴圈（30s 檢查、
0s queue-up、300s 平台後備）。你個 agent 應該保留呢個形狀——
快速檢查、無人為延遲、獨立後備——就算機制唔同都好。

## 錯誤同冪等性

- `400` 請求格式錯誤；`401` 無/無效 token；`403` scope 或者 IP
  唔容許；`404` 未知任務/資源；`409` 認領衝突（任務已經被
  認領/完成）；`5xx` 橋接/閘道失敗。
- 將 claim 嘅 `409` 當做「其他人贏咗」，唔好當做要盲目重試嘅錯誤。
- `complete`/`fail`/`handover` 嘅重試，對於已經處於嗰個狀態嘅
  任務應該可以安全重複，或者回傳 `409`——對照你嘅 release
  確認，無論點都防禦性咁寫 code。
- 永遠唔好喺未檢查第一次嘗試有無送達之前重試 send 回覆；
  群組入面重複訊息係用戶睇到嘅。有疑問嗰陣，重新 send 之前
  先檢查任務/訊息狀態。

## 版本

API 跟項目一齊版本化（見 `CHANGELOG.md`）。Breaking changes
會喺嗰度連遷移備註指出。目前無 `/v1` 前綴；如果引入一個，
舊路徑會喺移除之前記錄為 deprecated。
