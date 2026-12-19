# 數值來源、累積定義與客戶安裝驗收

適用版本：0.2.2。原生取值已驗證於 OpenClaw 2026.12.3／Node 24.22.3。以下範例全為合成資料，不是某位客戶的真實對話。

## 先釐清「累積 Context」

頁尾不是「這一則回答花掉多少 Token」，也不是帳單的累計消耗。Context 指官方 runtime 記錄的最新 request 上下文佔用；官方計算也納入該快照的 completion 與 retained reasoning。系統指令、已保留的歷史與工具內容都會影響它，不能只看使用者新傳的一句話或助理回覆長度。

本工具的「累積」明確定義為：**同一個 session／reset／已完成壓縮區段內，工具實際觀測到的可信 Context 最大值**。這是 observed high-water，不是所有 API 請求 Token 相加，也不是從帳號建立起的 lifetime 總量。

    同區段：cumulative = max(previousTrustedCumulative, currentVerifiedContext)
    新區段：cumulative = currentVerifiedContext
    本次數值未知：顯示 unknown，不用舊值冒充本次測量

例：同區段觀測 81K → 95K → 90K → 95K，頁尾為 81K → 95K → 95K → 95K；不是 361K。已完成壓縮之後觀測到 40K，該新區段從 40K 開始，不延用前區段的 95K。壓縮會釋放上下文，但不會刪掉 Transcript 計量視窗的歷史紀錄。

新 sessionId、resetSeq、compactionCount 或 lastCompactionSeq 任一改變，即不沿用前區段最大值。沒有可信 session 身分或壓縮數時，不更新累積 history。重新安裝到另一台機器、history 被清除、或首次安裝時，只能從首次成功觀測開始，不會憑空回補未曾觀測的峰值。此工具不是持續執行的 tokenizer，無法保證捕捉兩次執行之間所有暫時峰值。

## A. 身分與取值入口：不能選錯對話

安裝在 **實際 Gateway 所在主機**，先確認 openclaw、python3 與相容 Node 可用。預設使用明確 --session-key，不猜 latest。從當次 session_status／原生狀態取得完整 session key；不要拿 UI 顯示名稱代替 key。

helper 以 subprocess 呼叫官方唯讀介面：

    openclaw gateway call sessions.describe --params '{"key":"agent:main:discord:channel:123","includeDerivedTitles":false,"includeLastMessage":false}' --json --timeout 10000

只綁定回應 session.key、sessionId、agentId、updatedAt。此例的 key 必須換成受驗收對話。呼叫結果本身不是「已完成安裝驗收」，也不要把其中任何 totalTokens 不經下述契約就當 Context。

接著由 scripts/session_transcript_stats.mjs 載入**同一安裝 OpenClaw 的公開 export** openclaw/plugin-sdk/sqlite-runtime，呼叫 withFreshOpenClawAgentDatabaseReadOnly。原生 SDK 維持 schema、owner、integrity、quarantine 與唯讀 snapshot 檢查，scope 必須與剛取得的 agent/key/id/updatedAt 相符。不要由人或 AI 猜 DB 路徑、匯出訊息、直寫 SQLite、匯入 private hashed bundle、修掉安全拒絕或換資料源繞過它。

## B. 📝 Transcript 的來源與算法

原生 adapter 在唯讀 SDK 內使用：
- session_nodes 綁定目前 generation；session_windows 證實該 session 存在。
- transcript_event_identities 的完整索引，取得最新 resetSeq 與已完成 compaction 邊界；索引數必須涵蓋全部 event，否則拒絕計量。
- hot transcript_events 的 event_utf8_bytes；缺此值時由 SQLite octet_length(event_json) 在本機計算 bytes，不匯出正文。
- cold archive 若無 reset，使用已驗證的 session_transcript_cold_archives.raw_bytes／event_count；存在 reset 而無法可靠切片時回 unavailable，不 hydrate 整份檔案。

hot 計量範圍：最新 reset marker（含）到目前 generation 尾端；若從未 reset，從 generation 開始。計算為 SUM(event UTF-8 bytes) + max(eventCount - 1, 0)，即記錄間分隔符的 JSONL-equivalent bytes。不是 .sqlite 主檔／WAL 大小、壓縮檔大小、記憶體、字元數或 Token。

    displayed MB = round(sizeBytes / 1048576, 2)

介面沿用 MB 標籤，換算實際是 1024² bytes（MiB）。level 用未四捨五入的 sizeBytes 判定：<2 MiB 輕微；2–<6 中度；6–<12 擁擠；>=12 極限。35.91 MB 只是某一次採樣值，之後訊息與工具紀錄增加，正常會變大。Reset 會重開計量視窗，即使 sessionId 未變；compact 不會把它歸零。

