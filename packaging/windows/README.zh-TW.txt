AI Hub 0.4.1 Windows x64 測試版（本機網頁介面）

1. 將整個 ZIP 解壓縮到新資料夾，不要覆蓋舊版 AIHub.exe。
2. 雙擊 Start-AIHub.cmd。看到「AI Hub running」後，在瀏覽器開啟 http://127.0.0.1:8765/。
3. 保留命令視窗，使用完畢後按 Ctrl+C 停止。不要在同一個資料夾同時開兩個實例。
4. 若 8765 已被占用，在命令提示字元輸入 set AIHUB_PORT=8766，再執行 Start-AIHub.cmd。

本包含 Node.js，不需另外安裝，不需管理員權限。
本機示範不會呼叫模型，畫面上的點數不是真實 API 用量。
若要使用本機模型，先啟動 Ollama、在 Ollama 安裝模型，再到 AI Hub 按「連線 Ollama」並選模型。本包不附 Ollama 或模型；推論只傳本對話的相關文字，不傳附件。
對話與任務存在 data/workspace-state.json，Skill 存在 .aihub/skills/。程式關閉後可自行備份這兩處。JSON 是本機明文，不要把它一併上傳或公開分享。

仍未完成：舊版資料匯入、Codex/Gemini 等真正雲端模型接入、真實多模型協作、Ollama 附件推論。
尚未實機驗證：Windows 啟動器、真實 Ollama 模型推論、Google Drive OAuth。測試包未配置 Google Drive OAuth。
Node.js 授權條款：runtime/Node-LICENSE.txt。
