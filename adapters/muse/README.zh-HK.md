# Muse adapter — WhatsApp Muse Task Bridge

[English](README.md)

讓 Muse 做 WhatsApp 群組任務嘅 worker：bridge 收到觸發訊息入 queue，
呢個 adapter 負責「叫醒」Muse、claim 任務、回覆，唔使人手盯住個群組。

> **非官方聲明**：WhatsApp Muse Task Bridge 由 MLDS 維護，係社群項目，
> **唔係** WhatsApp、Meta 或 Muse 官方產品，同佢哋冇任何隸屬或背書關係。
> 「WhatsApp」同「Muse」係各自權利人嘅商標，呢度只係描述互通對象。
>
> **封號風險提示**：bridge 用非官方方式連結 WhatsApp 帳號（linked
> device），唔符合 WhatsApp 官方 API 模式，帳號有被限制甚至封號嘅風險。
> 請用專用號碼、低頻率、只回覆明確觸發嘅訊息，唔好群發或做推廣；
> 風險自負，維護者唔承擔帳號損失。

## 檔案

| 檔案 | 用途 |
| --- | --- |
| `checker.py` | VM Cron Job checker：poll pending、去重、wake 上層 |
| `platform-cron.zh-HK.md` | 平台 Cron Job 兜底範本說明 |
| `voice.py` | 語音範例：轉 mono 48 kHz Opus `.oga` 後經 media API 發送 |
| `config.example.env` | 設定範例（placeholder，唔好填真 token 入 repo） |

## 安裝 / 設定

只需要 Python 3.10+（標準庫，冇第三方依賴）。語音功能另外需要系統
裝有 `ffmpeg`（含 `libopus` encoder），見 `voice.py` 開頭嘅授權注意。

```bash
cp config.example.env config.env   # 填入你自己 bridge 嘅 URL 同 token
set -a; . ./config.env; set +a
python3 checker.py                 # 長駐 poll；--once 只查一次
```

設定全部經 env 或 CLI 參數（`python3 checker.py --help`），adapter 冇寫死
任何地址、token、chat id 或 runtime hook。

## 30 / 0 / 300 係咩

三個可調 variable，預設值就係「30/0/300」：

| Variable | 預設 | 意思 |
| --- | --- | --- |
| `CHECK_INTERVAL_SECS`（Check interval） | `30` | VM Cron Job checker 每幾多秒查一次 pending |
| `QUEUE_UP_SECS`（Queue up time） | `0` | 新任務入 queue 後等幾耐先 wake，期間到嘅任務合併成一次 wake；`0` = 即刻 wake |
| `PLATFORM_CRON_INTERVAL_SECS` | `300` | 平台 Cron Job 兜底每幾多秒查一次（見 `platform-cron.zh-HK.md`） |

點解咁分工：VM checker 反應快（30 秒內），但 VM 可能瞓覺/重啟/斷線；
平台 Cron Job 慢啲（300 秒）但獨立運行，VM 停咗都仲有人查 queue，
唔會出現「訊息入咗 queue 但冇人知」。Queue up time 預設 0 即刻 wake，
任務密嘅群組可以調高（例如 20–60 秒）將連珠炮訊息合併成一次處理，
減少重複 wake；代價係回覆慢咁多秒。

另外 `REWAKE_AFTER_SECS`（預設 600）：任務 wake 咗但一直未被 claim
（worker 死咗/漏咗），過咗呢段時間 checker 會再 wake 一次，唔會石沉大海。
Wake 本身失敗（例如 WAKE_COMMAND 出錯）嗰陣，checker **唔會**當已 wake，
下一輪 poll 會即刻重試，唔使等 re-wake 間隔。

## Claim / heartbeat 流程