驗收 JSON 欄位：sizeBytes、sizeMb、level、transcriptSource=openclaw-public-sdk-readonly、transcriptSemantics=reset-window-jsonl-bytes、transcriptStorage、transcriptEvents、resetSeq、lastCompactionSeq。單看畫面上的 MB，不能反推唯一的精確 bytes。

## C. 📊 Context 分子與分母分別從哪裡取

### 分子的原生可信樣本

原生 adapter 讀取選定 session_nodes.entry_json 的版本化 metadata：totalTokens、totalTokensFresh、totalTokensVersion，以及 modelProvider、model、agentHarnessId、override 與 pending-switch 欄位。

OpenClaw 2026.12.3 的官方 resolveFreshSessionTotalTokens 契約要求 totalTokensFresh === true 與 totalTokensVersion === 2；adapter 再檢查非負安全整數及 provider/model/harness 身分一致。合法新 reset 的原生空快照 0 有專用判定，不把缺值當 0。v1、未知版本、stale 或身分不符不會成為可信原生 Context。

**欄位名稱相同不代表語意相同：**這是官方版本化的 session current-context metadata，不是 message.usage.totalTokens、帳單統計、某則 outputTokens 或一次請求的 input+output 直接相加。每次 API prompt 可能包含重複歷史，將多次請求 usage 相加會嚴重重複計算。

原生樣本可用且與即時 status 身分相符時優先使用，tokenSource=native-current-context。若原生 Context 未知／不新鮮，可用本次新取得的 session_status Context 樣本，tokenSource=runtime-status；該數值可能已四捨五入，官方 status 在原生快照缺失時也可能使用 transcript estimate，不能把 runtime-status 一律稱為精確 native v2。不能傳一份很久以前的 status 檔冒充 fresh；工具目前只能核對 status 身分／內容，取得時間的新鮮性由呼叫端保證。CLI 明確數值亦只能傳已驗證 runtime 量，不可猜測。

### 分母的有效容量

原生容量來自 contextTokens，且 contextTokensSource 必須是 runtime 或 resolved-v1，provider/model/harness 一致。resolved-v1 是**容量來源**標籤，不是前述 totalTokensVersion=2 的計數版本，兩者不可混淆。

新鮮 status 的 Context: used/limit 亦可提供分母；若 status 與原生容量衝突，保留 status 容量並輸出警告，不把衝突隱藏成「正常」。原生確認的合法容量變化寫入 contextLimitChange 稽核，不發誤導警告。容量可能依模型／runtime／設定改變；不要硬寫 272K、500K 或 1M，也不要把模型宣傳最大容量直接當此 session 的有效容量。

### 累積儲存與顯示

預設 history 為 ~/.openclaw/session-token-monitor/history.json，按 exact session key 保存；權限 0600、原子替換。currentContextTokens／observedContextTokens 是本次樣本；cumulativeContextTokens 是同區段的 max；contextTokens 是本次頁尾實際顯示值。預設頁尾使用累積值，分子與分母 >=1000 時以 /1000 四捨五入成整數 K；精確整數留在 JSON。

--no-history 是診斷模式：不讀寫累積 history，顯示「本輪 Context」，不能拿它當正式的「累積 Context」安裝成果。不要拿 API usage 或一輪回覆長度去填 history，也不要把 history 當成可重建完整歷史峰值的資料源。

## D. 🧹 對話壓縮次數

原生優先：選定 session metadata 的非負整數 compactionCount（含合法 0），compactionSource=native-session-entry。若缺此值，完整且驗證過的 event identity 索引才能以 reset 之後 event_type=compaction 計數，來源 verified-transcript-events。它是已持久化完成的壓縮事件，不是「快要壓縮」、背景工作數或人工猜測。

非原生模式可由當次 status 的 Compactions 或可信 entry 明示提供；缺值就是 unknown。官方文字 status 可能略去 0，不可因為沒看到那一行便自行填 0。驗收時要分清 JSON 的 compactions、compactionSource；正式 helper 會優先使用原生快照。

## E. 客戶安裝：檔案裝好與數值正確是兩道驗收

### 檔案與 hook

從同一 release 取得原始碼與 .skill；驗證 SHA256SUMS。原始碼安裝：

    python3 install.py --workspace /path/to/workspace
    python3 install.py --workspace /path/to/workspace --check

需要 INSTALL_OK 與 VERIFY_OK；--check 驗證已裝檔案／hook 是否相符，不代表 native SDK、登入／權限或數值已驗證。安裝器不會幫你安裝 Node/OpenClaw、不會改模型容量，也不是每輪自動執行的 middleware。模型需讀到最新 skill 與 AGENTS.md hook；必要時開新 session 刷新，不自動重啟 Gateway。

