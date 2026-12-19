# 貢獻指南

[English](CONTRIBUTING.md)

多謝你幫手改進 WhatsApp Muse Task Bridge。呢個項目由 MLDS 維護，
採用 Apache License 2.0。

## 開始之前

- Bug 同功能：如果改動唔係小修小補，先開 issue 或者喺現有 issue
  留言討論——尤其涉及白名單／觸發關卡、token scope、webhook 驗證、
  任務生命週期、保留期，或者 [docs/adapter-development.zh-HK.md](docs/adapter-development.zh-HK.md)
  入面嘅非目標（任意發送、群發、隱蔽監察、adapter 自建更新渠道）。
- 保安漏洞：只用私人途徑報告，見 [SECURITY.zh-HK.md](SECURITY.zh-HK.md)。
- 文件貢獻（英文同繁體中文香港）歡迎；兩份 README 內容要保持
  實質同步。

## Developer Certificate of Origin (DCO)

貢獻以 Apache License 2.0 接受，要有
[Developer Certificate of Origin](https://developercertificate.org/)
sign-off。Sign-off 即係你證明你有權以本項目授權提交呢份貢獻。

每個 commit 都要加 sign-off 行：

```text
Signed-off-by: Your Name <your-email@example.com>
```

用 `git commit -s` 可以自動加。用真名同一個你控制嘅電郵。
冇 sign-off 嘅 pull request 會被要求 amend 補返。

## 開發同測試

- 提交之前跑 unit tests：

  ```sh
  PYTHONPATH=src python -m unittest discover
  ```

- 新行為要有 tests；修 bug 喺可行情況下要有 regression test。
  保安相關路徑要有明確 tests：白名單拒絕、非觸發拒絕、壞 HMAC
  拒絕、scope 執行（`read` 唔可以回覆、`write` 唔可以管理）、
  claim 獨佔、heartbeat lease 續期、逾時接手。
- Tests 必須離線、用合成資料跑：唔好用真 WhatsApp 號碼、群組、
  gateway session，唔好向 WhatsApp／Meta／Muse 發網絡呼叫。
- 如果改咗 Compose／部署檔案，要驗證：

  ```sh
  docker compose config
  ```

- 如果改咗 API，喺同一個 pull request 更新
  [docs/api.zh-HK.md](docs/api.zh-HK.md)。如果加咗 dependency，
  喺同一個 pull request 更新 [NOTICE](NOTICE) 嘅授權／署名。

## 永遠唔好 commit 私人資料或 secret

唔好喺 code、tests、fixtures、文件、issues 或 pull requests 入面
commit：

- Token、API key、HMAC secret、密碼、`.env` 檔案。
- Gateway／WhatsApp session 資料或 QR 配對材料。
- 真電話號碼、群組 ID、訊息內容、附件，或者含呢啲嘢嘅截圖。
- 群員、客戶或同事嘅個人資料。

用明顯係合成嘅例子。CI 會跑 secret scan，但唔可能捉晒所有嘢——
如果你 commit 咗 secret，立即 rotate 佢並通知維護者；改寫歷史
本身唔會令已洩漏嘅 secret 變返安全。

## Pull request 清單

- [ ] Commits 已 sign-off（`git commit -s`）。
- [ ] Tests 通過（`PYTHONPATH=src python -m unittest discover`）；
      新行為有覆蓋。
- [ ] 如改咗部署檔案，Compose 驗證通過。
- [ ] 如行為／API／設定有變，文件已更新。
- [ ] 如加咗 dependency，NOTICE 已更新。
- [ ] Diff 入面冇 secret 或私人資料。
- [ ] 保安預設冇被削弱（loopback bind、分 scope token、webhook
      HMAC 必須驗證、白名單加觸發）——或者改動已喺 pull request
      入面明確交代理由，俾維護者審查。

## 行為準則

直接、友善、假設對方出於善意，討論保持技術性。騷擾、歧視同
人身攻擊唔會被容忍；維護者可以移除違規內容同貢獻者。