```
群員 @觸發 ──► bridge 入 queue (pending)
                  │
VM checker 每 30s GET /api/pending (read token)
                  │  有新任務（去重後）──► wake 上層
                  ▼                         （預設 print JSON；
Muse worker 醒 ──► POST /api/pending/claim (write token)   或執行 WAKE_COMMAND）
                  │
                  ├─ 處理期間定期 POST /api/tasks/{id}/heartbeat
                  ├─ 完成：POST /api/reply 回覆，然後 POST /api/tasks/{id}/complete
                  ├─ 失敗：POST /api/tasks/{id}/fail（可重試/轉人工）
                  └─ 搞唔掂要交俾人：POST /api/tasks/{id}/handover
checker 本身定期 POST /api/heartbeat，俾 bridge 知道 checker 仲生勾。
```

要點：

- **checker 預設唔 claim**。Claim 係 worker 嘅事：worker 醒唔到就唔好
  霸住個任務，咁平台 Cron Job 兜底或者下一次 re-wake 先有機會接手。
  只有單機部署、checker 同 worker 同生共死時，先用 `--claim`。
- **去重**：checker 將已 wake 嘅 task id 記入 `STATE_FILE`，同一任務
  唔會重複 wake；任務離開 pending（被 claim/完成）後記錄會清除。
- **錯誤退避**：poll 失敗（網絡/API 錯誤）會指數退避重試（上限 300 秒），
  唔會狂打 bridge。
- **WAKE_COMMAND**：可選。設定咗就喺 wake 時執行該命令，wake 事件 JSON
  經 stdin 傳入，`TASK_IDS` / `TASK_COUNT` 經 env 傳入；唔設定就只係
  print JSON 俾上層（例如你嘅 agent runtime）自己處理。Wake 事件同
  checker stdout **只含 task id，唔印訊息內容**。點叫醒 Muse
  由你嘅部署決定，adapter 唔假設任何特定 runtime。
- **長度上限**：worker 名最多 64 字元；回覆文字最多 16000 字元。

## 身份標籤：唔扮用戶

- AI 回覆必須清楚標示係 AI 助手（例如用專用號碼、顯示名加「AI 助手」、
  回覆開頭或簽名標明），**唔可以扮成真人或扮成帳號主人**講嘢。
- 唔好用主人私人號碼發 AI 回覆；用專用嘅公司/助手號碼。
- AI 講嘅嘢唔等於主人承諾；涉及金錢、合約、對外承諾嘅回覆，要主人確認。

## 群員知情同意

- 將 AI 加入群組之前，**必須先通知群員**：**白名單群組所有訊息都會
  儲存**喺營運者 server（唔係淨係觸發咗嗰啲），agent 做任務嗰陣讀
  最近 20 條（預設，`CONTEXT_LIMIT`）做上下文；幾時先會回覆（@觸發或回覆橋接訊息，後者常開）、
  附件/語音會點處理、記錄保留幾耐（cleanup 要營運者自己排程先會刪）。
- 只喺白名單群組啟用，唔好靜靜雞加 AI 入人哋嘅群組。
- 群員唔同意就唔好加；有人退出同意就要停用並清理相關記錄。
- 訊息同附件可能含個人資料：只保留工作所需，唔好公開、唔好拎去訓練
  模型或作其他用途，除非另有明確同意同法律依據。

## 語音（voice.py）

```bash
# 先睇會做咩，唔真係發送：
python3 voice.py --input reply.wav --chat-id <CHAT_ID> --dry-run
# 真發送（需要 admin token）：
python3 voice.py --input reply.wav --chat-id <CHAT_ID>
```

音檔會轉成 mono、48 kHz、Opus、`.oga`，metadata 會 strip 走，先經
`POST /api/reply/media` 以 JSON（base64 data）發送。Media 發送要
**同時**有 `approved=true` 同 admin token，缺一不可。欄位跟核心 API
契約：`chat_id`、`kind=voice`、`mimetype`、`filename`、`caption`、
`approved`、`data_base64`。voice.py stdout 唔會印 base64 payload
或者訊息內容。

## 測試

```bash
python3 -m unittest tests.test_muse_adapter -v   # 喺 repo 根目錄
```

測試用假 fetcher/clock，唔掂網絡、唔掂真 WhatsApp。
