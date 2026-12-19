# 安全與私隱

[English](security-and-privacy.md)

呢個橋接持有三種敏感材料：WhatsApp 已連結裝置 session（實際上
就係個號碼本身）、群組訊息內容同附件，同 API token。呢份文件
說明威脅模型、預設值，同有咩仍然係營運者嘅責任。

## 威脅模型

範圍之內——設計會防禦：

- **未經授權注入任務**：唔喺白名單群組嘅人，或者無觸發橋接嘅人，
  建立工作或者讀取上下文。防禦：白名單 + @／回覆觸發閘門
  （回覆觸發常開）、webhook HMAC，同忽略 session 同已設定 session
  唔吻合嘅 webhook。
- **未經授權存取 API**：無憑證就讀取待處理任務／上下文、以橋接
  身份回覆，或者管理白名單。防禦：分 scope 嘅 bearer token、
  IP 白名單、loopback bind。
- **消費者之間權限提升**：只讀 dashboard 喺群組回覆，或者 agent
  管理白名單。防禦：`read` / `write` / `admin` scope 分隔；
  媒體回覆要同時有 `approved=true` 同 admin scope。
- **任務靜靜雞唔見**：worker 或者檢查器死亡，吞咗群組請求。
  防禦：認領租約、心跳、逾時接手、30/0/300 adapter 時間設定
  加獨立後備檢查。
- **惡意或者被掉包嘅更新 code**（只喺你開啟 opt-in 自我更新
  v0.2 嗰陣有關）：有人令橋接安裝佢揀嘅 code。防禦：自我更新
  預設關閉；更新包必須有你設定公鑰嘅有效 RSA 簽名加逐檔
  SHA-256（未簽／簽錯拒絕，fail closed）；來源只可寫死喺環境
  變數，API 改唔到指向；更新 endpoint 需要 `admin` scope 並有
  審計記錄；暫存拒絕路徑穿越／symlink 逃逸；備份舊 code 同
  資料庫，健康檢查失敗或者 crash-loop 自動回滾，亦可人手回滾
  去保留嘅上一版。見 [self-update.zh-HK.md](self-update.zh-HK.md)。
- **資料過度保留**：群組內容「以防萬一」永遠保留。留意白名單群組
  入面所有訊息都會儲存；界限喺 agent 讀到幾多（最近 20 條，預設，`CONTEXT_LIMIT` 1–200），
  唔喺儲存幾多。防禦：保留期加一個**營運者必須排程**嘅清理
  endpoint——唔排程，就無嘢會被刪除。

範圍之外——設計防禦唔到：

