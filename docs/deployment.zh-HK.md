# 部署

[English](deployment.md)

用 Docker Compose 自架、單一營運者部署。橋接同閘道喺你控制嘅
基礎設施上面行；唔會偷偷連返嚟。

> 連結號碼之前先讀 [risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)，
> 暴露任何嘢出 loopback 之外之前先讀
> [security-and-privacy.zh-HK.md](security-and-privacy.zh-HK.md)。

## 先決條件

- Docker 連 Compose plugin。
- 一個專用 WhatsApp 號碼俾橋接（唔好用你私人或者主要業務號碼）。
- 每個你將會加入白名單嘅群組，全部成員嘅同意。
- Muse，或者你自己識講[呢個 API](api.zh-HK.md)嘅 agent。

## 設定

```sh
git clone <repository-url> whatsapp-muse-task-bridge
cd whatsapp-muse-task-bridge
cp .env.example .env
```

編輯 `.env`。每個 secret 分開產生（`openssl rand -hex 32`），
永遠唔好重用另一個系統嘅密碼或者 token。完整變數表喺 README；
同安全最有關嗰啲：

- 隨附嘅 Compose 檔只會喺 host loopback `127.0.0.1:8787` 發布橋接，
  WAHA 唔發布任何 port。保持咁樣；如果 agent 經私人網絡連接，
  喺前面放你自己嘅私人 reverse proxy，同埋將 `IP_ALLOWLIST` 設到
  只容許 agent 嘅來源 CIDR。（`BRIDGE_BIND_HOST`/`BRIDGE_BIND_PORT`
  管直接、非 Compose 嘅運行；預設 `127.0.0.1:8787`。）
- `READ_TOKEN`、`WRITE_TOKEN`、`ADMIN_TOKEN`——三個唔同嘅長隨機
  secret。
- `WAHA_API_KEY`、`WEBHOOK_HMAC_SECRET`——長隨機 secret；webhook
  HMAC 係必須嘅，無簽名嘅事件會被拒絕。WAHA 嗰邊亦接受 hashed
  API key（`sha512:<hex digest of the key>`）；橋接永遠需要
  `WAHA_API_KEY` 入面嘅**明文** key。如果你用 hashed 形式，只喺
  WAHA service 上面設定佢（將佢嘅 `WAHA_API_KEY` 環境值覆寫做
  `sha512:...`），橋接環境入面就保留明文值——兩者必須對應，即係
  個 hash 必須係橋接送出嗰條明文 key 嘅 SHA-512。隨附嘅 Compose
  檔將同一條明文值傳俾兩邊，喺內部網絡入面咁做無問題。
- `RETENTION_DAYS`——按 ingest 時間計嘅保留窗口。清理唔係自動嘅；
  你必須排程做佢（見「運作」）。
- 只限第一次運行：`ALLOWED_CHAT_IDS` 留空 +
  `DISCOVERY_ENABLED=true`（discovery-first，見下文）。正常運作時
  `ALLOWED_CHAT_IDS` 必須列出已同意嘅群組 ID，同埋 discovery
  必須關閉。
- `IP_ALLOWLIST` 留空即係停用。Bind 任何非 loopback 地址
  （直接運行）需要 `ALLOW_PUBLIC_BIND=true`。

`.env` 含有 secret：唔好將佢放入版本控制，限制檔案權限
（`chmod 600 .env`），永遠唔好將佢貼入 issue 或者聊天入面。

## 飛行前安全檢查（掃任何 QR code 之前）

- [ ] 專用號碼；你接受佢可能被限制或者封號。
- [ ] 群員知道有 agent 加入、**群入面所有訊息都會儲存**喺你部
      server（agent 讀最近 20 條做上下文），同埋同意。
- [ ] `ALLOWED_CHAT_IDS` 只列出已同意嘅群組（只喺 discovery-first
      設定期間先可以留空）；`BOT_IDENTIFIERS` 係橋接帳號本身，
      由 WAHA dashboard/session 資訊讀取。
- [ ] 所有 secret 又長、隨機、獨一無二；`.env` 無 commit 去任何地方。
- [ ] 橋接同閘道**唔會**俾公開互聯網接觸到（無 port-forwarding、
      無無強認證嘅公開 reverse proxy——最好根本無公開 proxy）。
- [ ] 資料目錄喺你會備份嘅儲存上面，權限合理。

## 啟動、配對（QR）、攞 ID——discovery-first

隨附 Compose 檔入面 WAHA 唔發布任何 port，而橋接需要兩個你仲未有
嘅 ID：橋接帳號自己嘅 ID（`BOT_IDENTIFIERS`）同群組 ID
（`ALLOWED_CHAT_IDS`）。下面嘅次序唔使估就攞到兩個。（SSH tunnel
去唔到一個 Compose 從來無發布過嘅 port，所以配對改用一個臨時、
只限 loopback 嘅 override。）

