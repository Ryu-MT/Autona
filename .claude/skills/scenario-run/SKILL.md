---
name: scenario-run
description: リリース前に、隔離したヘッドレスの Autona を起動し、業務の通しシナリオ（docs/qa/scenarios/）を内蔵ブラウザで配信オペレーターとして実行するときに使う。web の build → 隔離ヘッドレスの起動 → シナリオの更新 → 実行 → 後片付け → 報告
---

シナリオの書式・役割の分担・データの正本は [docs/qa/scenarios/README.md](../../../docs/qa/scenarios/README.md)。ここは実行の手順だけを書く。

引数でシナリオ id（`startgg-stream-ops` / `hivee-stream-ops` / `hivee-stub-ops`）を受けたらそれだけ、無ければ全シナリオを対象にする。シナリオごとに隔離ヘッドレスを起動し直す。

**開発者の `user_data/` `out/` と起動中の Autona には触れない**（[.claude/orchestration.md](../../orchestration.md) の「動作確認の分担」）。起動するのは隔離ヘッドレスだけで、デスクトップ版・exe は起動しない。

## 1. シナリオを更新する

README の「更新の流れ」に従う。各シナリオの `baseline` から `main` までにマージされた PR を集め（`git log --first-parent --format='%h %s' <baseline>..main`）、`routes` / `tags` と変更ファイルを突き合わせて、影響のある手順と期待結果を書き直す。期待結果は完了条件・仕様から作り、画面を見て合わせない。全シナリオの `baseline` を今の短縮 SHA に進める。シナリオの更新は実行より前に PR にして、期待結果を変えた行をオーナーが確認する。

## 2. 準備

1. Web UI を build する（成果物 `web/build/` をヘッドレスが読む）。
   ```bash
   cd web && npm run build
   ```
2. 隔離ヘッドレスを起動する。`web/e2e/headless_server.py` は tmp の作業ディレクトリ・空きポート・専用の `AUTONA_INSTANCE_TAG` で立ち上がり、stdout に `AUTONA_E2E_READY {"url","pid","dir"}` を 1 行出す。stdin が閉じても止まるので、`tail -f` で stdin を開いたままにする（`stop` を書くと止まる）。
   ```bash
   S=<scratchpad のフルパス>/scenario            # 空のディレクトリ
   mkdir -p "$S" && : > "$S/in"
   cd <プロジェクトルート>
   tail -f "$S/in" | python web/e2e/headless_server.py --game ssbu > "$S/out.log" 2>&1   # run_in_background で実行
   ```
   `--game <codename>` は開発者の `user_data/games/<codename>` を読み取り専用で繋ぐ（隔離ディレクトリのゲームは空で、ゲームの自動選択とキャラが確かめられないため）。**開発者の `user_data/games/ssbu` が入っていること**。`$S/out.log` に `AUTONA_E2E_READY` が出るのを待つ（`AUTONA_E2E_FAILED` なら理由を読んで報告して止める）。`url` を以降 `{url}` と呼ぶ。`dir` が隔離の作業ディレクトリ（`out/`・`logs/` がある）。起動した `tail` と python の PID を控える。
3. 内蔵ブラウザをつなぐ。`mcp__Claude_Browser__*` のタブ一覧で接続を確かめ、新しいタブで `{url}/web/app/setup` を開く。ページが出るまで待つ。ページは `{url}/web/app/<名前>`（`setup` / `scoreboard` / `top8` / `stats` / `result` / `playerBrowser` など。名前は `web/src/AppShell/navSections.json`）。`{url}/web` は旧来の Web スコアボードで、AppShell ではない。
   内蔵ブラウザのペインが画面に出ていない（`tabs_context` が hidden と言う。セッションがウィンドウに表示されていないと `show_pane` でも出せない）と、前面のタブも背面扱いになり、オーバーレイの描画が十数秒遅れる。反映の速さは描画ではなく、オーバーレイの `window.tshSocket` に `program_state_update` が届いた時刻で確かめる。
4. `{dir}/logs/` のログを、実行中いつでも読めるようにしておく（「3. 実行する」の異常の記録に使う）。
5. Hivee のスタブ（`hivee-stub-ops` だけ）。`web/e2e/hivee_stub.py` は 127.0.0.1 の空きポートで Hivee 公開 API v1 の形の架空のイベントを出し、stdout に `HIVEE_STUB_READY {"url","event","phase","shape"}` を 1 行出す（形は既定の top8。`--shape full` で別の形）。ヘッドレスと同じく `tail -f` で stdin を開いたままにする（stdin が閉じても止まる）。
   ```bash
   : > "$S/stub_in"
   tail -f "$S/stub_in" | python web/e2e/hivee_stub.py > "$S/stub.log" 2>&1   # run_in_background で実行
   ```
   `$S/stub.log` に `HIVEE_STUB_READY` が出るのを待ち、`url` を `{stub}`、`event` を `{event}` とする。起動した `tail` と python の PID を控える。時期の切り替えは `echo "phase during" >> "$S/stub_in"`（`HIVEE_STUB_PHASE` が返る）、スコアの入力は `echo "score L2-2 2 1" >> "$S/stub_in"`（`HIVEE_STUB_SCORE`。誤りは `HIVEE_STUB_ERROR`）。`curl -s -X POST {stub}/_stub/phase -d '{"phase":"after"}'` でも切り替えられる。今の時期・入力したスコア・パスごとのリクエスト数は `{stub}/_stub/state` で読める。

