# 平台 Cron Job 兜底範本

[English](platform-cron.md)

WhatsApp Muse Task Bridge 嘅 Muse adapter 用兩層檢查，唔靠單一進程：

| 層 | 名稱 | 預設間隔 | 職責 |
| --- | --- | --- | --- |
| 第一層 | **VM Cron Job**（`checker.py`） | Check interval 30 秒 | 反應快：poll pending、去重、即刻 wake（Queue up time 預設 0） |
| 第二層 | **平台 Cron Job**（本範本） | 300 秒 | 兜底：VM 瞓覺/重啟/斷線期間，獨立查 pending，有嘢就自己 claim 處理 |

點解要兩層：VM 會瞓覺、會重啟、網絡會斷，單靠 VM Cron Job 會出現
「訊息入咗 queue，但冇人 wake 到 worker」嘅靜默延遲。平台 Cron Job
由 agent 平台排程，唔依賴 VM 狀態，慢啲但唔會一齊死；VM 正常時佢
查到嘅多數係空 queue，靜默退出，成本好低。

## 平台 Cron Job 任務範本

將下面內容改成你平台嘅排程任務（每 300 秒一次，即
`PLATFORM_CRON_INTERVAL_SECS=300`），URL 同 token 用你自己嘅設定，
唔好將真 token 寫入公開 repo：

> 你係 WhatsApp Muse Task Bridge 嘅兜底檢查員。每 300 秒執行一次：
>
> 1. `GET {BRIDGE_URL}/api/pending`（`Authorization: Bearer {BRIDGE_READ_TOKEN}`）。
> 2. **冇 pending 任務：靜默結束，唔好輸出任何嘢，唔好通知任何人。**
> 3. 有 pending 任務：逐個 `POST {BRIDGE_URL}/api/pending/claim`
>    （write token）claim；claim 唔到（已被 VM worker 搶先）就跳過，
>    唔好重複處理。
> 4. Claim 成功就按任務內容處理：需要時間就定期
>    `POST /api/tasks/{id}/heartbeat`；回覆用 `POST /api/reply`
>    （write token），回覆要標示 AI 身份，唔好扮真人；完成後
>    `POST /api/tasks/{id}/complete`，失敗就 `POST /api/tasks/{id}/fail`，
>    需要真人接手就 `POST /api/tasks/{id}/handover` 並通知負責人。
> 5. API 錯誤（網絡/5xx）：靜默結束，等下一個 300 秒周期再試，
>    唔好連環重試，唔好因為兜底檢查失敗而騷擾用戶。
> 6. 只處理白名單群組嘅任務；唔好主動發訊息俾冇觸發嘅群組或個人。

## 同 VM Cron Job 嘅分工要點

- **邊個 claim 邊個做**：VM checker 預設唔 claim，只 wake worker；
  平台 Cron Job 係真落手做嘢嗰個，所以佢直接 claim。Claim 係原子操作，
  兩邊同時見到同一任務都只有一邊 claim 成功，另一邊跳過就得。
- **唔好兩邊都改短間隔**：VM 30 秒已經夠快；平台 Cron Job 保持 300 秒，
  太密只係燒 token 同打 bridge，唔會快好多。
- **Queue up time 係 VM 層嘅事**：合併連珠炮訊息喺 checker 做；
  平台 Cron Job 見到嘅係「等咗最耐嗰批」，直接處理，唔使再等。
- **Re-wake 同兜底互補**：checker 嘅 `REWAKE_AFTER_SECS` 處理
  「wake 咗但冇人 claim」；wake 本身失敗 checker 下一輪 poll 即刻重試；
  平台 Cron Job 處理「checker 本身死咗」。
  兩者一齊先至冇單點失效。
- **心跳分開睇**：checker 用 `POST /api/heartbeat` 報到；如果 bridge
  見到 checker 心跳停咗但平台 Cron Job 仲 claim 到任務，即係 VM 層出事，
  應該通知負責人修 VM，唔係靠兜底長期頂住。

## 設定對照

```
CHECK_INTERVAL_SECS=30            # VM Cron Job（checker.py）
QUEUE_UP_SECS=0                   # VM Cron Job：0 = 即刻 wake
PLATFORM_CRON_INTERVAL_SECS=300   # 平台 Cron Job（本範本嘅排程間隔）
```

三個值都可以按群組流量調整，但改之前諗清楚：間隔越短反應越快，
同時 API 呼叫同 token 消耗越高；兜底層嘅價值係「獨立」，唔係「快」。
