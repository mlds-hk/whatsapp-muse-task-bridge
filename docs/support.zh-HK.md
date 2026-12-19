# 支援

[English](support.md)

## 社群支援（免費，盡力而為）

- **GitHub issues** 用嚟報 bug 同提功能要求。先搜尋現有 issues；
  附上版本、部署形態（OS、Docker/Compose 版本、閘道同版本）、
  你預期咩、實際發生咩，同已遮蔽嘅 logs。**永遠唔好**附上 token、
  真電話號碼、群組 ID、訊息內容、`.env` 檔案或者 session 資料。
- **保安問題** 經 [SECURITY.zh-HK.md](../SECURITY.zh-HK.md) 入面嘅
  私人途徑提出，唔好開公開 issue。
- 歡迎以 pull request 修正文件——見
  [CONTRIBUTING.zh-HK.md](../CONTRIBUTING.zh-HK.md)。

社群支援**無 SLA**：唔保證回覆時間、修復時間或者相容性承諾。
維護者按能力分流處理。WhatsApp 限制／封鎖帳號、平台改動令閘道
失效，同你自己嘅 hosting／網絡問題，都唔喺社群支援可以解決嘅
範圍之內。

## MLDS 付費支援（同開源項目分開）

維護者 MLDS 為機構——尤其香港中小企——提供付費服務，俾想得到成果
但唔想自己營運橋接嘅機構：

- 喺你嘅基礎設施（你控制嘅 server/NAS/cloud）上面部署，包括呢啲
  文件入面嘅安全／同意設定。
- 同你嘅工作流程同 agent 設定整合。
- 為營運者同群組管理員提供培訓（可用廣東話）。
- 按書面協議提供持續支援，範圍同回覆目標都有寫明。

界線講清楚，期望先唔會錯：

- 付費支援係同 MLDS 嘅**獨立商業協議**。佢唔改變 Apache-2.0
  授權，開源 code 無佢都仍然可以用。
- 無任何支援級別可以保證唔受 WhatsApp 限制／封號、平台改動令
  非官方閘道失效，或者第三方（WhatsApp/Meta/Muse／閘道）可用性
  影響。邊個承諾到，邊個就係過度推銷。
- 付費工作唔會買到 roadmap 控制權，或者核心保安修復嘅私人 fork；
  保安修復會落喺公開項目入面。
- 香港落地資源（廣東話教學、本地使用模式）喺
  [muse.com.hk](https://muse.com.hk)，一個非官方香港 Muse 用戶
  網站。項目本身無香港 fork。

付費查詢請用 MLDS／muse.com.hk 公布嘅聯絡途徑。初步查詢唔好
傳送 secret、token 或者群組內容。

## Bug 報告要包括咩

```text
Version:            (bridge release / commit)
Gateway:            (name + pinned version, e.g. WAHA x.y.z)
Deployment:         (OS, Docker/Compose versions, bind/IP-allowlist shape)
Agent:              (Muse adapter 30/0/300, or your own)
Expected:
Actual:
Redacted logs:      (no tokens, numbers, group IDs, message content)
```

附有真個人資料或者 secret 嘅報告，會被要求遮蔽後再交；維護者
可能會由 issue 入面刪除嗰啲內容，以限制暴露。