- **簽名私鑰、admin token 或者 release 來源被攻陷**（如果自我
  更新已開啟）。自我更新本質上係遠端執行 code：邊個持有私鑰
  （或者可以將有效簽名嘅包發佈去你寫死嘅來源，或者喺
  `agent`／`auto` 運作下持有 admin token），邊個就可以喺橋接
  container 入面執行 code。私鑰唔好放橋接 server、admin token
  同日常 agent token 分開、來源 token 唯讀；用 `auto` 模式之前
  諗清楚，佢會攞走逐個版本決定呢一步。見
  [self-update.zh-HK.md](self-update.zh-HK.md#風險同加固)。
- **主機被攻陷。** 如果攻擊者擁有行橋接／閘道部機，佢就擁有
  session、資料庫同 token。加固主機；本項目唔係替代品。
- **惡意或者疏忽嘅營運者。** 營運者可以讀已儲存內容，亦可以以
  橋接號碼發送。同意、政策同審計係緩解措施，唔係預防。見
  [risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)。
- **WhatsApp／Meta 平台行動**，包括限制或者封禁號碼，同整壞
  非官方閘道嘅改動。
- **群員轉發 agent 產生嘅內容**，或者群組截圖。假設群入面任何嘢
  都可以離開個群。
- **Agent 本身嘅行為**（Muse 或者你嘅 agent 點用任務上下文，
  包括將佢傳送俾模型供應商）。呢啲由你揀嘅 agent／供應商規管——
  讀佢哋嘅資料條款，並話俾群員知任務上下文去咗邊。

## 安全預設值

| 控制 | 預設值 | 備註 |
|---|---|---|
| Bind 地址 | `127.0.0.1:8787` | Compose 只發佈主機 loopback；WAHA 唔發佈任何 port。永遠唔公開。 |
| API 認證 | 分 scope 嘅 bearer token | `read`/`write`/`admin`，各自獨立密鑰。 |
| IP 白名單 | 留空 = 停用 | 設定 `IP_ALLOWLIST` 先啟用；token 之上嘅第二層。 |
| 非 loopback bind | 拒絕 | 任何非 loopback bind 都要明確 `ALLOW_PUBLIC_BIND=true`。 |
| Webhook 認證 | HMAC，強制 | 無未簽名模式，無「信任 LAN」。 |
| 群組存取 | 白名單，由空開始 | 無乜都聽嘅模式。 |
| 觸發 | @ 或者回覆（常開，無開關） | 普通閒聊唔建立任務，但喺白名單群組入面會儲存做上下文。 |
| 媒體回覆 | `approved=true` **同** admin scope | 檔案發出要營運者明確決定。 |
| 保留期 | 有時間界限，營運者排程 | 清理按攝入時間刪除超出保留期嘅記錄；你要自己排程。WAHA 入面嘅附件檔案（`/app/.media`）要另外清理。 |
| Telemetry | 無 | 唔會偷偷連返嚟，無分析。 |
| 自我更新 | 預設關閉（v0.2，opt-in） | `SELF_UPDATE_ENABLED=false`：唔下載／執行遠端程式碼。開啟嗰陣：只裝有簽名更新包（RSA 簽名 + 逐檔 SHA-256，fail closed）、來源只可 env 寫死、admin scope endpoint、備份 + 自動／人手回滾、唔用 `docker.sock`。見 [self-update.zh-HK.md](self-update.zh-HK.md)。 |

如果你削弱以上任何一項，寫低點解、幾耐，同有咩補償。
「臨時」公開暴露好容易變成永久。

## 密鑰處理

- 用 CSPRNG 產生 token 同 webhook HMAC 密鑰
  （`openssl rand -hex 32`），每個 scope、每個部署都獨一無二。
- 將佢哋儲存喺 `.env`（模式 `600`，唔入版本控制）或者你平台嘅
  密鑰儲存。永遠唔好 commit、貼入 issue／聊天，或者燒入 image。
- 懷疑洩漏、營運者更換，同定期嗰陣輪換。輪換：更新 `.env`、
  重啟、更新消費者。
- 閘道 session 儲存同佢嘅備份係憑證材料：加密備份、限制存取、
  永遠唔好分享。
- 自我更新簽名金鑰：用專用 RSA 3072+ 金鑰對。**私鑰**用嚟簽
  release，永遠唔可以喺橋接 server、git 或者 `.env` 入面；
  離線或者放 secret store，並有備份。只有公鑰
  （`SELF_UPDATE_PUBLIC_KEY`／`SELF_UPDATE_PUBLIC_KEY_FILE`）
  放喺 server，而且要保護佢完整性——換咗佢就改變橋接信任邊個。
  來源 token（`SELF_UPDATE_GITEA_TOKEN`、可選
  `SELF_UPDATE_GITHUB_TOKEN`）必須唯讀。
- 記錄同審計記錄唔可以含有 token。如果你喺記錄入面搵到 token，
  當佢洩漏咗咁處理並輪換。

## 私隱：儲存咩、喺邊、幾耐

儲存喺你嘅基礎設施、橋接資料庫入面：

- **白名單群組入面所有訊息**（有觸發定無觸發都一樣），包括橋接
  帳號自己手動發送嘅訊息，等任務可以帶住近期上下文。上下文讀取
  上限係最近 20 條訊息（預設，`CONTEXT_LIMIT` 1–200）；儲存唔受呢個上限
  限制。
- 任務（觸發訊息、群組參照、狀態、認領／心跳資料、完成／失敗
  摘要）。
- 附件參照；附件檔案本身喺 WAHA 儲存入面（`/app/.media` volume），
  經閘道攞。
- 審計記錄（認領、回覆、管理動作、白名單改動、清理，同自我更新 check／apply／push／rollback 動作）。無審計
  API endpoint；喺主機上面嘅資料庫本地檢查。
- 白名單同設定。只供設定用嘅 discovery 模式期間，非白名單聊天嘅
  chat ID + 到期時間（永遠唔記內容）。

設計上唔儲存：非白名單群組嘅訊息內容、telemetry。（閘道本身
可能喺自己儲存入面快取 session／訊息資料——將佢納入你嘅
保留／刪除流程。）

保留期由營運者設定（`RETENTION_DAYS`，由記錄儲存嗰陣計起），
而且**只有你排程**清理先會執行（`POST /api/admin/cleanup`，
admin token；cron 例子見
[deployment.zh-HK.md](deployment.zh-HK.md)）。無任何嘢會自動
刪除，清理亦唔會刪除 WAHA `/app/.media` 入面嘅附件檔案——
嗰啲要另外清理。揀仍然容許你除錯同審計嘅最短保留期；話俾群員
知係幾耐；盡快尊重刪除要求，包括按各自排程處理附件同備份。

內容下一步去邊，係你嘅披露責任：如果任務由 Muse 或者其他模型
供應商處理，觸發訊息、上下文同附件就會離開你部 server 去嗰個
供應商。群員同意之前必須知道。見
[risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)。
檢查器／語音工具唔會將訊息內容印去 stdout（喚醒事件只帶任務 ID）。

## 加固清單

- [ ] 主機已修補、可行情況下磁碟加密、SSH 只用密鑰、防火牆預設
      拒絕；橋接／閘道 port 唔可以公開接觸。
- [ ] 專用號碼；閘道 dashboard／API 唔公開；已設定 API key。
- [ ] Token 按消費者分 scope；admin token 只由營運者持有。
- [ ] IP 白名單設定為 agent 實際來源（留空 = 停用）；bind 係
      loopback，或者非 loopback 只喺私人介面上用
      `ALLOW_PUBLIC_BIND=true`。
- [ ] `.env` 模式 `600`，唔入 git；備份已加密並測試過還原。
- [ ] 保留期刻意設定；清理**由你排程**（佢唔會自己行）；WAHA
      `/app/.media` 用同一排程清理；已驗證刪除。
- [ ] 已開啟記錄輪換；記錄當敏感資料看待。
- [ ] 定期檢視白名單；成員有變嗰陣重新確認同意。
- [ ] 升級流程經檢視；先讀 `CHANGELOG.md`。如果自我更新已
      開啟：專用簽名金鑰、私鑰一半唔上 server、來源寫死喺
      `.env`、來源 token 唯讀、admin token 同 agent token 分開
      保管、模式刻意揀（接受無人值守安裝先好用 `auto`）、
      回滾試過一次。如果你唔需要佢，確認
      `SELF_UPDATE_ENABLED=false`。

## 報告漏洞

見 [SECURITY.zh-HK.md](../SECURITY.zh-HK.md)。唔好為懷疑漏洞開
公開 issue，報告入面永遠唔好包含真 token、號碼、群組 ID 或者
訊息內容。
