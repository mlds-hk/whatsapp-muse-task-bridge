# 自我更新（self-update）

[English](self-update.md)

自我更新喺 **v0.2.0** 加入。佢係 **opt-in、預設關閉**
（`SELF_UPDATE_ENABLED=false`）。關閉嗰陣，橋接永遠唔會下載或者
執行遠端 code，升級維持人手做（見
[deployment.zh-HK.md](deployment.zh-HK.md#升級)）。開啟之後，你
只需要 bootstrap 個 container 一次，之後橋接 code 可以原地更新——
唔使每出一個版本就有人坐喺 server 前面重新部署。

> **先讀呢段：自我更新本質上就係遠端執行 code，係設計如此。**
> 邊個可以整出一個你部橋接會接受嘅更新包，邊個就可以喺橋接
> container 入面執行任意 code，旁邊就係你嘅 WhatsApp session、
> 群組訊息同 token。下面啲控制——專用簽名金鑰、來源寫死喺環境
> 變數、admin scope endpoint、備份同回滾——就係要將呢種權力
> 準確咁留喺你揀嘅人手上。如果你唔需要自我更新，就唔好開。

## 運作原理

Docker image 經一個細嘅 **wrapper** 啟動。每次啟動，wrapper 按
優先次序行：

1. `SELF_UPDATE_DIR/current`（預設 `/data/app/current`）下面嘅
   code——即係最近安裝嗰個更新；或者
2. image 內置嘅 code，如果未安裝過任何更新（或者 `current`
   唔存在）。

安裝更新唔會重建或者換走個 container。橋接會驗證新 code、將佢
暫存喺舊 code 旁邊、備份舊 code 同資料庫、原子咁將 `current`
symlink 切去新版本，然後以 **exit code 75** 退出，俾 wrapper／
Docker restart policy 用新 code 重新啟動佢。成個過程**唔用
`docker.sock`**、唔涉及 Docker API：橋接只可以換自己 data volume
入面自己嘅 code，控制唔到其他 container 或者主機。

呢個就係成個設計嘅重點：**bootstrap 一次**（部署 image、設定
下面啲環境變數），之後更新就係「驗證過嘅更新包交換 + 重啟」——
可以由你觸發、由你個 agent 經 admin API 觸發，或者如果你明確
咁揀，可以定時自動做。

## 更新包同簽名

三個來源送嘅都係同一樣嘢：一個有簽名嘅 **`tar.gz` 更新包**，
入面有新版橋接 code，仲有：

- `manifest.json`——更新包 `version`、來源 `commit`，同涵蓋
  更新包入面每個檔案嘅 **SHA-256** 清單；
- `manifest.json.sig`——對 `manifest.json` 嘅 **RSA PKCS#1 v1.5
  簽名（SHA-256）**。

要**全部**條件成立，橋接先會信任一個更新包：

- 簽名可以用你設定嘅公鑰驗證（`SELF_UPDATE_PUBLIC_KEY`，PEM
  字串；或者 `SELF_UPDATE_PUBLIC_KEY_FILE`，PEM 檔案路徑）；
- 更新包入面每個檔案都同 manifest 入面嘅 SHA-256 吻合；
- manifest 版本可接受（見下面管線入面嘅版本檢查）。

未簽名嘅包、用另一條金鑰簽嘅包、內容同 manifest 唔吻合嘅包，
一律**拒絕——fail closed**。無「照裝啦」嘅開關。如果無設定公鑰，
自我更新乜都安裝唔到。

呢個項目要用**專用簽名金鑰**（RSA 3072-bit 或以上）。私鑰用嚟
簽 release，永遠唔可以放喺橋接 server 或者 repo 入面；橋接
永遠只持有公鑰。見[簽 release](#簽-release)。

## 來源

來源只有三個，而且**來源只可以經環境變數設定**。API 可以觸發
由已設定來源更新，但永遠改唔到更新嚟自邊度——攞到 API 存取權
嘅攻擊者，唔可以將你部橋接指向佢部 server。

### 1. GitHub release

```dotenv
SELF_UPDATE_ENABLED=true
SELF_UPDATE_MODE=agent
SELF_UPDATE_PUBLIC_KEY_FILE=/data/self-update-public-key.pem
SELF_UPDATE_GITHUB_REPO=owner/name
# 可選，只有 repo 係私人、或者需要較高 rate limit 先要：
SELF_UPDATE_GITHUB_TOKEN=
```

`SELF_UPDATE_GITHUB_REPO` 以 `owner/name` 形式寫死喺環境變數；
橋接只會由嗰個 repo 嘅 release 攞有簽名嘅更新包，唔會去其他地方。

### 2. 私人 Gitea

適合將自己嘅 fork 或者私人 build 放喺自己 Gitea 嘅營運者：

```dotenv
SELF_UPDATE_ENABLED=true
SELF_UPDATE_MODE=agent
SELF_UPDATE_PUBLIC_KEY_FILE=/data/self-update-public-key.pem
SELF_UPDATE_GITEA_BASE_URL=https://gitea.example.com
SELF_UPDATE_GITEA_REPO=owner/name
SELF_UPDATE_GITEA_TOKEN=換成唯讀 token
```

`SELF_UPDATE_GITEA_TOKEN` 應該係只限嗰個 repo 嘅**唯讀** token。
橋接用佢攞有簽名嘅更新包；永遠唔會寫入 Gitea。

### 3. Agent API 推送

你個 agent（或者任何 admin scope client）直接上載有簽名嘅
更新包——適合橋接 server 連唔到 GitHub／Gitea，或者你個 agent
自己 build 同簽更新包嘅情況：

```dotenv
SELF_UPDATE_ENABLED=true
SELF_UPDATE_MODE=agent
SELF_UPDATE_PUBLIC_KEY_FILE=/data/self-update-public-key.pem
SELF_UPDATE_AGENT_PUSH_ENABLED=true
```

推送係喺 `SELF_UPDATE_ENABLED` 之上再加嘅 opt-in：
`POST /api/admin/update/push` 接受 raw `tar.gz` body，或者 JSON
入面嘅 `package_base64` 欄位。簽名檢查完全一樣——推送改變嘅
只係更新包點嚟，永遠唔改變佢有幾值得信任。

## 模式

`SELF_UPDATE_MODE` 控制邊個可以開始安裝：

| 模式 | 行為 |
|---|---|
| `manual` | 只查唔裝。橋接可以報告有無更新（`POST /api/admin/update/check`），但永遠唔安裝。 |
| `agent`（預設） | 由 admin scope API 呼叫觸發 check／apply／push／rollback。無任何定時動作。 |
| `auto` | 橋接每隔 `SELF_UPDATE_AUTO_INTERVAL_SECONDS` 檢查一次，並自動安裝新嘅有簽名更新包。明確 opt-in；先讀下面風險說明。 |

`auto` 會將「逐個版本決定」呢一步攞走。簽名金鑰或者 release
來源一旦被攻陷，下一次檢查就會變成喺你部 server 執行 code，
中間無人審過嗰個 release。只有當你控制住簽名金鑰同來源、而且
接受呢個換取無人值守修補嘅取捨，先好揀 `auto`。

## 設定參考

| 變數 | 預設 | 用途 |
|---|---|---|
| `SELF_UPDATE_ENABLED` | `false` | 總開關。關閉 = 唔下載、唔安裝、更新 endpoint 拒絕安裝。 |
| `SELF_UPDATE_MODE` | `agent` | `manual`（只查）／`agent`（API 觸發）／`auto`（定時檢查 + 安裝）。 |
| `SELF_UPDATE_DIR` | `/data/app` | 已安裝版本、`current` symlink、暫存同備份放邊度。必須喺持久 data volume 上面。 |
| `SELF_UPDATE_PUBLIC_KEY` | — | 用嚟驗證 `manifest.json.sig` 嘅 PEM 公鑰。 |
| `SELF_UPDATE_PUBLIC_KEY_FILE` | — | PEM 公鑰檔案路徑；`SELF_UPDATE_PUBLIC_KEY` 嘅替代。 |
| `SELF_UPDATE_GITHUB_REPO` | — | 寫死嘅 GitHub 來源，`owner/name`。 |
| `SELF_UPDATE_GITHUB_TOKEN` | — | 可選 GitHub token（私人 repo／rate limit）。唯讀已經夠。 |
| `SELF_UPDATE_GITEA_BASE_URL` | — | 你部 Gitea 嘅 base URL。 |
| `SELF_UPDATE_GITEA_REPO` | — | 寫死嘅 Gitea 來源，`owner/name`。 |
| `SELF_UPDATE_GITEA_TOKEN` | — | 嗰個 repo 嘅唯讀 Gitea token。 |
| `SELF_UPDATE_AGENT_PUSH_ENABLED` | `false` | 容許經 `POST /api/admin/update/push` 推送有簽名更新包。 |
| `SELF_UPDATE_AUTO_INTERVAL_SECONDS` | 見 `.env.example` | `auto` 模式嘅檢查間隔。 |
| `SELF_UPDATE_MAX_PACKAGE_BYTES` | 見 `.env.example` | 更新包大小硬上限；大過就拒絕。 |
| `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` | 見 `.env.example` | 新版本重啟後有幾耐變健康，先至自動回滾。 |

你 checkout 入面嘅變數名同預設值以隨附 `.env.example`／Compose
檔為準；如果同呢張表唔同，以隨附檔案為準，呢張表係 bug，
請報告。

## 啟用自我更新

1. 產生一對專用簽名金鑰（見下），私鑰放喺**唔係**橋接 server、
   亦唔係 repo 嘅地方。
2. 將**公鑰**放上 server，用 `SELF_UPDATE_PUBLIC_KEY_FILE`
   指向佢（或者用 `SELF_UPDATE_PUBLIC_KEY` 內嵌）。
3. 揀你要用嘅來源，設定佢哋嘅變數。唔用嘅來源唔好設定——
   未設定嘅來源用唔到。
4. 設定 `SELF_UPDATE_ENABLED=true` 同揀模式。先用 `manual`
   或者 `agent`；去 `auto` 要刻意決定。
5. 重啟橋接一次，俾佢讀到新環境變數（呢個就係 bootstrap；
   之後嘅更新唔需要再做）。
6. 用 `GET /api/admin/update/status` 確認，再
   `POST /api/admin/update/check`。Check 報告嘅版本啱你預期，
   先好 apply。

Admin token 要同你個 agent 日常使用嘅 token（`read`／`write`）
分開。更新 endpoint 需要 `admin` scope：如果要俾 agent 觸發
更新，要明白俾 admin token 佢，同時俾咗白名單、cleanup 同
media 回覆嘅權力佢——見
[security-and-privacy.zh-HK.md](security-and-privacy.zh-HK.md)。

## 簽 release

喺你控制嘅機器上面產生專用 RSA 金鑰對（3072-bit 或以上）——
永遠唔好喺橋接 server 上面產生：

```sh
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 \
  -out self-update-private-key.pem
chmod 600 self-update-private-key.pem
openssl pkey -in self-update-private-key.pem -pubout \
  -out self-update-public-key.pem
```

- `self-update-private-key.pem` 用嚟簽 release。當佢係 root
  憑證咁保管：離線或者放 secret store、有備份、永遠唔 commit、
  永遠唔複製去橋接 server。如果佢外洩，任何人都可以簽一個
  你部橋接會安裝嘅包——輪換方法係將新公鑰部署去 server，
  之後嘅 release 用新私鑰簽。
- `self-update-public-key.pem` 放喺橋接 server，係
  `SELF_UPDATE_PUBLIC_KEY_FILE` 指向嗰份。佢唔係 secret，
  但佢嘅完整性好重要：邊個換到佢，邊個就控制你部橋接信任邊個。

用隨附 script build 同簽更新包，佢會產生包含 `manifest.json`
（version、commit、逐檔 SHA-256）同 `manifest.json.sig` 嘅
`tar.gz`：

```sh
python3 scripts/sign_release.py build \
  --version 0.2.0 \
  --commit <git-commit-sha> \
  --key self-update-private-key.pem \
  --out whatsapp-muse-task-bridge-0.2.0.tar.gz
```

然後將嗰一個檔案發佈去你設定嘅來源：附加去 GitHub release、
上載去你嘅 Gitea release，或者經 `POST /api/admin/update/push`
推送。成條路徑先用即棄部署加佢自己嘅金鑰對試一次。

## Admin endpoint

所有更新 endpoint 都需要 **`admin` scope**，每個動作都會寫入
審計記錄。`SELF_UPDATE_ENABLED=false` 嗰陣，佢哋拒絕安裝任何嘢。

| Method | Path | 用途 |
|---|---|---|
| `GET` | `/api/admin/update/status` | 目前 version／commit、模式、已設定來源、可回滾嘅上一版、上次檢查／更新結果。 |
| `POST` | `/api/admin/update/check` | 問已設定來源有無更新嘅有簽名更新包。唔安裝任何嘢。 |
| `POST` | `/api/admin/update/apply` | 由已設定來源下載同安裝：`{"source": "github"}` 或者 `{"source": "gitea"}`。來源必須已經寫死喺環境變數。 |
| `POST` | `/api/admin/update/push` | 直接上載有簽名更新包（raw `tar.gz` body，或者 JSON `{"package_base64": "..."}`）。需要 `SELF_UPDATE_AGENT_PUSH_ENABLED=true`。 |
| `POST` | `/api/admin/update/rollback` | 切返去保留嘅上一版並重啟。 |

```sh
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/update/status

curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/update/check

curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"source": "github"}' \
  http://127.0.0.1:8787/api/admin/update/apply

# 推送有簽名更新包（raw body 形式）
curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/gzip" \
  --data-binary @whatsapp-muse-task-bridge-0.2.0.tar.gz \
  http://127.0.0.1:8787/api/admin/update/push

curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
  http://127.0.0.1:8787/api/admin/update/rollback
```

留意成功嘅 apply／push／rollback 會重啟橋接（exit code 75），
所以程序退出嗰陣連線可能中斷；之後用
`GET /api/admin/update/status` 同 `GET /healthz` 確認結果，
唔好淨係靠 apply 嘅回應假設成功。

## 更新管線、備份同回滾

任何來源嘅安裝，都行同一條管線：

1. **驗證。** 檢查 `manifest.json` 嘅 RSA 簽名，再對照 manifest
   檢查每個檔案嘅 SHA-256。任何唔吻合，喺解包就位之前就拒絕
   個包。
2. **安全暫存。** 解包去 `SELF_UPDATE_DIR` 下面嘅暫存目錄，
   拒絕絕對路徑、`..` 路徑穿越，同會逃出暫存目錄嘅 symlink。
3. **Code 基本檢查。** 將暫存 code byte-compile（`compileall`）
   並檢查 manifest 版本，連 import 都唔到嘅包永遠唔會切入去。
4. **備份。** 切換之前，將目前運行緊嘅 code 同 SQLite 資料庫
   複製一份備份。
5. **原子切換。** 將 `current` symlink 指向新版本，以 exit
   code 75 退出；wrapper／Docker 用新 code 重啟橋接。
6. **健康檢查。** 如果新版本喺
   `SELF_UPDATE_HEALTH_TIMEOUT_SECONDS` 內變唔健康，或者
   crash-loop，橋接會**自動回滾**去上一版（需要嗰陣連同備份
   嘅資料庫狀態），並用上一版重啟。

成功更新之後會保留上一版，所以隨時可以用
`POST /api/admin/update/rollback` 人手切返去——例如新版本
健康、但喺你啲群組入面行為唔妥嗰陣。回滾本身亦有審計記錄。
自我更新嘅備份係更新本身嘅安全網，唔代替你平時對 data
volume、WAHA session 同 media 嘅備份（見
[deployment.zh-HK.md](deployment.zh-HK.md#備份)）。

## 風險同加固

- **自我更新係遠端執行 code。** 簽名私鑰、admin token、同任何
  可以發佈去你已設定來源嘅帳號，都要當橋接 container 嘅 root
  權限咁看待。
- **專用簽名金鑰。** 一條金鑰專俾呢部橋接嘅 release 用，RSA
  3072+，私鑰一半永遠唔上橋接 server、永遠唔入 git、離線備份。
  輪換即係部署新公鑰。
- **Admin token 分開保管。** 日常 agent 工作用 `read`／`write`。
  更新 endpoint 需要 `admin`；俾 agent admin token 觸發更新，
  同時俾咗白名單／cleanup／media 權力佢。要刻意決定、保持
  IP 白名單開啟、懷疑外洩就輪換 admin token。
- **來源寫死喺 env，係刻意嘅。** 無 API 呼叫可以改
  `SELF_UPDATE_GITHUB_REPO`、Gitea base URL／repo，或者公鑰。
  改佢哋要喺 server 上面編輯 `.env` 並重啟——係營運者動作，
  唔係遠端動作。
- **來源 token 唯讀。** `SELF_UPDATE_GITEA_TOKEN`（同如果用嘅
  `SELF_UPDATE_GITHUB_TOKEN`）應該只讀到嗰一個 repo，乜都做唔到
  其他嘢。唯讀 token 外洩，唔可以變成發佈憑證。
- **`auto` 模式係最利嗰邊。** 佢唔經逐個版本決定就安裝。加埋
  被攻陷嘅金鑰或者來源，就係無人值守執行 code。除非你明確
  想要無人值守修補、而且控制住成條鏈，否則用 `agent` 或者
  `manual`。
- **永遠 fail closed。** 未簽名、簽錯、過大、路徑穿越或者
  compile 唔到嘅包都會被拒絕，運行緊嘅版本唔受影響。如果你
  見到一個你預期之外嘅更新成功，當佢保安事件處理：關閉自我
  更新（`SELF_UPDATE_ENABLED=false`，重啟）、保留審計記錄、
  輪換 admin token 同簽名金鑰。

## 故障排查

| 症狀 | 可能原因同處理 |
|---|---|
| 更新 endpoint 拒絕／報告已停用 | `SELF_UPDATE_ENABLED` 唔係 `true`，或者改完 `.env` 無重啟橋接。睇 `GET /api/admin/update/status`。 |
| `check` 乜都搵唔到 | 來源變數未設定或者指向錯 repo；嗰度未發佈 release／更新包；或者已發佈包版本唔係更新。檢查 env 寫死嘅指向，唔係 API——API 改唔到來源指向。 |
| 更新包被拒：簽名 | 用咗同已設定公鑰唔對應嘅私鑰簽、manifest 簽完之後被改過、或者無設定公鑰。用 `scripts/sign_release.py` 重新簽，並確認 `SELF_UPDATE_PUBLIC_KEY`／`SELF_UPDATE_PUBLIC_KEY_FILE`。呢個拒絕正係系統正常運作。 |
| 更新包被拒：checksum／路徑穿越／symlink | 包內容同 `manifest.json` 唔吻合，或者 archive 有絕對／`..` 路徑或者逃逸 symlink。用簽名 script 重新 build 個包；唔好人手改已簽名嘅包。 |
| 更新包被拒：太大 | 包大過 `SELF_UPDATE_MAX_PACKAGE_BYTES`。確認你推送嘅係橋接更新包（唔係成個 repo／image），或者喺 `.env` 刻意調高上限。 |
| `push` 被拒 | `SELF_UPDATE_AGENT_PUSH_ENABLED` 唔係 `true`、自我更新已停用、或者呼叫者無 `admin` scope。 |
| `manual` 模式 `apply` 乜都唔裝 | 呢個係 `manual` 模式按設計運作：只查唔裝。想安裝就喺 `.env` 轉 `agent`（或者 `auto`）並重啟。 |
| 橋接重啟咗但版本無變 | 健康檢查失敗或者新 code crash-loop，自動回滾恢復咗上一版。睇 `GET /api/admin/update/status` 同 container 日誌入面失敗版本嘅錯誤。 |
| 新版本健康但行為唔妥 | `POST /api/admin/update/rollback` 返去保留嘅上一版，查清楚先再重新 apply。 |
| 橋接行 image code 而唔係已更新 code | `SELF_UPDATE_DIR/current` 唔存在——data volume 被清走／重建，或者 `SELF_UPDATE_DIR` 指向新位置。Wrapper 按設計退回 image code；重新 apply 更新，並檢查 volume mount。 |
| 還原 volume 之後更新停咗 | 還原舊 data volume 同時還原舊 `current` symlink 同更新狀態。睇 status，再重新 check／apply。 |

## 關閉自我更新

設定 `SELF_UPDATE_ENABLED=false` 並重啟。橋接會繼續行
`current` 指向嘅 code、停止檢查／下載，更新 endpoint 拒絕
安裝。人手升級（git pull／新 image，見
[deployment.zh-HK.md](deployment.zh-HK.md#升級)）無論自我更新
開定關都照樣得——部署新 image 亦係更新目錄本身損壞嗰陣嘅
恢復方法。