### 1. 配對用嘅臨時 loopback-only override

喺 `compose.yaml` 旁邊建立 `compose.override.yaml`（唔好 commit
佢；佢只係配對用）：

```yaml
# TEMPORARY, pairing only: publish WAHA on host loopback only.
services:
  waha:
    ports:
      - "127.0.0.1:3000:3000"
```

```sh
docker compose config      # validate the Compose file renders
docker compose up -d waha  # WAHA first; the bridge needs BOT_IDENTIFIERS
```

開啟 `http://127.0.0.1:3000`，用 `WAHA_DASHBOARD_USERNAME` /
`WAHA_DASHBOARD_PASSWORD` 登入 WAHA dashboard。如果你管理緊一部
遠端 server，經你平時嘅私人存取去到嗰個 loopback port（例如 SSH
local port forwarding 去 server 嘅 `127.0.0.1:3000`，正因為
override 喺 loopback 發布佢，先至行得通）。

### 2. 建立 session 同掃 QR code

WAHA 唔會由環境變數自動建立 session；要明確建立佢，個名要同
`WAHA_SESSION` 吻合（預設 `default`）：

- Dashboard：建立/啟動一個名叫 `default` 嘅 session，然後喺專用
  號碼部手機嘅 WhatsApp 掃佢顯示嘅 QR code
  （*Settings → Linked devices → Link a device*）；或者
- API，喺 override 開住嗰陣：

  ```sh
  curl -s -X POST http://127.0.0.1:3000/api/sessions \
    -H "X-Api-Key: $WAHA_API_KEY" -H "Content-Type: application/json" \
    -d '{"name": "default", "start": true}'
  ```

  然後跟上面咁經 dashboard 攞/掃 QR。

隨附 Compose 設定咗 `WHATSAPP_RESTART_ALL_SESSIONS=True`，所以
之後 session 會跟 container 一齊重啟；session 資料存喺
`waha-sessions` volume（`/app/.sessions`），媒體存喺
`waha-media`（`/app/.media`）。保持部手機上線同有電；
linked-device session 可能到期，需要重新連結（重複呢一節）。

### 3. 讀 bot ID、移除 override、重啟

喺 dashboard 入面 `default` 嘅 session 資訊，讀 session 自己嘅
帳號 ID（「me」ID，以 `@c.us` 結尾；亦可能顯示一個 LID）。將佢
放入 `.env` 做 `BOT_IDENTIFIERS`（如果兩個都列，用逗號分隔）。
然後移除配對存取，重啟全部嘢：

```sh
rm compose.override.yaml
docker compose up -d       # recreates WAHA with no published ports
docker compose ps
curl -s http://127.0.0.1:8787/healthz
```

驗證 WAHA 喺 host 上面已經唔可以經 `127.0.0.1:3000` 接觸到。

### 4. Discovery：學識群組 ID

喺 `.env` 入面 `DISCOVERY_ENABLED=true` 同 `ALLOWED_CHAT_IDS`
留空嗰陣（除非 discovery 開住，否則橋接拒絕喺白名單留空時啟動），
將橋接號碼加入已同意嘅群組，喺入面 send 任何訊息。Discovery 只
記錄 chat ID 同一個到期時間——永遠唔記錄訊息內容。然後：

```sh
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/discovered
```

將群組 ID（`...@g.us`）放入 `ALLOWED_CHAT_IDS`，將
`DISCOVERY_ENABLED=false`，然後重啟（`docker compose up -d`）。
由而家開始**嗰個群入面所有訊息都會儲存**；agent 讀最近 20 條做
任務上下文。正常運作時白名單必須填好、discovery 關閉——discovery
係設定工具，唔係一個可以長期運行嘅模式。

> WAHA 版本備註：隨附 Compose 檔 pin 咗
> `devlikeapro/waha:gows-2026.11.1`（amd64）。喺 ARM64 host 上面
> 改用 ARM tag：將 image 改做
> `devlikeapro/waha:gows-arm-2026.11.1`。保留個 pin，改佢之前
> 睇 WAHA release notes，同埋先喺一個即棄群組驗證任何新組合。
> 發布嗰陣確認呢個 pinned 版本真係發布時實際測試過嘅版本，
> 並記錄喺 `CHANGELOG.md`。
>
> Compose 檔將 WAHA 訂閱咗 `message`、`message.any` 同
> `session.status` 事件。`message.any` 包括橋接帳號由手機手動
> send 嘅訊息；嗰啲喺白名單群組入面會儲存做上下文（俾 agent
> 睇到真人已經講咗咩），但永遠唔會觸發任務。

## 將群組加入白名單同 smoke-test

1. 將橋接號碼加入群組；話俾成員知佢係一個由你營運嘅 agent、
   所有群組訊息都會儲存，同埋喺群組本身再次確認同意。
