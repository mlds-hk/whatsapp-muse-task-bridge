# WhatsApp Muse Task Bridge

**自架任務橋接：俾 Muse 入到你批准嘅 WhatsApp 群組做嘢。**

由 [MLDS](https://www.mlds.com.hk) 維護。

> **非官方項目；同 WhatsApp、Meta 或 Muse 無任何隸屬或背書關係。**
> WhatsApp 同 Meta 係 Meta Platforms, Inc. 嘅商標；Muse 係其擁有人嘅商標。
> 詳見 [docs/trademark.zh-HK.md](docs/trademark.zh-HK.md)。

[English](README.md) · [架構](docs/architecture.zh-HK.md) ·
[部署](docs/deployment.zh-HK.md) · [API](docs/api.zh-HK.md) ·
[安全與私隱](docs/security-and-privacy.zh-HK.md) ·
[風險與同意](docs/risk-and-consent.zh-HK.md) ·
[自我更新](docs/self-update.zh-HK.md)

---

## 點解要砌呢樣嘢——我哋嘅故事

- Muse 係一對一嘅：佢只係同*我*傾，同事入唔到嚟。
- 每件要成隊人傾嘅事都變成搬運工——摘要同截圖搬去 WhatsApp，
  回覆搬返嚟，決定散落兩處。
- 我變成每一輪嘅樽頸。

所以我哋砌咗缺咗嗰層中間層：一個專用公司號碼以清楚標明嘅 AI 助手
身份入群，平時唔出聲，有人 @ 先觸發；觸發變成**任務**——連同
上下文同附件認領、回報心跳、卡住交返隊列、喺群入面回覆人人睇到。
語音收發都得（揸車唔使打字），opt-in 簽名自我更新唔使坐喺電腦前
重新部署。

<details>
<summary>完整故事</summary>

我哋係一間香港嘅系統整合加 AI 公司。Muse 已經變成我哋日常工作一部分：
傾公司決定、設計同重做公司網站、睇產品 UI、寫建議書。效果好好，
但全部都係**一對一**。每個同事各有自己嘅 Muse 都解決唔到——咁只係
有三段私人對話，依然無一段係大家一齊嘅。

我哋真正想要嘅好簡單：**一個 WhatsApp 群，成隊人同 Muse 一齊傾**——
同事問，Muse 喺大家面前答，決定留喺一條 thread，人人碌得返。
WhatsApp 本來就係我哋團隊日日用嘅地方，唔使任何人裝多個 app。

點解做唔到？

- **Muse 無 WhatsApp 群組身份。** 無官方方法將你嘅 Muse 加入
  WhatsApp 群。
- **官方 WhatsApp Business API 係為一對一客戶訊息設計**，唔係俾
  一個 bot 坐喺內部團隊群入面。
- **現有 WhatsApp 閘道只識收發訊息。** 佢哋唔知咩叫「任務」：
  agent 忙緊、瞓咗或者做到一半死咗，觸發訊息就只係一條訊息，
  無人認領、無人知佢逾時、無人接手。

我哋而家真係咁做公司嘢：網站重建決定、logo 同命名揀選、產品 UI
檢視——傾一次，喺群入面，Muse 喺場。呢個 repo 就係嗰層中間層，
清理好之後開源，俾其他團隊都做到同一件事。

群入面亦用得語音，呢樣比想像中重要。揸車或者行緊路，冇人想打字：
@ 完助手，用語音講低要咩，agent 用語音覆返，成程唔使睇螢幕。
開完會，同事用語音補充返漏咗講嘅細節，agent 將佢整理成文字決定，
留喺同一條 thread。解釋長嘅時候，講出嚟快過打字，群員㩒嚟聽就得。
橋接負責傳送音訊同搞掂格式，令手機真係播到；語音轉文字、文字轉
語音，就係 agent 嗰邊嘅工作。

而橋接本身住喺一部無人想日日睇住嘅 server 上面，所以佢亦可以
自己更新自己：opt-in、有簽名嘅自我更新（v0.2）即係 container
bootstrap 一次就夠，之後唔使有人坐喺電腦前逐個版本重新部署——
你個 agent 喺佢平時做嘢嘅地方，就可以觸發一次經驗證、有備份同
回滾嘅更新。

</details>

## 呢個係咩，唔係咩

市面多數 WhatsApp 自動化工具只係「閘道」（gateway）：收訊息、發訊息。
呢個項目係閘道上面嗰層：將**已批准群組**入面嘅訊息，變成一個個
**任務（task）**，俾 agent（經內置 adapter 接 Muse）認領、處理、
回報心跳、交接、完成或者標記失敗——連同上下文、附件、群員同意同
審計記錄。

閘道本身只係可更換嘅 adapter。第一版用
[WAHA](https://waha.devlike.pro/)；WAHA 唔係產品本身，任務語義唔依賴佢。

呢個項目**唔係**：

- WhatsApp、Meta 或 Muse 嘅官方產品、整合或者 API；
- 群發、行銷、陌生開發工具；
- 偷睇你唔係成員嘅群組、或者喺人唔知情下監察人嘅工具；
- 保證唔封號嘅方案（見下面「封號風險」）。

### 功能（核心 + Muse adapter）

- **白名單行先。** 只有明確批准嘅群組先可以產生任務。**已批准群組入面
  所有訊息都會儲存**喺你部 server（唔係淨係觸發咗嗰啲），任務先有近期
  上下文；非白名單群組嘅訊息唔會儲存（discovery 模式只記 chat ID 同
  到期時間，唔記內容）。無「全部都聽」模式——但批准一個群即係儲存佢
  全部訊息，群員同意必須涵蓋呢點（見
  [docs/risk-and-consent.zh-HK.md](docs/risk-and-consent.zh-HK.md)）。
- **明確觸發。** 要 @ 橋接帳號、或者回覆橋接訊息（回覆觸發常開，
  無開關可以熄）先開任務。群入面普通傾偈唔會變任務——但喺已批准
  群組入面仍然會儲存做上下文（見上）。
- **任務生命週期。** `pending → claimed →（heartbeat）→ completed / failed`，
  有認領逾時同**接手（handover）**：worker 死咗或者卡住，任務會返去
  隊列，唔會靜靜雞唔見咗。
- **上下文同附件。** 已批准群組所有訊息都會儲存；agent 讀任務上下文
  嗰陣只會攞到**最近 20 條（預設）**（`CONTEXT_LIMIT`，1–200）加附件參照，
  經 API 攞。
- **語音收發。** Agent 可以喺群入面用語音訊息回覆——內置
  `voice.py` 將音訊轉做 mono 48kHz Opus `.oga`（手機穩定播到嘅
  語音格式；需要 `ffmpeg`），經 media API 發送。群員嘅語音訊息會
  以附件形式入任務上下文，agent 可以跟人哋講咗咩做嘢，唔係淨係
  睇打咗咩字。語音轉文字同文字轉語音本身係 agent 嘅工作；橋接
  負責傳送音訊同搞掂格式。見
  [Muse adapter README 語音節](adapters/muse/README.zh-HK.md#語音voicepy)。
- **同意同審計。** 群員要知有 agent 喺度、**群入面所有訊息都會儲存**
  喺營運者 server、agent 會讀最近 20 條（預設，`CONTEXT_LIMIT` 1–200）做任務上下文
  （見 [docs/risk-and-consent.zh-HK.md](docs/risk-and-consent.zh-HK.md)）。
  認領、回覆、管理動作都有審計記錄。
- **分權存取。** Bearer token 分 `read` / `write` / `admin` 三種 scope，
  IP 白名單做第二層，閘道 webhook 必須驗 HMAC，預設只 bind `127.0.0.1`。
- **自架。** 你部 server、你個號碼、你嘅資料。SQLite 儲存、
  Docker Compose 部署、無 telemetry、唔會偷偷連返嚟。
- **有簽名自我更新（v0.2，opt-in，預設關閉）。** Container
  bootstrap 一次；之後由寫死嘅 GitHub 或者私人 Gitea release
  原地更新，或者由你個 agent 推送有簽名更新包——驗簽名同
  checksum、備份舊 code 同資料庫、新版本唔健康自動回滾、
  唔用 `docker.sock`。唔使人手重新部署。見
  [docs/self-update.zh-HK.md](docs/self-update.zh-HK.md)。

唔包：通告 OCR、本地 LLM 快速回覆（見「Roadmap」）。自我更新
由 v0.2 起已包，但嚴格 opt-in：`SELF_UPDATE_ENABLED=false`
（預設）嗰陣，橋接永遠唔會下載或者執行遠端 code。

## 架構

```text
 WhatsApp 群組          閘道 adapter            任務橋接（本 repo）          Agent
 （已批准）             （v0.1 用 WAHA）         -------------------         -----
      |                       |                        |                      |
      |  @ 訊息               |                        |                      |
      |---------------------->|  POST /webhook/waha    |                      |
      |                       |  （HMAC 簽名）-------->|  白名單 + 觸發檢查   |
      |                       |                        |  建立任務            |
      |                       |                        |                      |
      |                       |                        |  GET /api/pending    |
      |                       |                        |<---------------------|
      |                       |                        |  POST .../claim      |
      |                       |                        |<---------------------|
      |                       |                        |  心跳 / 上下文       |
      |                       |                        |<-------------------->|
      |  群內回覆             |  閘道發送 API          |  POST /api/reply     |
      |<----------------------|<-----------------------|<---------------------|
      |                       |                        |  complete / fail     |
      |                       |                        |<---------------------|
```

橋接管任務狀態（SQLite）、白名單、token scope 同審計記錄；
閘道管 WhatsApp session；agent 管做嘢本身。三部分任何一部分
都可以換，唔使重寫另外兩部分。詳見 [docs/architecture.zh-HK.md](docs/architecture.zh-HK.md)。

**行喺邊：**橋接同 WAHA 喺你自己控制嘅機上面用 Docker 行——
Linux server、Synology NAS（Container Manager）、mini PC，或者你
控制嘅 VM 都得。Muse 喺另一邊，經私人網絡連入橋接 API（參考
部署用 [Tailscale](https://tailscale.com/)：Muse 經維護者自己個
tailnet 連入佢部 server）。唔使公網 IP、唔使 port-forward、任何
嘢都唔暴露去公網；WAHA 更加永遠唔暴露。詳見
[行喺邊](docs/deployment.zh-HK.md#行喺邊)。

## 叫你個 agent 裝

多數人唔會自己人手裝——佢哋會叫自己個 AI agent 裝。呢個 repo
就係為咁寫：[docs/agent-install.zh-HK.md](docs/agent-install.zh-HK.md)
係俾 agent 跟住行嘅逐步指南（每步有驗證、邊啲位必須停低問你、
故障對照表），`scripts/setup.py` 一句指令生成成份 `.env` 連新
secret。複製呢段 prompt 俾你個 agent：

```text
幫我喺我部 server 安裝 <repository-url> 嘅 WhatsApp Muse Task Bridge。
跟足 repo 入面 docs/agent-install.zh-HK.md 逐步做，每步驗證。
用專用 WhatsApp 號碼（我會話你知邊個），唔准將橋接或者 WAHA
暴露去公網，唔准經 chat 傳 secret，指南標明嘅每個決定位都要
停低問我——特別係我掃 QR code 之前，同加任何群入白名單之前。
```

想自己人手裝？下面就係手動路徑。

## 快速開始

### 前置條件

- 一部你控制嘅 server 或者 VM，裝咗 Docker 同 Docker Compose。
- 一個**專用 WhatsApp 號碼**俾橋接用（強烈建議，見「封號風險」）。
  唔好用私人號碼。
- 一個群員知有 agent 加入、而且同意嘅群組。
- Muse（用內置 adapter），或者你自己寫識講 [HTTP API](docs/api.zh-HK.md) 嘅 agent。

### 1. 設定

```sh
git clone <repository-url> whatsapp-muse-task-bridge
cd whatsapp-muse-task-bridge
cp .env.example .env   # 如有；無就跟下表自己建 .env
# 或者一句指令生成連新 secret 嘅現成 .env：
# python3 scripts/setup.py
```

Secret 要長、隨機、唔好重用其他地方嘅密碼或者 token：

```sh
openssl rand -hex 32   # 下面每個 secret 各行一次
```

最少要嘅 `.env`（完整表見「設定」）：

```dotenv
# API token，三種 scope 各一個，全部唔同
READ_TOKEN=換成長隨機 secret
WRITE_TOKEN=換成另一個長隨機 secret
ADMIN_TOKEN=換成第三個長隨機 secret

# 閘道（WAHA）+ webhook
WAHA_API_KEY=換成長隨機 secret
WEBHOOK_HMAC_SECRET=換成另一個長隨機 secret
WAHA_DASHBOARD_USERNAME=replace-me-dashboard-user
WAHA_DASHBOARD_PASSWORD=換成長隨機密碼

# 群組政策。第一次：ALLOWED_CHAT_IDS 留空、DISCOVERY_ENABLED=true，
# 用 discovery-first 流程攞群組 ID（見 docs/deployment.zh-HK.md），填返之後
# 熄 discovery。正常運作時 ALLOWED_CHAT_IDS 必須填真群組 ID（@g.us）。
ALLOWED_CHAT_IDS=
DISCOVERY_ENABLED=true
# 橋接帳號自己嘅 identifier：配對後喺 WAHA dashboard／session 資訊
# 讀 session 自己嘅「me」ID（@c.us 結尾）
BOT_IDENTIFIERS=00000000000@c.us
IP_ALLOWLIST=

# 行為
RETENTION_DAYS=90
CONTEXT_LIMIT=20
```

### 2. 掃 QR 之前嘅安全檢查

**連結號碼之前**做晒，唔好連咗先補鑊：

- [ ] 專用號碼，唔係私人或者主要業務號碼。
- [ ] 每位群員都知有 agent 加入、知**群入面所有訊息都會儲存**喺你部
      server、agent 讀最近 20 條（預設，`CONTEXT_LIMIT`）做上下文加附件、而且同意。
- [ ] `ALLOWED_CHAT_IDS` 只係你想加嘅群（只可以喺 discovery-first 設定
      期間留空並開 `DISCOVERY_ENABLED=true`；唔好留 placeholder，
      唔好加未同意嘅群）。
- [ ] 所有 token 同 webhook HMAC secret 都係長、隨機、獨一無二。
- [ ] 橋接只 bind `127.0.0.1`（或者私人介面），**唔可以**俾公網入到。
      Agent 喺第二部機嘅話，經私人網絡（例如 VPN / overlay network）連，
      並設定 `IP_ALLOWLIST`——唔好做 port forward。
- [ ] WAHA 自己嘅 dashboard/API 都無公開，API key 已設定。
- [ ] 讀咗 [docs/risk-and-consent.zh-HK.md](docs/risk-and-consent.zh-HK.md)，
      接受帳號風險。

### 3. 啟動

```sh
docker compose up -d
curl -s http://127.0.0.1:8787/healthz
```

跟住用專用號碼部電話掃閘道 QR code 連結（WhatsApp「設定 → 已連結裝置」）。
隨附 Compose 入面 WAHA 唔發佈任何 port；配對嗰陣先加一個臨時 Compose
override，只喺 host loopback（`127.0.0.1`）發佈 WAHA port，入 dashboard
建立 `default` session、掃 QR、喺 session 資訊抄低橋接帳號自己嘅 ID
填 `BOT_IDENTIFIERS`，之後移除 override 並重啟。跟住 discovery-first：
`DISCOVERY_ENABLED=true`、`ALLOWED_CHAT_IDS` 留空，喺群入面發任何訊息，
用 `GET /api/admin/discovered`（admin token）攞群組 ID，填入
`ALLOWED_CHAT_IDS`、`DISCOVERY_ENABLED=false`、重啟。完整步驟連 override
範例見 [docs/deployment.zh-HK.md](docs/deployment.zh-HK.md)。之後喺群入面 @ 橋接帳號，
確認任務出現：

```sh
curl -s -H "Authorization: Bearer $READ_TOKEN" \
  http://127.0.0.1:8787/api/pending
```

完整部署、升級、備份同移除：[docs/deployment.zh-HK.md](docs/deployment.zh-HK.md)。

## 設定

| 變數 | 預設 | 用途 |
|---|---|---|
| `BRIDGE_BIND_HOST` / `BRIDGE_BIND_PORT` | `127.0.0.1` / `8787` | 直接行嗰陣 bind 邊個介面／port。隨附 Compose 只喺 host loopback `127.0.0.1:8787` 發佈橋接，WAHA 完全唔發佈 port。 |
| `READ_TOKEN` | —（必填） | Bearer token，`read` scope（pending／messages／media／status）。 |
| `WRITE_TOKEN` | —（必填） | Bearer token，`write` scope（claim／heartbeat／reply／complete／fail）。 |
| `ADMIN_TOKEN` | —（必填） | Bearer token，`admin` scope（白名單、cleanup、media 回覆）。 |
| `IP_ALLOWLIST` | 空（= 停用） | 容許呼叫 API 嘅來源 IP/CIDR，逗號分隔。留空即停用呢層；agent 經私人網絡連入先設定。第二層，唔代替 token。 |
| `ALLOW_PUBLIC_BIND` | `false` | Bind 任何非 loopback 地址必須設 `true`，否則橋接拒絕啟動。隨附 Compose 喺 container 內設定（host 側仍然只發佈 loopback）。 |
| `DISCOVERY_ENABLED` | `false` | 只供設定期間：記錄非白名單 chat 嘅 ID + 到期時間（唔記內容），經 `GET /api/admin/discovered` 攞群組 ID。填好 `ALLOWED_CHAT_IDS` 後熄咗佢。 |
| `WAHA_BASE_URL` / `WAHA_SESSION` | `http://waha:3000` / `default` | 閘道 adapter 位址同 session 名。 |
| `WAHA_API_KEY` | —（必填） | 閘道 API key。 |
| `WEBHOOK_HMAC_SECRET` | —（必填） | 共享 secret；webhook 簽名會驗，無簽名一律拒絕。 |
| `DB_PATH` | `/data/bridge.db`（Compose volume） | SQLite 資料庫路徑。 |
| `RETENTION_DAYS` | `90` | 保留期，按記錄入庫時間計。Cleanup **唔會自動行**：要自己排程 `POST /api/admin/cleanup`（cron 範例見 [docs/deployment.zh-HK.md](docs/deployment.zh-HK.md)），唔排程就永遠唔刪。附件本體喺 WAHA 儲存（`/app/.media`），要另外清理。 |
| `CLAIM_TIMEOUT_SECONDS` | `600` | 認領咗但咁耐無心跳，任務返隊列。 |
| `ALLOWED_CHAT_IDS` / `BOT_IDENTIFIERS` | —（必填） | 白名單 chat ID（只可以喺第一次設定、`DISCOVERY_ENABLED=true` 期間留空；正常運作必填）；橋接帳號自己嘅 identifier，喺 WAHA dashboard／session 資訊攞，用嚟偵測 @ 觸發。 |
| `TRIGGER_KEYWORDS` | 空 | 可選額外觸發關鍵字。空 = 只有 @／回覆觸發（回覆觸發常開，無開關）。 |
| `CONTEXT_LIMIT` | `20` | Agent 可以讀幾多條最近訊息做任務上下文（1–200；超出範圍或非整數會拒絕啟動）。改大即係 agent 讀多啲群組歷史，群員同意範圍要跟住覆蓋。 |
| `RATE_LIMIT_PER_HOUR` / `RATE_LIMIT_MIN_INTERVAL_SECONDS` | `60` / `2` | 發送節奏上限。保持低頻。 |
| `ACK_ENABLED` / `ACK_TEXT` | `false` / `Received - working on it.` | 可選即時確認訊息：任務建立嗰陣先喺群組回一句，agent 之後先正式回覆。預設關閉；開咗每個觸發多一條發送訊息。 |
| `REMINDER_ENABLED` / `REMINDER_TEXT` / `PENDING_REMINDER_SECONDS` | `false` / `Still waiting for a reply on the message above.` / `300` | 可選逾時提醒：任務超過 `PENDING_REMINDER_SECONDS`（30–86400）未有人認領就喺群組提醒。預設關閉。 |
| `MEDIA_MAX_BYTES` / `MAX_REQUEST_BYTES` | `16777216`（16 MiB）/ `25165824`（24 MiB） | 媒體回覆同單一 API 請求大小上限。`MAX_REQUEST_BYTES` 要預留 base64 媒體額外空間，唔夠橋接會拒絕啟動。 |
| `GATEWAY_TIMEOUT_SECONDS` | `15` | 呼叫 gateway adapter（WAHA）嘅逾時秒數。 |
| `DISCOVERY_TTL_SECONDS` | `3600` | 設定探索期間，已發現群組 ID 保留幾耐（60–604800）。 |
| `SELF_UPDATE_ENABLED` / `SELF_UPDATE_MODE` | `false` / `agent` | Opt-in 有簽名自我更新（v0.2）。模式：`manual`（只查唔裝）、`agent`（admin API 觸發）、`auto`（定時檢查 + 自動裝）。見 [docs/self-update.zh-HK.md](docs/self-update.zh-HK.md)。 |
| `SELF_UPDATE_PUBLIC_KEY` / `SELF_UPDATE_PUBLIC_KEY_FILE` | — | 更新包必須用嚟簽名嘅 RSA 公鑰（PEM 內嵌或者檔案）。未簽／簽錯嘅包一律拒絕。 |
| `SELF_UPDATE_GITHUB_REPO`（加可選 `SELF_UPDATE_GITHUB_TOKEN`） | — | 寫死嘅 GitHub 更新來源，`owner/name`。來源只可 env 設定，API 改唔到指向。 |
| `SELF_UPDATE_GITEA_BASE_URL` / `SELF_UPDATE_GITEA_REPO` / `SELF_UPDATE_GITEA_TOKEN` | — | 寫死嘅私人 Gitea 更新來源；token 唯讀。 |
| `SELF_UPDATE_AGENT_PUSH_ENABLED` | `false` | 容許你個 agent 經 `POST /api/admin/update/push` 推送有簽名更新包。 |
| `SELF_UPDATE_DIR` / `SELF_UPDATE_AUTO_INTERVAL_SECONDS` / `SELF_UPDATE_MAX_PACKAGE_BYTES` / `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` | `/data/app`／見 `.env.example` | 更新目錄、auto 檢查間隔、更新包大小上限、自動回滾前嘅健康檢查逾時。 |

你 checkout 入面嘅變數名以隨附 `.env.example`／Compose 檔為準；
如果同呢張表唔同，以隨附檔案為準，呢張表係 bug，請報告。

## 安全預設

- **預設 loopback。** 橋接 bind `127.0.0.1`；bind 任何非 loopback
  地址要明確設 `ALLOW_PUBLIC_BIND=true`。
- **Token 分 scope。** `read` 唔可以回覆；`write` 唔可以做管理；
  `admin` 只做白名單／cleanup／media 回覆。每個使用者俾最細夠用嘅 scope，
  漏咗就換。
- **IP 白名單做第二層**，喺 token 之上，適合 agent 經私人網絡連入嘅部署。
- **Webhook HMAC 必須。** 閘道事件驗唔到簽名就拒絕；無「信 LAN」模式。
- **白名單 + 觸發。** 唔喺白名單，無任務。無 @／回覆，無任務。
  已批准群組所有訊息都會儲存；agent 只讀最近 20 條（預設，`CONTEXT_LIMIT` 1–200）做上下文。
  Media 回覆要**同時**有請求入面 `approved=true` 同 admin token。
  發送限流用原子預留；ack 同 reminder 唔計入 agent 回覆限額。
- **無 telemetry；自我更新係 opt-in 而且有簽名。** 橋接唔會
  連返嚟。自我更新（v0.2）預設關閉；開啟嗰陣，只會安裝用你
  設定嘅金鑰簽名、嚟自環境變數寫死來源嘅更新包，連備份同
  回滾——因為自我更新即係遠端執行 code，簽名金鑰同 admin
  token 要相應保管。無論開定關，人手、可審核嘅更新都照樣得
  （見 [docs/self-update.zh-HK.md](docs/self-update.zh-HK.md) 同
  [docs/deployment.zh-HK.md](docs/deployment.zh-HK.md)）。
- **保留期有限——如果你有排程。** `POST /api/admin/cleanup` 按入庫
  時間刪過咗 `RETENTION_DAYS` 嘅記錄，但無嘢會自動行佢：要自己排程
  （例如 cron），唔排程永遠唔刪。WAHA 入面嘅附件本體（`/app/.media`）
  唔會俾 cleanup 刪，要另外處理。

威脅模型同加固清單：[docs/security-and-privacy.zh-HK.md](docs/security-and-privacy.zh-HK.md)。
報告漏洞：[SECURITY.zh-HK.md](SECURITY.zh-HK.md)。

## Muse adapter

內置 adapter 將 Muse 接去橋接嘅任務隊列，參考節奏係 **30 / 0 / 300**：

| 設定 | 數值 | 意思 |
|---|---|---|
| Check interval | `30` 秒 | 檢查器幾耐 poll 一次 `GET /api/pending`。 |
| Queue up time | `0` 秒 | 有任務即刻喚醒 agent，唔故意等。 |
| Platform Cron Job interval | `300` 秒 | 平台層慢速後備檢查，檢查器卡住都唔會靜靜雞吞咗任務。 |

點解要三個數：淨係 poll 會卡（VM 瞓咗、檢查器死咗），而卡住同
「無嘢做」表面一模一樣——群入面等緊回覆嗰陣，呢個係最差嘅失敗模式。
快檢查俾反應快，queue up 0 唔加人為延遲，300 秒平台後備
封頂最長沉默時間。心跳（`POST /api/tasks/{id}/heartbeat`）加認領
逾時／接手就管另一邊：agent 做做吓死咗，任務唔會跟住陪葬。

Adapter 合約同自寫 adapter：[docs/adapter-development.zh-HK.md](docs/adapter-development.zh-HK.md)。

## 香港落地

項目名唔加「HK」，亦無香港 fork——全世界同一套 code。
香港係**落地層**：

- **繁體中文文件**：即係呢份，以香港中小企角度寫。
- **廣東話教學與玩法**：[muse.com.hk](https://muse.com.hk)
  （非官方香港 Muse 用戶站，MLDS 營運）——香港用家可以去睇廣東話玩法同教學。
- **本地部署支援**：[MLDS](https://www.mlds.com.hk) 為香港中小企提供付費部署、整合同支援，
  喺你自己基建行，但唔使自己營運。見 [docs/support.zh-HK.md](docs/support.zh-HK.md)。

對中小企嚟講，實際用法通常係：一個專用號碼入公司內部群
（例如營運、客服支援、項目群），同事 @ 一下就開任務俾 Muse
查資料、整理文件、草擬回覆，人再確認先發出。唔好用嚟群發俾客，
唔好用主要業務號碼，唔好喺同事唔知情下開——三樣都係自找麻煩。

## 封號風險（先讀呢段）

呢個橋接經**非官方閘道**（WAHA，自動化已連結裝置 session）同 WhatsApp
溝通，唔係官方 WhatsApp Business API 整合，可能違反 WhatsApp 服務條款。

後果可以係**限流、暫時限制、或者永久封號**——可以無預警，
亦可能無有效上訴。低頻、似真人節奏、專用號碼、群員真同意，
可以減低風險；**但無任何方法消除風險，本項目唔保證你帳號
唔會被限制或者封禁。** 個號碼唔見得就唔好連。要受支援嘅渠道，
請用官方 WhatsApp Business Platform。

部署前請讀 [docs/risk-and-consent.zh-HK.md](docs/risk-and-consent.zh-HK.md)：
專用號碼、低頻運作、群員同意、僱主政策、資料保留／刪除。

## Roadmap

- 同一套任務語義之下加其他閘道 adapter。
- 可選模組（唔入核心）：通告 OCR、本地 LLM 快速初步回覆（會清楚標示）。
- ~~有簽名發佈、備份同回滾嘅自我更新~~——**v0.2 已完成**
  （opt-in、預設關閉；GitHub／私人 Gitea／agent 推送三個來源，
  自動同人手回滾）。見 [docs/self-update.zh-HK.md](docs/self-update.zh-HK.md)。

Roadmap 係意向，唔係承諾或者日期。

## 支援

社群支援經 GitHub issues，盡力而為，無 SLA。
MLDS 付費部署／整合／支援同開源項目分開，唔改變授權。
邊界見 [docs/support.zh-HK.md](docs/support.zh-HK.md)。

## 授權

Apache License 2.0——見 [LICENSE](LICENSE) 同 [NOTICE](NOTICE)。
貢獻以同一授權接受，要 DCO sign-off；見 [CONTRIBUTING.zh-HK.md](CONTRIBUTING.zh-HK.md)。

## 商標

WhatsApp Muse Task Bridge 係 MLDS 維護嘅獨立開源項目，
非官方，同 WhatsApp、Meta 或 Muse 無隸屬或背書關係。
所有商標屬各自擁有人。見 [docs/trademark.zh-HK.md](docs/trademark.zh-HK.md)。
