# 部署

[English](deployment.md)

用 Docker Compose 自架、單一營運者部署。橋接同閘道喺你控制嘅
基礎設施上面行；唔會偷偷連返嚟。唯一例外係 opt-in 自我更新
（v0.2，預設關閉）：如果你開啟佢，橋接會由你喺 `.env` 寫死嘅
來源攞有簽名更新包——見 [self-update.zh-HK.md](self-update.zh-HK.md)。

> 連結號碼之前先讀 [risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)，
> 暴露任何嘢出 loopback 之外之前先讀
> [security-and-privacy.zh-HK.md](security-and-privacy.zh-HK.md)。

## 先決條件

- Docker 連 Compose plugin。
- 一個專用 WhatsApp 號碼俾橋接（唔好用你私人或者主要業務號碼）。
- 每個你將會加入白名單嘅群組，全部成員嘅同意。
- Muse，或者你自己識講[呢個 API](api.zh-HK.md)嘅 agent。

## 行喺邊

橋接同 WAHA 喺**你自己控制**嘅機上面用 Docker 行；agent（Muse
或者你自己嗰個）喺另一邊，經私人網絡連入嚟。呢個分工就係參考
部署：維護者自己將橋接放喺自己部 Linux server 嘅 Docker 入面，
Muse 經 [Tailscale](https://tailscale.com/)——一個只連自己裝置嘅
加密私人網絡——連入橋接 API。任何嘢都唔暴露去公網，唔需要公網
IP，唔使 port-forward。

```text
 WhatsApp 群組
      │  （WhatsApp 網絡；linked-device session）
      ▼
 ┌─────────────────────────────────────────────┐
 │ 你部機（Linux server / NAS / mini PC）      │
 │   Docker： WAHA ──► 橋接                    │
 │   WAHA：永遠唔發佈任何 port                 │
 │   橋接：127.0.0.1:8787（只限 loopback）     │
 └──────────────────┬──────────────────────────┘
                    │  Tailscale 私人網絡
                    │  （加密、只限你自己裝置；
                    │    唔經公網）
                    ▼
              Muse / 你個 agent
              （poll /api/pending、認領、回覆）
```

### 主機：你部 server、NAS，或者舊機

任何你控制、長開、行到 Docker 嘅機都得：

- 屋企或者辦公室一部 **Linux server**；
- **Synology NAS**（Container Manager，見下文），或者其他行到
  Docker Compose 嘅 NAS；
- **Mini PC 或者舊電腦**改做 home server；
- **你自己控制嘅 cloud VM**——一樣保持只行私人網絡；部 VM 有公網
  IP 唔係發佈橋接嘅理由。

部機需要出到公網（連 WhatsApp、pull image），但**唔需要任何
入站 port**：唔好喺 router 做 port-forward，唔好將橋接或者
WAHA 發佈喺公網介面。

### Agent 嗰邊：Tailscale 連入，token 照舊要

隨附 Compose 只喺 host loopback `127.0.0.1:8787` 發佈橋接。要俾
另一部機上面嘅 agent 連到，就喺前面加私人網絡——參考選擇係
Tailscale；其他同等私人網絡（WireGuard、site-to-site VPN）做法
一樣。兩種形狀：

1. **Tailscale Serve（建議）。**喺主機行 Tailscale，將 loopback
   port 只暴露俾你個 tailnet，例如
   `tailscale serve --bg http://127.0.0.1:8787`（準確語法睇返
   Tailscale 最新文件）。再用 Tailscale ACL 收窄到只准 agent
   嗰部裝置連入。橋接本身保持只行 loopback，Compose 唔使改。
2. **Bind 私人網絡介面。**將橋接 port 發佈喺主機嘅 Tailscale／
   私人網絡地址，唔用 loopback（改你嗰份 `compose.yaml` 嘅
   `ports:` 做 `"<私人網絡地址>:8787:8787"`），再喺 `.env` 設定
   `IP_ALLOWLIST` 只准 agent 嘅來源地址（例如佢個 Tailscale 地址
   加 `/32`）。直接行、唔經 Compose 嘅話，bind 非 loopback 地址
   另外需要 `ALLOW_PUBLIC_BIND=true`——呢個旗嘅意思係「我知呢個
   唔係 loopback」，唔係「公開佢」；用呢個方法只准 bind 私人網絡
   地址。

無論邊種：

- **Bearer token 照舊要。**`READ_TOKEN`／`WRITE_TOKEN`／
  `ADMIN_TOKEN` 同之前一樣運作；私人網絡同 `IP_ALLOWLIST` 係第二
  層，永遠唔代替 token。留意：喺 Tailscale Serve 呢類 proxy
  後面，橋接可能只見到 loopback 來源地址，`IP_ALLOWLIST` 分唔到
  邊部裝置——嗰種形狀靠 tailnet ACL + token；`IP_ALLOWLIST`
  用喺見到真來源地址嘅形狀。
- **WAHA 永遠唔暴露**——唔去公網、唔去 LAN、連 tailnet 都唔使。
  只有橋接經內部 Docker 網絡同佢講嘢。唯一例外係下面配對用嘅
  臨時 loopback-only override，配對完即拆。
- Agent 永遠只需要橋接 API。如果有人叫你開公網 port「俾 agent
  連到」，答案係唔好——去修私人網絡。

### Synology NAS 注意事項

Synology NAS 完全做得主機——橋接只係兩個 container：

- 用 **Container Manager**：用呢個 repo 嘅 `compose.yaml` 建
  project（上載／貼上，`.env` 放埋一齊）；鍾意嘅話經 SSH 管理
  同一份 Compose 檔都得。
- **Volume 要持久化**：`bridge-data`、`waha-sessions`、
  `waha-media` 三個 volume 放喺你有備份嘅儲存上面。刪 project
  唔可以靜靜雞刪埋 WhatsApp session 或者資料庫——確認任何移除
  之前，睇清楚 Container Manager 問緊乜。
- **架構**：x86 型號用隨附 amd64 WAHA tag
  （`devlikeapro/waha:gows-2026.11.1`）；ARM 型號必須喺
  `compose.yaml` 換 ARM tag（`devlikeapro/waha:gows-arm-2026.11.1`）。
  Pull 之前先 check 你部機嘅 CPU。
- **資源**：橋接本身好細；會大嘅係 WAHA 同儲存嘅 media。RAM
  留舒服嘅餘量（避免最細 RAM 嘅型號，或者已經俾其他 container
  塞滿嘅 NAS），media volume 增長要對住你嘅 retention 排程睇。
  呢啲係保守指引，唔係實測數字。
- **NAS 上嘅 Tailscale**：喺 Package Center 裝 Tailscale 套件，
  將 NAS 加入你個 tailnet，再跟上面方法將橋接暴露俾 tailnet。
  **唔好**喺 router 開 port，亦唔好用 DSM 嘅外部存取／
  port-forward 輔助功能俾橋接或者 WAHA。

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
- `CONTEXT_LIMIT`（預設 `20`，範圍 1–200）——agent 可以讀幾多條
  最近訊息做任務上下文。超出範圍或非整數會拒絕啟動。改大即係
  群員同意範圍要跟住擴大。
- `RETENTION_DAYS`——按 ingest 時間計嘅保留窗口。清理唔係自動嘅；
  你必須排程做佢（見「運作」）。
- 只限第一次運行：`ALLOWED_CHAT_IDS` 留空 +
  `DISCOVERY_ENABLED=true`（discovery-first，見下文）。正常運作時
  `ALLOWED_CHAT_IDS` 必須列出已同意嘅群組 ID，同埋 discovery
  必須關閉。
- `IP_ALLOWLIST` 留空即係停用。Bind 任何非 loopback 地址
  （直接運行）需要 `ALLOW_PUBLIC_BIND=true`。
- 自我更新變數（`SELF_UPDATE_*`）係可選、預設關閉；設定任何
  一個之前，先睇[升級](#升級)同
  [self-update.zh-HK.md](self-update.zh-HK.md)。

`.env` 含有 secret：唔好將佢放入版本控制，限制檔案權限
（`chmod 600 .env`），永遠唔好將佢貼入 issue 或者聊天入面。

## 飛行前安全檢查（掃任何 QR code 之前）

- [ ] 專用號碼；你接受佢可能被限制或者封號。
- [ ] 群員知道有 agent 加入、**群入面所有訊息都會儲存**喺你部
      server（agent 讀最近 20 條做上下文，預設，`CONTEXT_LIMIT` 1–200），同埋同意。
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
由而家開始**嗰個群入面所有訊息都會儲存**；agent 讀最近 20 條（預設，`CONTEXT_LIMIT` 1–200）做
任務上下文。正常運作時白名單必須填好、discovery 關閉——discovery
係設定工具，唔係一個可以長期運行嘅模式。

> WAHA 版本備註：隨附 Compose 檔 pin 咗
> `devlikeapro/waha:gows-2026.11.1`（amd64）。喺 ARM64 host 上面
> 改用 ARM tag：將 image 改做
> `devlikeapro/waha:gows-arm-2026.11.1`。保留個 pin，改佢之前
> 睇 WAHA release notes，同埋先喺一個即棄群組驗證任何新組合。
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
  使用者。如果 token 可能外洩，即刻輪替。自我更新來源 token
  （`SELF_UPDATE_GITHUB_TOKEN`、`SELF_UPDATE_GITEA_TOKEN`——保持
  唯讀）都一樣；簽名**私鑰**永遠唔放喺呢部 server，只有公鑰
  放喺度。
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

兩種方法，你揀。**人手**（永遠得，自我更新關閉嗰陣係唯一方法）：
自己可審視咁升級。**自我更新**（v0.2，opt-in，預設關閉）：
bootstrap 一次，之後原地安裝有簽名更新包，唔使重新部署。

### 人手升級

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
部署新 image 亦會喺 `SELF_UPDATE_DIR/current` 唔存在嗰陣（例如
清走 data volume 之後）將橋接重設去 image 內置 code；`current`
存在嗰陣 wrapper 優先行佢。

### Opt-in 有簽名自我更新（v0.2）

開啟自我更新之後，image wrapper 喺 `SELF_UPDATE_DIR/current`
（預設 `/data/app/current`）存在嗰陣行佢，唔存在就行 image
code。更新會驗證更新包簽名同 checksum、暫存同基本檢查新 code、
備份舊 code 同資料庫、原子切換 `current` symlink，然後以 exit
code 75 退出，俾 Docker 用新 code 重啟——唔用 `docker.sock`、
唔使重新部署。新版本健康檢查唔過或者 crash-loop 就自動回滾；
上一版會保留，俾人手回滾。

喺 `.env` 啟用（完整指南、簽名步驟同故障排查見
[self-update.zh-HK.md](self-update.zh-HK.md)）：

| 變數 | 預設 | 用途 |
|---|---|---|
| `SELF_UPDATE_ENABLED` | `false` | 總開關；關閉 = 永遠唔下載、唔安裝。 |
| `SELF_UPDATE_MODE` | `agent` | `manual` 只查唔裝／`agent` API 觸發／`auto` 定時自動裝。 |
| `SELF_UPDATE_PUBLIC_KEY` / `SELF_UPDATE_PUBLIC_KEY_FILE` | — | 更新包必須用嚟簽名嘅 RSA 公鑰。 |
| `SELF_UPDATE_GITHUB_REPO`（加可選 `SELF_UPDATE_GITHUB_TOKEN`） | — | 寫死嘅 GitHub 來源（`owner/name`）。 |
| `SELF_UPDATE_GITEA_BASE_URL` / `SELF_UPDATE_GITEA_REPO` / `SELF_UPDATE_GITEA_TOKEN` | — | 寫死嘅私人 Gitea 來源；唯讀 token。 |
| `SELF_UPDATE_AGENT_PUSH_ENABLED` | `false` | 容許經 admin API 推送有簽名更新包。 |
| `SELF_UPDATE_DIR` | `/data/app` | 版本、`current` symlink、暫存、備份（持久 volume）。 |
| `SELF_UPDATE_AUTO_INTERVAL_SECONDS` / `SELF_UPDATE_MAX_PACKAGE_BYTES` / `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` | 見 `.env.example` | Auto 檢查間隔、更新包大小上限、回滾前健康檢查逾時。 |

啟用步驟，按次序：

1. 喺呢部 server **以外**產生專用 RSA 3072+ 簽名金鑰對
   （`openssl genpkey` 範例見
   [self-update.zh-HK.md](self-update.zh-HK.md)）；私鑰留喺
   server 以外，公鑰放上 server。
2. 喺 `.env` 設定公鑰同你想要嘅來源（只設定嗰啲）。來源只可
   env 寫死——無 API 呼叫可以改指向。
3. 設定 `SELF_UPDATE_ENABLED=true`，先用
   `SELF_UPDATE_MODE=manual` 或者 `agent`，重啟一次
   （bootstrap）。
4. 第一次 apply 之前，先驗證 `GET /api/admin/update/status`
   同 `POST /api/admin/update/check`；admin token 同日常 agent
   token 分開保管。

自我更新本質上係遠端執行 code：啟用之前讀
[self-update.zh-HK.md](self-update.zh-HK.md) 嘅風險段，用
`auto` 模式之前諗清楚。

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