2. 確認群組 ID 喺 `.env` 嘅 `ALLOWED_CHAT_IDS` 入面同埋
   `DISCOVERY_ENABLED=false`（重啟去套用），或者經
   `POST /api/admin/allowlist`（admin token）加入——見
   [api.zh-HK.md](api.zh-HK.md)。
3. @ 橋接帳號，問一個簡單請求（回覆橋接訊息亦會觸發；嗰個永遠
   開住）。
4. 確認任務出現喺 `GET /api/pending`，你個 agent 認領佢、喺群
   入面回覆，同埋任務完成。儲存咗嘅上下文可以經
   `GET /api/messages` 睇到；審計記錄無 API endpoint——喺 host
   上面本地檢查橋接資料庫入面嗰份。
5. 試一次失敗路徑：認領一個任務，等佢逾時；確認佢返去 pending
   （接手），而唔係消失。

## Muse adapter 時間（30 / 0 / 300）

- **檢查間隔：30s**——checker 輪詢 `GET /api/pending`。
- **Queue up time：0s**——排咗隊嘅工作即刻喚醒 agent。
- **Platform Cron Job 間隔：300s**——獨立後備檢查，令卡住嘅
  checker 唔可以靜靜雞吞咗啲任務。

如果你運行另一個 agent，保持同一個形狀：快速檢查、無人為隊列
延遲、同埋一個獨立嘅較慢後備。單一個無後備嘅 poller 會靜靜雞
失敗，對於等緊回覆嘅群組嚟講，嗰個係最差結果。

## 運作

- **日誌：** `docker compose logs -f` 睇橋接同閘道。日誌可能
  含有訊息 metadata；當佢敏感咁處理，同埋輪替佢哋。
- **清理 / 保留：** 單靠 `RETENTION_DAYS` 唔會刪除任何嘢。
  清理係一個**你必須排程**嘅 admin endpoint；如果你永遠唔叫佢，
  記錄會永遠保留。佢按 ingest 時間（記錄儲存嗰陣）刪除，唔係
  按傳送者時間戳。Host 上面每日 cron 例子（將 admin token 放喺
  一個 `600` 模式檔案入面，唔好放喺 crontab）：

  ```cron
  17 3 * * *  curl -fsS -X POST -H "Authorization: Bearer $(cat ~/.config/bridge-admin-token)" http://127.0.0.1:8787/api/admin/cleanup
  ```

  附件檔案存喺 WAHA 嘅 `/app/.media` volume，**唔會**俾橋接
  清理刪除；按同一個排程修剪嗰個 volume（例如刪除舊過你保留
  窗口嘅檔案），同埋驗證舊附件真係刪除到。
- **Token 輪替：** 更改 `.env` 入面嘅 token，重啟橋接，更新
  使用者。如果 token 可能外洩，即刻輪替。
- **白名單衛生：** 移除唔再同意或者唔再需要 agent 嘅群組。
  同意可以撤回；移除必須迅速。

## 備份

最少備份：

- 橋接資料 volume（`bridge-data`）：只有 SQLite 資料庫——佢
  **唔**含有附件檔案；
- WAHA 媒體 volume（`waha-media`，`/app/.media`），如果你需要
  附件檔案本身；同埋
- 閘道 session 儲存（`waha-sessions`，`/app/.sessions`；呢個係
  憑證材料——加密備份、限制存取、永遠唔好 commit 去 git）。

停止 container 或者用 SQLite 嘅 online backup 攞一致副本。
喺你需要佢之前試一次還原。閘道 session 嘅備份實際上就係
linked device 嘅副本；要相應保護佢。

## 升級

v0.1 **無自我更新**，永遠唔會 fetch 或者執行遠端 code。
手動、可審視咁升級：

```sh
git fetch && git log --oneline HEAD..origin/main   # read what changed
# back up first (above)
git pull
docker compose pull
docker compose up -d
curl -s http://127.0.0.1:8787/healthz
```

升級之前檢查 `CHANGELOG.md` 有無 breaking changes 同遷移備註，
如果閘道或者任務生命週期改咗，喺即棄群組重跑 smoke test。

## 移除 / 退役

1. 話俾群員知 agent 要離開；將號碼由群組移除。
2. 喺 WhatsApp 取消連結裝置（*Settings → Linked devices*），
   刪除閘道 session 儲存。
3. `docker compose down -v`（移除橋接資料庫、WAHA sessions 同
   WAHA media volumes），然後按你對群員嘅保留承諾，刪除任何
   剩餘資料同備份。
4. 撤銷/輪替任何曾經同其他系統分享過嘅 token。

刪除橋接唔會刪除已經 send 去群組嘅訊息；如果嗰度嘅內容都要
移除，同群員協調。
