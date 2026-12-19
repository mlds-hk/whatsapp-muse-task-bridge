# 架構

[English](architecture.md)

WhatsApp Muse Task Bridge 係一層**任務層**，唔係 WhatsApp 閘道。
佢坐喺可更換嘅閘道 adapter（v0.1 用 WAHA）同 agent（經內置 adapter
接 Muse，或者你自己嘅 agent）中間，負責令群組工作可靠嗰啲語義：
白名單、觸發、認領、心跳、接手、上下文、附件、同意同審計。

## 組件

```text
┌────────────────────┐   webhook (HMAC)   ┌──────────────────────────────────────┐
│ 閘道 adapter       │ ─────────────────► │ 橋接核心                             │
│ （v0.1 用 WAHA）   │ ◄───────────────── │  - 白名單 + 觸發閘門                 │
│                    │   發送文字／媒體   │  - 任務隊列 + 生命週期               │
│ WhatsApp           │                    │  - 上下文 + 附件                     │
│ 已連結裝置         │                    │  - token scope + IP 白名單           │
│ session            │                    │  - 審計記錄                          │
│                    │                    │  - SQLite 儲存                       │
└────────────────────┘                    └───────────────────┬──────────────────┘
                                                             │ HTTP API (bearer)
                                          ┌───────────────────▼──────────────────┐
                                          │ Agent adapter                        │
                                          │  - Muse adapter (30/0/300)           │
                                          │  - 或者你自己嘅 agent                │
                                          └──────────────────────────────────────┘
```

### 橋接核心

- 喺 `POST /webhook/waha` 接收閘道事件（經 HMAC 驗證）。
- 未儲存任何嘢之前先過白名單閘門：**白名單群組入面所有訊息都會儲存**
  做上下文（包括經 `message.any` 收到、手動發送嗰啲，呢啲永遠唔會
  觸發）；非白名單群組嘅內容唔會儲存（只供設定用嘅 discovery 只記
  chat ID + 到期時間）。Session 唔吻合嘅 webhook 會被忽略。
- 未建立工作之前先過觸發閘門：要 @ 橋接帳號，或者該訊息係回覆橋接
  訊息（回覆觸發常開，無開關可以熄）。
- 建立任務，任務上下文讀取上限係**最近 20 條訊息（預設）**（`CONTEXT_LIMIT`，1–200），加附件參照。呢個上限限制 agent 讀到幾多，
  唔係限制儲存幾多。
- 負責任務狀態、認領租約、心跳、接手、完成／失敗、回覆、
  保留期／清理同審計記錄。
- 持久化到資料目錄入面嘅 SQLite。唔需要外部資料庫、隊列或者
  雲端服務。

### 閘道 adapter

喺橋接同 WhatsApp session 之間做翻譯：入站事件送去 webhook，
出站文字／媒體送返入去。v0.1 附帶一個 adapter，俾 WAHA 用。
Adapter 邊界刻意收窄，咁加另一個閘道就唔使郁任務語義——見
[adapter-development.zh-HK.md](adapter-development.zh-HK.md)。

閘道持有 WhatsApp 已連結裝置 session。佢嘅儲存要當憑證材料看待：
邊個攞到，邊個就可以用嗰個號碼做嘢。

### Agent adapter

輪詢／認領任務、做嘢、做緊嗰陣回報心跳、經橋接回覆，然後完成或者
標記任務失敗。內置 Muse adapter 用 30 / 0 / 300 時間設定（Check interval 30s、
Queue up time 0、Platform Cron Job 後備 300s）；理由寫喺 README。
任何識講[HTTP API](api.zh-HK.md) 嘅程式都可以做 agent。

## 任務生命週期

```text
               已批准群組入面觸發
                        │
                        ▼
                   ┌─────────┐   認領     ┌─────────┐
                   │ pending │ ─────────► │ claimed │
                   └────▲────┘            └────┬────┘
                        │                      │
        認領逾時／      │        心跳          │ 完成
        接手            │      （續租約）      ├────────► completed
                        └──────────────────────┤
                                               │ 失敗
                                               └────────► failed
```

- **pending**——喺 `GET /api/pending` 入面等緊。
- **claimed**——一個 worker 持有租約（`POST /api/pending/claim`）。
  認領係獨佔嘅：兩個 worker 唔可以同時擁有同一個任務。
- **heartbeat（心跳）**——`POST /api/tasks/{id}/heartbeat` 喺工作進行
  期間續租約。`POST /api/heartbeat` 係 worker 層面嘅存活訊號，
  同任何單一任務分開。
- **handover（接手）**——`POST /api/tasks/{id}/handover` 將已認領任務
  主動交返隊列（worker 關閉緊、任務超出範圍）。認領單純到期（認領
  逾時內無心跳）就會自動接手。無論邊種，任務都唔會靜靜雞唔見咗。
- **completed / failed**——經 `POST /api/tasks/{id}/complete` /
  `.../fail` 進入嘅終結狀態，可以附帶摘要俾審計記錄。

回覆（`POST /api/reply`，文字最多 16000 個字元；
`POST /api/reply/media` 要同時有 `approved=true` 同 admin token）
會記錄喺任務之下，審計軌跡就睇到發送咗咩、由邊個 scope 發送、
幾時發送。Worker 名稱最多 64 個字元。出站速率限制會原子性咁預留
名額；確認訊息同提醒唔計入 agent 回覆上限。

## 資料流同最小化

- 非白名單群組同非觸發訊息唔會建立任務。但**白名單群組入面所有
  訊息都會儲存**——嗰個就係上下文儲存，同意必須涵蓋呢點。儲存
  唔係一個短嘅滾動緩衝區。
