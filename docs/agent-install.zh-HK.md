# Agent 安裝指南

[English](agent-install.md)

呢頁係寫俾**代主人安裝** WhatsApp Muse Task Bridge 嘅 AI agent
睇嘅。跟次序做，每步都有驗證方法同預期結果；結果唔啱就停低，
查[故障對照表](#故障對照表)，唔好估。俾人睇嘅背景：
[deployment.zh-HK.md](deployment.zh-HK.md)、
[risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)、
[security-and-privacy.zh-HK.md](security-and-privacy.zh-HK.md)。

## 硬規矩（唔准違反）

1. **Secret 永遠唔經 chat 傳。**唔好叫主人貼 token、密碼或者
   `.env` 檔案，亦唔好喺回覆、log、commit 入面印 secret 值。
   Secret 用 `scripts/setup.py` 喺主機生成；指令需要嗰陣先喺主機
   讀 `.env`（例如先 source 個檔，再用
   `Authorization: Bearer $ADMIN_TOKEN`）。
2. **唔准將橋接或者 WAHA 暴露去公網。**唔好 port-forward、唔好
   公開 reverse proxy、唔好喺 host 發佈 `0.0.0.0`。隨附 Compose
   只喺 host loopback `127.0.0.1:8787` 發佈橋接，WAHA 唔發佈任何
   port；保持咁樣。唯一例外係第 4 步配對用嘅臨時 loopback-only
   override，配對完即刻移除。
3. 每個 🛑 位**停低問主人**。呢啲係主人嘅決定，唔係你嘅：用邊個
   號碼專用、掃 QR code、群組同意、白名單加邊啲群、網絡暴露有
   任何改動。
4. **只用專用號碼。**唔好連結主人私人或者主要業務號碼。
   Linked-device 閘道係非官方，號碼可以俾人限制或者封。主人要
   先接受呢個風險。
5. **同意先好加白名單。**白名單群入面所有訊息都會儲存喺主機
   （agent 讀最近 20 條做上下文，預設，`CONTEXT_LIMIT` 1–200）。只加群員知有 agent、知訊息會
   儲存、而且同意嘅群。
6. 唔好將 `.env`、`compose.override.yaml`、session 資料、備份
   commit 入任何 repo。

## 第 0 步——確認決定 🛑

問主人，等佢答晒：

- 橋接用邊個**專用** WhatsApp 號碼？（唔係私人／主要業務號碼；
  佢接受封號風險。）
- 白名單加邊個（啲）群？群員係咪全部同意有 agent 加入、同意群
  入面所有訊息儲存？
- 裝喺邊度——Linux server、Synology NAS（Container Manager）、
  mini PC，定係佢控制嘅 VM？（見
  [deployment.zh-HK.md](deployment.zh-HK.md#行喺邊)。）用 NAS
  嘅話，確認型號／CPU 架構（x86 定 ARM 決定 WAHA image tag），
  同 volume 會放喺有備份嘅儲存上面。
- 你（agent）點連入橋接 API？參考形狀係私人網絡——主機同 agent
  部機之間行 Tailscale，只將橋接嘅 loopback port 暴露俾
  tailnet。確認主機已經（或者將會）喺主人個 tailnet／私人網絡
  上面，佢同意只行 loopback／私人網絡、永遠唔公開。唔准提議開
  公網 port 代替；無私人網絡路徑就停低問。

預期：以上全部有明確答案。任何一樣未定，停喺呢度。

## 第 1 步——檢查前置條件

```sh
docker --version
docker compose version
git --version
python3 --version   # scripts/setup.py 要 3.11+
```

預期：四樣都印到版本。Docker 或者 Compose plugin 未裝嘅話，叫
主人裝（或者主人已授權你改主機你先自己裝），跟住再檢查。

## 第 2 步——Clone 同生成設定

```sh
git clone <repository-url> whatsapp-muse-task-bridge
cd whatsapp-muse-task-bridge
python3 scripts/setup.py
```

`setup.py` 用 `secrets` 模組生成全部 secret（`READ_TOKEN`、
`WRITE_TOKEN`、`ADMIN_TOKEN`、`WEBHOOK_HMAC_SECRET`、
`WAHA_API_KEY`、dashboard 用戶名／密碼），以 mode 600 寫入
`.env`，預設 discovery-first（`ALLOWED_CHAT_IDS` 留空、
`DISCOVERY_ENABLED=true`），報告 Docker/Compose 喺唔喺度，印
下一步清單但唔印任何 secret。已有 `.env` 佢會拒絕覆寫，除非你
加 `--force`（會先備份舊檔）。主人一早知 ID 嘅話，可以傳
`--bot-identifiers` 同／或 `--allowed-chat-ids`（discovery 就
預設關）。

驗證：

```sh
ls -l .env            # 權限 -rw-------（600）
grep -c replace .env  # 預期：0（無 placeholder secret）
```

## 第 3 步——掃 QR 之前嘅安全檢查

逐項確認；任何一項唔合格，修好或者停低問主人：

- [ ] 已揀專用號碼；主人接受限制／封號風險。
- [ ] 群組同意已確認（有 agent、所有訊息儲存）。
- [ ] `.env` mode 600、無 commit 去任何地方、無 placeholder secret。
- [ ] 唔會發佈任何嘢出 host loopback 之外。
- [ ] `BOT_IDENTIFIERS` 仲係 placeholder `00000000000@c.us`——
      而家係預期之內；第 5 步橋接啟動之前先換。

## 第 4 步——啟動 WAHA 同配對（QR）🛑

隨附 Compose 入面 WAHA 唔發佈任何 port，所以配對要用臨時
loopback-only override。喺 `compose.yaml` 隔籬建
`compose.override.yaml`（唔好 commit）：

```yaml
# TEMPORARY, pairing only: publish WAHA on host loopback only.
services:
  waha:
    ports:
      - "127.0.0.1:3000:3000"
```

```sh
docker compose config      # 驗證；預期：無錯誤 render 到
docker compose up -d waha  # WAHA 先；橋接要 BOT_IDENTIFIERS
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000
```

預期：Compose render 到、`waha` container 起咗
（`docker compose ps`）、dashboard 喺 loopback 有回應。ARM64
主機要先將 `compose.yaml` 入面 WAHA image 改做
`devlikeapro/waha:gows-arm-2026.11.1`。

跟住建立同 `WAHA_SESSION` 同名嘅 session（預設 `default`）——
喺 `http://127.0.0.1:3000` dashboard 入面做（用 `.env` 入面
`WAHA_DASHBOARD_USERNAME` / `WAHA_DASHBOARD_PASSWORD` 登入；
主機係遠端嘅話，經 SSH local port forwarding 入 loopback），
或者 override 未拆之前用 API：

```sh
set -a; . ./.env; set +a
curl -s -X POST http://127.0.0.1:3000/api/sessions \
  -H "X-Api-Key: $WAHA_API_KEY" -H "Content-Type: application/json" \
  -d '{"name": "default", "start": true}'
```

🛑 **停低：主人掃 QR code**——用專用號碼部電話 WhatsApp
「設定 → 已連結裝置 → 連結裝置」掃。呢步你做唔到。等到
dashboard 顯示 session 運作中／已連接先繼續。

## 第 5 步——記錄 bot ID、拆 override、全部啟動

喺 dashboard `default` session 資訊入面，讀 session 自己嘅帳號
ID（「me」ID，`@c.us` 結尾；可能同時顯示 LID）。寫入 `.env` 嘅
`BOT_IDENTIFIERS`（兩個都列就用逗號分隔）——喺主機改個檔；除非
主人要求，唔好經 chat 傳個值。跟住：

```sh
rm compose.override.yaml
docker compose up -d
docker compose ps
curl -s http://127.0.0.1:8787/healthz
curl -s -o /dev/null -w '%{http_code}\n' --max-time 3 http://127.0.0.1:3000 || echo "WAHA not reachable (expected)"
```

預期：兩個 container 都起咗、`/healthz` 回健康、WAHA **唔再**
可以喺 host `127.0.0.1:3000` 入到。`/healthz` 失敗就睇
`docker compose logs bridge` 對照故障表。

## 第 6 步——Discovery：攞群組 ID 🛑

`DISCOVERY_ENABLED=true`、`ALLOWED_CHAT_IDS` 留空嘅狀態下
（白名單空又唔開 discovery，橋接會拒絕啟動）：

1. 🛑 主人將橋接號碼加入已同意嘅群，喺群入面再確認同意。
2. 任何人喺群入面發任何訊息。Discovery 只記錄 chat ID 同到期
   時間，永遠唔記錄訊息內容。
3. 讀攞到嘅 ID：

   ```sh
   set -a; . ./.env; set +a
   curl -s -H "Authorization: Bearer $ADMIN_TOKEN" \
     http://127.0.0.1:8787/api/admin/discovered
   ```

4. 🛑 同主人確認攞到嘅群組 ID（`...@g.us`）正係已同意嗰個群。
   跟住填入 `.env` 嘅 `ALLOWED_CHAT_IDS`、
   `DISCOVERY_ENABLED=false`、重啟：

   ```sh
   docker compose up -d
   curl -s http://127.0.0.1:8787/healthz
   ```

預期：重啟後健康、discovery 已關。由而家起**群入面所有訊息都
會儲存**。唔好將 discovery 當運行模式長開。

（主人一早俾咗群組 ID、你傳咗 `--allowed-chat-ids` 俾
`setup.py` 嘅話，跳過 discovery；但仍然要確認同意，同 ID 真係
對應想加嗰個群。）

## 第 7 步——Smoke test 🛑

1. 🛑 主人（或者已同意嘅群員）喺群入面 @ 橋接帳號，俾個簡單
   要求。回覆橋接訊息都會觸發，呢個係長開。
2. 確認任務出現：

   ```sh
   set -a; . ./.env; set +a
   curl -s -H "Authorization: Bearer $READ_TOKEN" \
     http://127.0.0.1:8787/api/pending
   ```

3. 經 API 認領、喺群入面回覆、完成任務（[api.zh-HK.md](api.zh-HK.md)）；
   確認回覆真係入到群。
4. 試一次失敗路徑：認領一個任務等佢逾時；確認佢返去 pending
   （接手），唔係消失。

預期：任務建立 → 認領 → 回覆 → 完成，逾時路徑將任務交返
pending。

## 第 8 步——驗證私人網絡連通 🛑

橋接必須俾 agent 經私人網絡連到——而且其他任何人都連唔到。喺
agent 嗰邊嘅私人網絡上面試（唔係主機 loopback，更加唔准經公網
地址）：

```sh
curl -s http://<私人網絡地址>:8787/healthz
curl -s -H "Authorization: Bearer $READ_TOKEN" \
  http://<私人網絡地址>:8787/api/pending
```

（用 Tailscale Serve 嘅話，地址係主機嘅 tailnet 名／HTTPS
endpoint；用主人喺第 0 步定好嗰種形式。Token 喺主機 `.env`
或者你自己嘅 secret store 讀——唔准叫主人喺 chat 貼出嚟。）

預期：`/healthz` 回 OK，`/api/pending` 用 read token 回到隊列
（可以係空），無 token 回 `401`。同時確認反面：WAHA 喺 Docker
網絡以外任何地址都無回應，橋接喺任何公網地址都無回應。Agent
連唔到橋接嘅話，同主人一齊修私人網絡（Tailscale ACL、Serve
設定、`IP_ALLOWLIST`）——🛑 永遠唔准用發佈公網 port、
port-forward、或者熄 token 嚟「修好」佢。

## 第 9 步——交收

- 安排 retention 清理：`RETENTION_DAYS` 本身唔會刪任何嘢。跟
  [deployment.zh-HK.md](deployment.zh-HK.md#運作) 設定每日
  `POST /api/admin/cleanup` cron（admin token 放 600 mode 檔案，
  唔好寫入 crontab），同一排程清理 WAHA media volume。
- 你係 Muse adapter 嘅話，設定 30/0/300 時間（Check interval
  30 秒、Queue up time 0、平台 Cron Job interval 300 秒）——見
  [deployment.zh-HK.md](deployment.zh-HK.md#muse-adapter-時間30--0--300)
  同 `adapters/muse/`。
- 自我更新保持**關閉**，除非主人睇完
  [self-update.zh-HK.md](self-update.zh-HK.md) 明確 opt-in。唔好
  將開自我更新當安裝一部分。
- 向主人報告（格式如下）。永遠唔好包 secret 值。

## 故障對照表

| 症狀 | 可能原因 | 修法 |
|---|---|---|
| `setup.py` 拒絕覆寫 `.env` | `.env` 已存在 | 先檢查；主人同意先加 `--force` 重行（舊檔會備份） |
| `docker: command not found` / 無 compose | 未裝 Docker | 主人裝 Docker + Compose plugin；再檢查第 1 步 |
| Compose 報 `set READ_TOKEN in .env`（之類） | `.env` 缺失／唔完整 | 重行 `python3 scripts/setup.py`（或者補返點名嗰個變數） |
| 橋接 container 退出／`/healthz` 失敗 | Placeholder secret、白名單空又唔開 discovery、或者 `BOT_IDENTIFIERS` 仲係 placeholder／缺失 | `docker compose logs bridge`；喺 `.env` 修點名嗰項；`docker compose up -d` |
| Dashboard 喺 `127.0.0.1:3000` 入唔到 | 無 override，或者 WAHA 未啟動 | 重建臨時 override（第 4 步）、`docker compose up -d waha`；配對完拆 override |
| QR 連唔上／session 跌線 | 電話離線、用錯號碼、session 過期 | 主人重新掃（第 4 步）；電話保持在線同有電 |
| `/api/admin/discovered` 空 | 未發訊息、discovery 未開、或者橋接收唔到 webhook | 喺群發訊息；確認 `DISCOVERY_ENABLED=true`；睇 `docker compose logs` |
| @ 咗無任務 | 群未加白名單、discovery 仲開住、`BOT_IDENTIFIERS` 錯、或者 @ 錯帳號 | 核實 `ALLOWED_CHAT_IDS`／`DISCOVERY_ENABLED=false`、bot ID 同 session「me」ID 一致、重啟 |
| API 回 `401` | Token scope 用錯（read vs admin）或者輪換後用舊 token | 讀取用 `READ_TOKEN`、admin endpoint 用 `ADMIN_TOKEN`；重新 source `.env` |
| WAHA 俾 LAN／公網入到 | Override 未拆或者改咗 ports | 刪 `compose.override.yaml`、`docker compose up -d`、再驗證第 5 步 |

症狀唔喺表入面就停低，收集 `docker compose ps` 同相關 log
（遮走任何 secret），問主人——唔好即興暴露網絡或者熄認證嚟
「整到佢行」。

## 報告格式（俾主人）

```text
WhatsApp Muse Task Bridge 已安裝。
- 主機：<裝喺邊>；橋接只喺 127.0.0.1:8787，WAHA 無發佈 port。
- 已連結號碼：專用號碼，session「default」已連接。
- 白名單群組：<群名>；discovery 已關。
- Smoke test：@ 任務已認領、群內回覆、完成；逾時接手已驗證。
- Retention 清理 cron：<已排程／未排——等主人決定>。
- 自我更新：關閉（只限 opt-in）。
- Secret：喺主機 .env 生成（mode 600），無經 chat 傳。
- 需要主人處理：<清單，或者「無」>。
```