.skill 是 zip：解壓後 session-token-monitor/ 放到 workspace/skills/，再執行 scripts/install_agent_hook.py。必須包含 .mjs adapter，不能只複製 Python。保留無關 AGENTS.md 規則，更新失敗可還原先前備份。

### 原生統計／身分

請 agent 對**要驗收的那個 session**執行 session_status，將同一輪的狀態傳給 helper。可用私有 --status-file；沒有檔案時，改用 --status-text，只傳本次回應中確實存在的 Session、Model、Runtime、Context、Compactions 行，不傳登入、帳號、路由細節或憑證。這是 agent 工具，沒有 openclaw session_status 這個 CLI 指令。只做原生來源診斷時，才可省略狀態輸入。

若官方顯示 `76k/?`，保留已知用量；當原生用量缺失、區段邊界可信且此區段沒有更高樣本時，頁尾為 `76K / unknown`，若有同模型可信容量則顯示該容量。`?/272k` 只有容量，不補舊用量。若讀取期間壓縮次數改變，丟棄舊卡片的數值，不把它寫入新區段。

    python3 skills/session-token-monitor/scripts/session_footer.py --session-key 'agent:main:discord:channel:123' --status-file /private/fresh-status.json --strict --json --no-history

對照 JSON：exact sessionKey；metadataSource=gateway-sessions.describe；transcriptSource/semantics 正確；sizeBytes 非負；compactions 與 compactionSource 有依據；tokenSource=native-current-context（或明確說明為何使用本次 runtime-status）；contextLimit 與當次 status 一致；warnings 空。未知或 unavailable 時不能宣稱已驗收，先回報具體拒絕；--strict 只強制 transcript 可計量，不自動保證 Context／compactions 都已知。

### 累積驗收

不要用 --no-history。對相同 session 的兩次 fresh 樣本共用同一個**驗收用**history 檔，避免碰客戶既有正式 history：

    python3 skills/session-token-monitor/scripts/session_footer.py --session-key 'agent:main:discord:channel:123' --status-file /private/fresh-status.json --strict --json --history-json /private/acceptance-history.json

下一次先重新取得 status、再執行同一命令。若無 boundary 改變，cumulativeContextTokens 應為兩次可信樣本的 max，不是 sum；反覆測同一樣本不能讓累積值越加越大。測試後正式使用預設 history，首次值從正式首次觀測開始。不要為驗收硬塞假值進真實 session、故意清空其 history 或強迫客戶 reset/compact；反向與邊界情境由 repository synthetic tests 驗證。

相容主機的本機驗收通過，不等於所有 OS、remote Gateway 或未驗證 launcher 都可用。公開 SDK 缺失、schema/owner/integrity/quarantine 拒絕，須停在具體 blocker，不改 host/socket、不停用 guards，不把 legacy 模式當繞法。

## F. Legacy 是明確選擇，不是自動救援

--sessions-json 顯式讀舊 index 時，只對 regular .jsonl 做 stat；symlink、DB、資料夾不接受。其 transcriptSemantics=file-bytes，並非原生可證實的 reset-window 語意：只能保證該檔 bytes，不能保證舊檔沒有保留 reset 前紀錄。需要新鮮 status／明示 compactions；缺少就 unknown。文件與驗收紀錄必須註明 legacy，不可對外假稱原生完整保證。

## G. 機器可重跑的反例與維護界線

    python3 -m unittest discover -s tests -p 'test_*.py' -v
    node --test tests/session_transcript_stats.test.mjs
    python3 scripts/build_skill_archive.py --check

測試應驗證：重複樣本不相加、較低樣本保留區段 max、壓縮／reset 開新區段、stale/未知版本不當 native Context、未知不補零、MB/K 換算與分級、wrong session／model／runtime 拒絕、兩份 Python／JS 一致、archive 與 source 一致。真實 status、history、audit、session IDs、客戶對話／憑證留在受保護本機，不能上 GitHub 或打包進 skill。

維護者可參考安裝版本的官方 docs/concepts/context.md、docs/reference/token-use.md 的 current context／provider usage 區分，以及官方 resolveFreshSessionTotalTokens 實作確認語意；runtime 升版須重新驗證契約，不能只因 skill 曾經通過就信任新版本。History 原子寫入不是跨程序鎖；同一 session 同時執行多個 writer 可能遺失較高樣本，應每個 session 單一 writer、不要把它當長期自治服務。若環境真有並行需求，須另外測試／處理，而非宣稱已支援。