- 附喺任務上面嘅上下文喺讀取嗰陣有界限：最近 20 條訊息（預設，`CONTEXT_LIMIT` 1–200），
  由舊到新。附件按需經 `GET /api/media` 攞；檔案本身
  喺 WAHA 儲存入面（`/app/.media`），唔喺橋接資料庫。
- 保留期有時間界限，**但前提係營運者有排程清理**：
  `POST /api/admin/cleanup` 按攝入時間刪除超出保留期嘅記錄，
  無任何嘢會自動行佢。WAHA 媒體檔案要另外清理。審計記錄無 API
  endpoint；喺資料庫入面本地檢查。見
  [security-and-privacy.zh-HK.md](security-and-privacy.zh-HK.md) 同
  [risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)。

## 信任邊界

| 邊界 | 保護 |
|---|---|
| 閘道 → 橋接 webhook | 強制 HMAC 簽名驗證；session 唔吻合就忽略。 |
| Agent → 橋接 API | 分 scope 嘅 bearer token（`read`/`write`/`admin`）+ 可選 IP 白名單（留空 = 停用）；預設 bind `127.0.0.1`，非 loopback 要 `ALLOW_PUBLIC_BIND=true`。 |
| 橋接 → 閘道 | 閘道 API key；閘道唔公開暴露。 |
| 營運者 → admin scope | `admin` token 用於白名單、已發現 ID、清理、自我更新 check／apply／push／rollback；媒體回覆另外要 `approved=true`。 |
| 更新來源 → 橋接 | 只喺自我更新開啟嗰陣：來源 env 寫死、RSA 簽名更新包 + 逐檔 SHA-256 fail-closed 驗證、admin scope 觸發（或者明確 `auto` 模式）、備份 + 回滾。 |
| 群員 → 任務 | 白名單 + @ 觸發 + 群員同意（流程，唔係程式碼）。 |

橋接唔可以暴露俾公眾互聯網。如果 agent 喺另一部機上面行，
經私人網絡連接，同將佢嘅來源 IP 加入白名單。見
[deployment.zh-HK.md](deployment.zh-HK.md)。

## 自我更新（v0.2，opt-in，預設關閉）

自我更新原地換橋接自己嘅 code，令 container bootstrap 一次就夠，
唔使逐個版本重新部署。未設定 `SELF_UPDATE_ENABLED=true` 之前佢
係停用嘅；停用嗰陣，橋接永遠唔下載或者執行遠端程式碼。

```text
 寫死來源（只可 env 設定）        橋接（admin scope，有審計記錄）
 ------------------------        ---------------------------------
 GitHub release        ──┐
 私人 Gitea release    ──┼──► 驗 RSA 簽名 + 逐檔 SHA-256
 agent 推送（上載      ──┘    暫存（拒路徑穿越／symlink 逃逸）
   有簽名更新包）             compileall + 版本檢查
                              備份舊 code + 資料庫
                              原子切換 `current` symlink
                              exit 75 ──► wrapper／Docker 重啟
                                            │
                              wrapper 行 SELF_UPDATE_DIR/current
                              （`current` 唔存在就行 image code）
                                            │
                              健康？── 唔健康／crash-loop ──► 自動回滾
                                 │ 健康                        去上一版
                              保留上一版俾人手回滾
```

- **Wrapper 執行模型。** Image entrypoint 係一個 wrapper：
  `SELF_UPDATE_DIR/current`（預設 `/data/app/current`）存在就
  行佢，唔存在就行 image 內置 code。更新換 `current` symlink，
  以 exit code 75 退出，俾 wrapper／Docker restart policy 重新
  啟動。唔用 `docker.sock`、唔用 Docker API：橋接只可以換自己
  data volume 入面自己嘅 code。
- **一種更新包格式，三個來源。** GitHub release
  （`SELF_UPDATE_GITHUB_REPO`）、私人 Gitea
  （`SELF_UPDATE_GITEA_BASE_URL`／`SELF_UPDATE_GITEA_REPO`，
  唯讀 token）、agent API 推送（`SELF_UPDATE_AGENT_PUSH_ENABLED`），
  送嘅都係同一個有簽名 `tar.gz`：`manifest.json`（version、
  commit、逐檔 SHA-256）加 `manifest.json.sig`（RSA PKCS#1 v1.5，
  SHA-256），用 `SELF_UPDATE_PUBLIC_KEY`／
  `SELF_UPDATE_PUBLIC_KEY_FILE` 驗證。未簽／簽錯嘅包拒絕，
  fail closed。
- **來源 env 寫死。** 無 API 呼叫可以改更新嚟自邊度、或者要用
  邊條金鑰簽；改要喺 server 編輯 `.env` 並重啟。
- **模式。** `SELF_UPDATE_MODE=manual` 只查唔裝；`agent`（預設）
  喺 admin scope API 要求嗰陣安裝；`auto` 每隔
  `SELF_UPDATE_AUTO_INTERVAL_SECONDS` 檢查並無人值守安裝
  （明確 opt-in，風險最高）。
- **回滾係管線一部分**，唔係事後補救：切換前備份、喺
  `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` 內健康檢查、失敗或者
  crash-loop 自動回滾、保留上一版俾
  `POST /api/admin/update/rollback`。

自我更新本質上係遠端執行 code；威脅模型同營運者責任見
[self-update.zh-HK.md](self-update.zh-HK.md) 同
[security-and-privacy.zh-HK.md](security-and-privacy.zh-HK.md)。

## 刻意唔包嘅嘢
- **通告／公告 OCR** 同**本地 LLM 快速回覆。** 將來可能做嘅可選
  模組，永遠唔係核心，而且任何自動初步回覆都必須標明係咁。
- **多租戶／託管 SaaS。** 一個營運者、一個橋接、佢哋嘅群組。
- **群發或者行銷發送。** 設計上超出範圍；回覆以任務為範圍。
