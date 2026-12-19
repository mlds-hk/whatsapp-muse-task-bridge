# 保安政策

[English](SECURITY.md)

## 報告漏洞

懷疑有漏洞請**私人**報告，唔好開公開 issue、pull request，
或者喺群組訊息入面講。

首選途徑：本 repo 嘅 **GitHub private vulnerability reporting**
（GitHub → Security 分頁 →「Report a vulnerability」）。

呢個功能預設唔會開：維護者要喺建立 repo 嗰陣，喺 repo 設定
（Settings → Code security → Private vulnerability reporting）
啟用佢，喺第一次公開發佈之前完成。喺 Security 分頁未見到
「Report a vulnerability」按鈕之前，唔好假設佢已啟用——改用
呢個後備方法：開一個**唔含任何漏洞細節嘅最簡公開 issue**
（例如標題「Security report — private contact requested」，
內容要求維護者開私人渠道），維護者會回覆俾一條私人途徑
（例如一份可以加你入去嘅 GitHub Security Advisory 草稿，
或者維護者喺回覆入面公佈嘅其他私人聯絡方式）。唔好將細節、
proof-of-concept 或 secret 放入公開 issue，喺私人渠道建立之前，
亦唔好經其他途徑傳送。

報告請包括：

- 受影響版本／commit 同組件（bridge 核心、Muse adapter、
  gateway adapter、自我更新、部署檔案、有保安影響嘅文件）。
- 影響：攻擊者得到咩（任務注入、上下文洩漏、以 bridge 身份
  回覆、管理動作、session 被攻陷……），同佢哋事先需要咩存取權。
- 只用**合成資料**嘅重現步驟。
- 建議修法（如果你有）。

**永遠唔好**喺報告入面包括真 token、HMAC secret、電話號碼、
群組 ID、訊息內容、附件、`.env` 檔案或 gateway session 資料。
如果調查期間有 secret 暴露咗，rotate 佢並講明；唔好傳送
secret 本身。

## 預期處理方式

- 盡力確認收到。呢個係小型開源項目，冇保安 SLA。
- 協調披露：請俾維護者合理時間修復同發佈，先至公開細節。
  如果漏洞正被積極利用，喺報告入面講明。
- 如果你想，會喺 release notes 入面按你提供嘅名字／handle
  鳴謝。

## 支援版本

| 版本 | 支援 |
|---|---|
| 0.2.x（最新發佈） | 有——保安修復先落呢度。 |
| 較舊／未發佈 snapshot | 冇——請升級到最新發佈。 |

第一次公開發佈之前，只有目前嘅開發 snapshot 存在；報告嗰陣
請標明 commit。呢個表每次發佈都要更新。

## 營運者責任（唔屬於本項目漏洞）

以下係部署／營運問題；見
[docs/security-and-privacy.zh-HK.md](docs/security-and-privacy.zh-HK.md) 同
[docs/risk-and-consent.zh-HK.md](docs/risk-and-consent.zh-HK.md)：

- 將 bridge 或 gateway 暴露去公開互聯網。
- 弱、重用或洩漏嘅 token；commit `.env` 或 session 資料。
- 連結私人／主要號碼；帳號被限制或封號。
- 未經群員同意加群組。
- 主機、或者 agent／model 供應商帳號被攻陷。
- 開啟 opt-in 自我更新之後，失去簽名私鑰、admin token 或者
  寫死 release 來源嘅控制；揀 `auto` 模式但唔接受無人值守
  安裝。（令未簽／簽錯更新包安裝到、經 API 改到來源指向、
  或者逃出暫存目錄嘅缺陷**屬於**範圍之內——請報告。見
  [docs/self-update.zh-HK.md](docs/self-update.zh-HK.md)。）

不過，如果**預設值或文件**令一個謹慎嘅營運者部署出唔安全嘅
設定，咁就屬於範圍之內——請報告。

## 本 repo 嘅 secret 處理

- Git 歷史入面唔可以有 secret：token、HMAC secret、API key、
  session 資料、真號碼／群組 ID／訊息內容。CI 會跑 secret
  scan；佢係安全網，唔係小心嘅替代品。
- 如果 commit 咗 secret：先 rotate，再清理歷史。Rotate 先係
  真正封住個窿嘅動作。
- Test fixtures 只用合成資料。
- 自我更新簽名私鑰永遠唔 commit、永遠唔放上 bridge server；
  嗰度只部署公鑰。