## 3. 実行する

シナリオの手順を上から順に進める。

- 1 手順ごとに、操作 → 期待結果の確認の順で進める。期待結果と違ったら、その手順を「失敗」として画面の状態を記録し、続けられるなら次へ進む（後の手順が前提を失うなら、そこで止める）
- 画面の確認は文字で行う（`get_page_text` / `find` / `read_page` / `javascript_tool` で `main` や `[role=dialog]` の innerText を読む）。スクリーンショットは記録用と失敗時にだけ撮る
- 操作は画面の目的で行い、ボタンは文言ではなく役割（role・aria-label）と近くの見出しで探す。ダイアログは `[role=dialog]` / `[role=alertdialog]` に出る。クリック後は必ずダイアログの有無を見る
- 大会の読み込みは数秒〜数十秒かかる。状態の文言（Loading… → loaded）が変わるまで待つ。start.gg は 80 回/分、Hivee は 60 回/分の上限があるので、読み直しを繰り返さない
- 画面の言語は日本語。文言に依存せず目的で確かめる。入力欄の値は innerText に出ないので、JS で `input.labels[0].innerText` と `value` を読む
- 選手名の集合の突き合わせ（出場者・TOP 8 の 8 名など）は、名前を報告に出さず、並べた名前のハッシュ（djb2 を JS と Python で同じに実装）で比べる。一致・不一致だけを書く
- オーバーレイのタブは `tabs_select` で**前面に出してから読む**。背面のタブは requestAnimationFrame が止まり、選手名・スコアが空のままになる
- 役が「視聴者」の手順は、オーバーレイを別タブで開いて文字（`javascript_tool` で DOM の innerText）で読む。または `{dir}/out/program_state.json` などを読む。オーバーレイの見た目（配置・フォント）は確かめない（オーナーの確認）
- ヘッドレスでは出来ないこと（ネイティブのダイアログ、画像のクリップボードコピー、サムネイル・結果画像の作成）は「デスクトップのみ（オーナー確認）」とシナリオに書いてある。押さない
- X への投稿は押さない。投稿画面が開くところまでで止める（ヘッドレスでは開かない）
- 期待結果に無い異常も記録する: 画面のエラー表示・表示崩れ・極端に遅い応答・ブラウザのコンソールのエラー・`{dir}/logs/` の ERROR 行。手順の合否とは別に、出た手順の番号と一緒に残す
- シナリオの手順そのものが画面と合わない（導線が変わった等）ときは、実行を止めずに「シナリオの不備」として記録し、報告後に 1 へ戻して直す
- Hivee のシナリオは、実行の最初に公開 API（`/events/{id}`・`/entrants`・`/matches`・`/stations`・`/stream-queue`）を 1 回ずつ GET して控え、期待結果はその控えと突き合わせる。時期（開催前・開催中・開催後）で確かめられない手順は「対象外（時期）」とする

## 4. 後片付け

起動したプロセスだけを止める。

```bash
echo stop >> "$S/in"        # ヘッドレスが止まり（Windows は Ctrl+Break、ほかは SIGTERM）、作業ディレクトリを消す
```

`$S/out.log` に `AUTONA_E2E_STOPPED {"exit": 0, "killed": false}` が出るのを待つ。出なければ控えた python の PID だけを止める。その後、控えた `tail` の PID を止める。Hivee のスタブを起動したなら `echo stop >> "$S/stub_in"` を書き、`$S/stub.log` に `HIVEE_STUB_STOPPED {}` が出るのを待つ（出なければ控えたスタブの python の PID だけを止める）。その後、スタブ用に控えた `tail` の PID を止める。内蔵ブラウザのタブを閉じる。ほかの Autona・Node・Python のプロセスには触れない。

## 5. 報告する

日本語で次をまとめる。

- 対象のコミットとシナリオの `baseline`、実行した日時、Hivee のシナリオは時期の区分と控えた API の要約（件数）
- 手順ごとの合否の表（`#` / 合否 / 実際の結果。時期で対象外のものは「対象外」）
- 失敗と異常ごとに、再現手順・期待結果・実際の結果・スクリーンショット（失敗時のみ）・該当するログ行
- シナリオの不備と、新しいシナリオの候補

失敗は不具合として個別に直すか、オーナーの判断が要るものは論点として挙げる。全手順が合格（対象外を除く）なら、リリース前の受け入れ確認は通ったとする。失敗を直したら、修正を main にマージ → 影響するシナリオ（`routes` / `tags` で判定）を実行し直す。
