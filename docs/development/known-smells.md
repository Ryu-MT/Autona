# リファクタ候補リスト (Known Smells)

未解決の項目だけを現在形で書く。解消・却下した項目は消す（経緯は git 履歴。コミット d4311f81 の `.claude/known-smells.md` に S-01〜S-18 の全文がある）。ID は変えない。

- **優先度**: P1（高）> P2（中）> P3（低）
- **難易度**: D1（簡単・局所的）> D2（中程度）> D3（難・広範囲）
- **安全度**: S1（テスト可）> S2（手動確認必要）> S3（リスク高）

---

## S-03: God __init__ — Autona.Window [P2/D3/S3]

`Window.__init__` は SaveBlock で `_BuildUi()`（`src/Autona.py`、約 220 行）を包むだけ。ウィンドウの中身は共有ビュー `AutonaWebPanelHost` 1 枚で、ナビ・ヘッダー・フッター・全ページは React の AppShell が持つ。`_BuildUi` に残るのは、ロケール・テーマ・フォント・既定アイコンの用意、state のシード、ホストの組み立てと結線、保存したページの復元（`AutonaWindowState`）、`show()` → スピナー → `_StartWebServer` の起動順、各シングルトンの `UiMounted`。

**対策案**: 起動前のファイル準備（`out/`・`user_data/games`・`layout/logo.png` の種）とフォント・テーマの塊を `_PrepareFiles()` / `_LoadFonts()` 程度に分ける。優先度は低い。

**影響範囲**: `src/Autona.py` のみ。

**リスク**: 起動順（ホストの組み立て → 保存したページの復元 → `show()` → `core-shown` → スピナーとその上限 → `call_when_painted(_StartWebServer)`）は `tests/test_web_panel_host.py` が pin している。分割時はこの順を保つ。

---

## S-19: 使われていないステージストライクの解析 [P3/D1/S1]

ステージストライクの機能は削除済みだが、`StartGGDataProvider._parse_stage_strike()`（`src/TournamentDataProvider/StartGGDataProvider.py`）と、その下請けの 2 つの関数が残っている。結果の `stage_strike`・`ruleset`・`strikedBy`・`currPlayer` を読む箇所は `src/`・`web/src/`・`layout/` に無い。

**影響範囲**: `StartGGDataProvider.py` と `tests/test_startgg_parse.py`。

**リスク**: 結果は旧ルート `/get-match-<setId>` の応答にそのまま入る。旧ルートは凍結中なので、消すのは旧ルートを廃止する v2.0 と同時にする。
