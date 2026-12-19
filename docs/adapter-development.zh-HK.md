# Adapter 開發

[English](adapter-development.md)

Adapter 有兩個接縫。要分開佢哋：混淆兩者，正係一個任務橋接靜靜雞
變成乜都得嘅閘道嘅開端。

1. **閘道 adapter** 將橋接核心連去訊息平台嘅 session（v0.1 係
   WAHA/WhatsApp）。
2. **Agent adapter** 將 worker（v0.1 係 Muse，或者你自己嗰個）連去
   橋接嘅任務 API。

## Agent adapter（常見情況）

Agent adapter 係任何識講[HTTP API](api.zh-HK.md)嘅程式：

```text
poll GET /api/pending (read)
  -> POST /api/pending/claim (write)
  -> fetch context/attachments (read)
  -> work, POST /api/tasks/{id}/heartbeat (write)
  -> POST /api/reply (write)
  -> POST /api/tasks/{id}/complete | /fail (write)
POST /api/heartbeat (write) for worker liveness
```

一個守規矩嘅 agent adapter 要做到：

- **最小 scope。** 最多 `read` + `write`。預設永遠唔好俾 agent
  `admin` token；白名單／清理／media 回覆同自我更新 endpoint
  （`/api/admin/update/*`）都係營運者嘅動作。唯一刻意例外係
  營運者想俾 agent 觸發有簽名自我更新——要明白 admin token
  同時帶住白名單／cleanup／media 權力、保持 IP 白名單開啟，
  做之前先睇 [self-update.zh-HK.md](self-update.zh-HK.md)。
- **誠實回報心跳。** 做緊嘢嗰陣回報心跳；關機或者任務唔喺範圍之內
  嗰陣就交接（`POST /api/tasks/{id}/handover`），唔好等 lease 過期。
- **唔好靜靜雞死咗。** 將一個快速檢查配一個獨立、慢啲嘅兜底，
  好似 Muse adapter 嘅 30 / 0 / 300 咁（30 秒檢查間隔、0 秒
  queue-up、300 秒平台 cron 兜底）。如果你個 checker 可以卡住，
  就要有其他嘢察覺到。
- **回覆紀律。** 回覆係以任務為範圍、而且用戶睇得到。唔明確嘅失敗
  之後重發之前要先檢查；唔好重複。如果群員有可能將自動／初步內容
  誤認為真人或者最終答案，就要標明係嗰類內容。
- **上下文最小化。** 橋接會儲存白名單群組所有訊息，並俾你最近 20 條（預設，`CONTEXT_LIMIT` 1–200，
  由最舊排起）做任務上下文。用嗰啲就夠；唔好喺任務以外
  抓取或者封存群組歷史。只將任務需要嘅嘢轉發俾模型供應商，並確保
  群員同意涵蓋儲存同嗰種處理兩方面（見
  [risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)）。
- **長度上限。** Worker 名最多 64 字元；回覆文字最多 16000 字元。
  Media 回覆要同時有 `approved=true` 同 admin token——agent adapter
  唔應該持有 admin token，所以 media 發送維持係營運者嘅動作。
- **失敗要俾人睇到。** 重複失敗嗰陣，用 `fail` 完成成個循環，
  適當時喺群入面留一句簡短說明——唔好靜默。

## 閘道 adapter

閘道 adapter 將平台事件翻譯成橋接 webhook，又將橋接回覆翻譯成平台
發送。要加一個：

- **入站：** 用同 WAHA 路徑等效嘅 HMAC 簽署將事件送去橋接 webhook
  （`POST /webhook/waha` 係 v0.1 嘅 endpoint；新閘道應該有自己嘅
  webhook 路徑同 secret，唔好重用 WAHA 嗰個）。保留核心需要嘅資料：
  群組／chat 參照、發送者、訊息 ID、時間戳、觸發資訊
  （@ 提及／回覆邊條）、附件參照。
- **出站：** 實作任務回覆嘅文字發送；media 發送維持喺
  `POST /api/reply/media` 後面，嗰度要同時有 `approved=true`
  同 admin token。
- **Session 處理：** 寫明 session 點連結、儲存、備份同撤銷。
  Session 儲存就係憑證材料。
- **風險要老實：** 好似 [risk-and-consent.zh-HK.md](risk-and-consent.zh-HK.md)
  講 WhatsApp 咁坦白，寫明你個閘道嘅平台條款同執法風險。隱瞞帳號
  風險嘅 adapter 唔會被 merge。
- **唔好漏出語義：** 白名單、觸發、認領／心跳／接手、保留同審計都
  喺核心入面。如果你個閘道需要改核心，就將佢作為核心改動連同測試
  提出，唔好扮 adapter 魔法。

## Adapter 嘅非目標

呢啲會改變項目嘅風險同同意狀況，唔會接受作為順手加入嘅改動；
請先開 issue 提出：

- 喺任務以外發送俾任意號碼／群組。
- 群發、廣播或者行銷發送。
- 讀取非白名單群組，或者建立群組歷史封存。
- 秘密監察、冒充真人，或者隱藏 agent 身份。
- Adapter 自己實作自我更新，或者任何喺核心 opt-in 有簽名自我
  更新（v0.2：預設關閉、來源 env 寫死、驗簽名、備份同回滾——
  見 [self-update.zh-HK.md](self-update.zh-HK.md)）以外下載／
  執行遠端 code 嘅機制。Adapter 唔可以加自己嘅更新渠道、
  改更新來源指向，或者持有簽名私鑰。
- 喺核心入面做通告／公告 OCR 或者本地 LLM 快速回覆；呢啲如果要做，
  應該放喺清楚標明嘅可選模組入面。

## 測試你嘅 adapter

- 單元測試唔可以需要真 WhatsApp 號碼、真群組，或者連去
  WhatsApp/Meta/Muse 嘅網絡存取。將閘道／agent 邊界造假。
- 包括：白名單拒絕、非觸發拒絕、壞 HMAC 拒絕、認領排他性、
  心跳 lease 續期、逾時接手、complete/fail 終局性、scope 執行
  （`read` 唔可以回覆，`write` 唔可以做管理）。
- 永遠唔好將真號碼、群組 ID、訊息內容、token 或者 session 資料
  commit 做 fixture。只用合成資料——見
  [CONTRIBUTING.zh-HK.md](../CONTRIBUTING.zh-HK.md)。
