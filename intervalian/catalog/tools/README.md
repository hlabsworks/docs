# Intervalian カタログ lint

`intervalian/catalog/v1/`(index.json + entries/*.json)をアプリが読めるかどうかを、公開前に機械的に確認するツール。
1.0.25 以前のアプリは index の 1 件が不正だと index 全体を読み込めず、1.0.26 以降はその 1 件が一覧から消える。公開前に必ず実行すること(公開の流れは下の「公開の流れ」を参照)。

標準ライブラリのみの Python 3(3.9 以上)。外部依存・ネットワークアクセスなし。

## 実行方法

リポジトリのルートで:

```sh
python3 -B intervalian/catalog/tools/lint_catalog.py            # 既定は intervalian/catalog/v1
python3 -B intervalian/catalog/tools/lint_catalog.py --root path/to/v1
python3 -B -m unittest discover -s intervalian/catalog/tools -p 'test_*.py' -v
```

終了コード 0 = エラーなし(WARN は出ることがある)、1 = エラーあり。出力は `ERROR <ファイル>: [ルール名] 内容` / `WARN ...` と末尾の集計1行。
同じ検査が GitHub Actions(`.github/workflows/pages.yml`)でも走る。push の前にローカルで先に実行しておくと、lint 失敗でデプロイが止まる事態を避けられる。

## 検査内容

アプリのコードが正(ルール名は出力の `[ ]` 内)。

ERROR(ビルド失敗):

- index.json: UTF-8 の正しい JSON・重複キーなし。`catalogVersion` = 1、`updatedAt` が日時として解釈可能(`index-field`, `catalog-version`, `json`, `utf8`)
- index の各エントリ: アプリの `CatalogEntry.fromJson` と同じ必須項目と型。title / description は `en` 必須、`language` が `ja` なら `ja` も必須(`index-field`, `locale-text`)
- id の重複なし(`duplicate-id`)
- `category`(`hiit` / `strength` / `cardio` / `stretch` / `study` / `life` / `sports` / `music` / `health`。アプリの `CatalogCategory` と同じ): **必須**(2026-12-30 から)。`level`(`beginner` / `intermediate` / `advanced`)も**必須**。無いエントリは、アプリが分類や難易度で絞り込んでいる間、一覧から消える。routine の中の menu には、ふつう routine と同じ値を付ける(routine 自身が当たると、たたんだまま出る。中の menu だけが当たると、開いた形で出る)。どちらも、この値のどれかであること(`index-category`, `index-level`)。アプリの `CatalogEntry.fromJson` は未知のキーを無視するので、古いアプリには影響しない
- 翻訳版(`translationOf` あり)と元エントリの `category` / `level` が一致すること(`translation-metadata`)
- `entryPath`: 相対パス、`..`・スキーム・`//`・`%` 等を含まない、`entries/` 配下の実在ファイル(大文字小文字も一致)(`entry-path`)
- routine: `menuEntryIds` が実在する menu の id だけを指し、`menuCount` と件数が一致(`menu-entry-ids`, `routine-refs-menus`, `menu-count`)
- サイズ: index は公開される形(字下げ・改行なし)で 512 KiB、各 entry はファイルそのもので 256 KiB を超えない(75% 超は WARN)(`size-limit`)。理由は下の「index.json のサイズ」
- entry ファイル: `schemaVersion` が整数で index の `minSchemaVersion` 以下(`schema-version`)。menu / routine / segment の必須項目と型はアプリの `BackupDocumentParser` と同じ(`menu-field`, `segment-field`, `routine-field`, `routine-items`)
- segment: id が menu 内で一意、`orderIndex` が 0 からの連番、`durationSeconds` が正の整数、`type` が 1(work)か 2(rest)(`segment-id`, `order-index`, `duration`, `segment-type`)
- 図解: work の `illustrationId` が `known-pose-ids.txt` に存在(キー欠落は ERROR、`"illustrationId": null` を明示した work は図なしとして許可)、rest には付けない(`illustration-id`, `illustration-on-rest`)
- id の一意性: segment / menu / routine / routine item の id がカタログ全体で重複しない(`translationOf` で結ばれた翻訳版どうしは同じ id を共有してよい)(`duplicate-*-id`)
- 全言語化(2026-12-19): index エントリの `languages`(宣言するロケールの配列。既知のロケールだけ、重複なし、各ロケールの `title` が必須。翻訳版と元エントリで同じ配列)(`languages`, `translation-metadata`)。entry 文書の menu / segment / routine の `names`、menu の `descriptions`(注意書きを含まない本文)と `caution` は `{ロケール: 文}` の形で、空文字・未知のロケール・100 文字超の名前は不可(`locale-map`)。`caution` を付けるなら `descriptions` も必須(新しいアプリは `descriptions` + `caution` を組み立てて表示するので、注意書き入りの `description` に足すと二重になる)(`caution-without-descriptions`)。index が `languages` を宣言しているエントリでは、routine・全 menu・全 segment の `names` と、`caution` を持つ menu の `caution` が宣言した全ロケールを持つこと(`names-locale`)。segment の `ttsLang` は `en` / `en-GB` のような言語タグ(`tts-lang`)。文字列の `name` / `description` は旧アプリ向けにそのまま残す(`minSchemaVersion` は上げない)
- 2026-12-25 時点で全 190 エントリが `languages` 18 ロケールと 18 ロケールの `title`、全 menu / segment / routine が 18 ロケールの `names`、全 menu が `descriptions`(ja / en のみ。説明文の 18 言語化は未実施)を持つ。
- `estimatedSeconds`: アプリの所要時間計算(準備 + sets × segment 合計 + (sets-1) × セット間休憩 + クールダウン、routine は各 item の `setsOverride ?? sets` で合算)と一致。routine は構成 menu エントリの合計とも一致(`estimated-seconds`)
- `estimatedKcalMin` / `estimatedKcalMax`(任意。index エントリと menu オブジェクトの両方): 片方だけ、整数でない、`min <= 0`、`min > max`、`max > 100000` のどれかなら ERROR(`kcal-range`。アプリの `CatalogEntry.fromJson` / `BackupDocumentParser.parseMenu` / `KcalEstimate.tryFrom` は条件を満たさないペアを黙って無視するので、書いたつもりで表示されない事故を防ぐ)。menu エントリの index のペアは文書の menu のペアと一致、routine エントリの index のペアは各 item の menu のペアの合計(`setsOverride` があれば `setsOverride / sets` 倍し、四捨五入・下限 1。アプリの `KcalEstimate.scaled` と同じ)と一致し、ペアを持たない menu は 0 として数え、ペアを持つ menu が 1 つもなければ routine にも付けない(`kcal-mismatch`)。翻訳版は元エントリと同じペア(`translation-metadata`)
- `exerciseType`(任意。entry 文書の `menu` / `routine` / `menus[]` の各要素): キーがあるのに 0〜8 の整数でなければ ERROR(`exercise-type`。文字列・真偽値・`5.0`・`null` も不可)。0〜8 のどれでもない値は、アプリが黙って「決まっていない」として扱うので、書き間違いを公開前に見つける。翻訳版の文書の値は元エントリの文書と同じにする(menu は `menu`、routine は `routine` の値。片方にだけあるのも ERROR)(`translation-metadata`)。値の意味と書き方は下の「運動の種類」
- routine 内の menu が単体エントリと同内容(name・id・日時以外。`names` / `descriptions` / `caution` / `ttsLang` / `exerciseType` も比較する)(`inline-menu-mismatch`, `routine-menu-mismatch`)。item を順に `menuEntryIds` と突き合わせる。第 3 弾(2026-12-18)からは、単体エントリではない menu(メニュー間の休憩や最後の長休憩。休憩 1 セグメントだけの小メニュー)を routine 文書に埋め込んでよく、同じ埋め込み menu を複数の item から参照してもよい。そうした menu は `menuEntryIds` に載せず、lint は `inline-only-menu` の WARN を出すだけ。ただし、埋め込み専用 menu に work セグメントがあれば ERROR(`inline-only-menu`。運動の中身を持つ menu は単体エントリにする)。埋め込み menu がどれかの単体エントリと同内容なら `menuEntryIds` に載せるべきなので ERROR(`routine-menu-mismatch`)。`estimatedSeconds` の突き合わせ(`estimated-seconds`)には埋め込み専用 menu の時間も含める

WARN(ビルドは失敗しない):

- 日本語エントリの work segment の `description` が 40 文字超(実行画面で 2 行に収まらず切れる)(`ja-description-length`)
- menu / segment の `name` と `names`(全ロケール)、segment の `description`(work と rest の両方)に矢印(U+2190〜U+21FF の → ← ⇒ など)がある(`arrow-in-name`。routine 文書に埋め込んだ menu も含む。アプリは名前を読み上げ、設定でオンにするとステップの説明文も読み上げる。日本語の音声は「→」を「やじるし」と読む。routine 自体の名前、menu の説明文と注意書き、index の title と説明文は読み上げないので対象外)
- title の「N分 / N min」が `estimatedSeconds` の四捨五入(0.5 は切り上げ)と一致しない(`title-minutes`。題名に数字が複数あれば最後のものを見る。「3分×6ラウンド」のように × が続く数字はラウンド長なので見ない。単位は 分 / 分钟 / 分鐘 / min / นาที / မိနစ် を読む)
- `estimatedKcalMin` / `estimatedKcalMax` を持つエントリの `category` が `hiit` / `strength` / `cardio` / `stretch` / `sports` 以外(`kcal-category`)
- エントリの `description` / `descriptions`(index と文書の両方)に `kcal` や `消費カロリー` が残っている(`kcal-in-text`。数値は専用の 2 項目だけに置く)
- 文書に `exerciseType` が無く、アプリが index からも運動の種類を決められない(`exercise-type-undecided`。文書に `exerciseType` を書けば消える。決め方は下の「運動の種類」)。lint では WARN だが、実カタログに 1 件でも残っているとテスト(`test_every_entry_has_an_exercise_type`)が失敗し、公開も止まる
- 既存エントリにないタグ(`tag-vocabulary`。語彙は `cardio` `hiit` `strength` `mobility` `cycling` `study` `life` `sports` `music` `health`。`life` は片付け・目の休憩・呼吸など運動でも学習でもないメニュー用に 2026-12-17 に、`sports` `music` `health` は第 3 弾のカテゴリに合わせて 2026-12-18 に追加)
- 単体エントリではない埋め込み menu(`inline-only-menu`、上記)
- 1 セットの menu が work 以外で終わる(`last-segment`)、listing 順が orderIndex 順でない、index から参照されない entries ファイル、など

文言や医療表現の妥当性は検査しない。

## 消費カロリー目安(2026-12-21)

- 任意の整数 2 項目 `estimatedKcalMin` / `estimatedKcalMax` を、index エントリと、entry 文書の `menu`(routine なら `menus[]` の各要素)に付ける。index では `estimatedSeconds` の直後、menu では `description` の直後(説明がなければ `name` の直後)に置く。
- アプリが受け付けるのは、2 つとも整数で `0 < min <= max <= 100000` のときだけ。外れたペアは無視される(lint は `kcal-range` の ERROR にする)。アプリは説明文から kcal を読み取らない。
- routine のペアは、その routine に入る menu のペアの和(各 item の menu のペアを `setsOverride / sets` で按分)。ペアを持たない menu(休憩だけの合間 menu など)は 0 として数え、ペアを持つ menu が 1 つもない routine にだけ付けない(アプリの `RoutineKcalCalculator` と同じ規則。それまでの「全 menu にペアがあるときだけ」から改めた)。付けるのは運動のエントリ(hiit / strength / cardio / stretch / sports と、category なしの fatburn 系・古いシリーズ)だけで、勉強・生活・音楽・健康の menu には付けない(`kcal-category` の WARN。routine の category は中の menu から導いたペアに影響しないので検査しない)。
- 説明文に kcal を書かない(`kcal-in-text`)。古いシリーズ(bike-training-30min、mon〜sun の週間メニュー、belly-fat-burn とそれぞれの warmup / main1 / main2 / stretch、`-en` 版)は説明の末尾に「消費カロリー目安: 約A〜Bkcal」「Approx. calories: A-B kcal」と書いていたが、2026-12-21 に構造化 2 項目へ移し、文は説明から取り除いた。古いシリーズの値は、2026-12-26 に下の計算で出し直した(それまでは作者が書いた幅で、ほとんどが計算より高かった)。
- 値の出し方(全メニュー共通): `kcal/分 = MET × 3.5 × 体重(kg) / 200`。min は体重 50 kg、max は体重 70 kg で計算し、20 以上の値は 5 の倍数に丸める。運動と休憩の秒数は、繰り返しを展開した segment から数える(準備・クールダウン・セット間休憩は休憩側)。
  - MET: hiit 10(タバタは 12)/ 筋トレのサーキット 8 / 有酸素のインターバルウォーキング 4.3(休憩側のゆっくり歩きは 3.0)/ インターバル走 9.8(休憩側のジョグは 6.0)/ ストレッチ 2.3(チェアヨガは 2.0)。
  - 2026-12-21 追加分: 自転車 Z2 6.8(イージースピンは 3.5)/ 低衝撃サーキット・全身宅トレ・部位別筋トレ 8 / シャドーボクシング 7.8 / ランニングドリル 8(ウォームアップのジョグは 6.0、ドリル間の歩きとクールダウンは 3.0)/ ゴルフ素振り 3.0。segment 名がウォームアップ・クールダウン・準備・イージースピン・ゆっくり歩きのものは低強度側として数える。ただし、それより前からある hiit-20min・newyear-reset-hiit-15・interval-run-30 のウォームアップは、運動側の MET で数えている。
  - 2026-12-25 追加分(検索される名前に合わせた 10 メニュー): ジャンプなしの HIIT 8(低衝撃サーキットと同じ)/ 初心者 HIIT 7.0 / タバタ式バーピー 12(タバタと同じ)/ EMOM の腕立て・懸垂 8(筋トレのサーキットと同じ)/ ボクシング 7.8 / 全身ストレッチ 2.3 / プランク 2.8。7.0 と 2.8 は 2024 Adult Compendium of Physical Activities の 02210(高強度インターバル、中程度の努力)と 02024(プランクなどの軽い自重運動)。出典: https://pacompendium.com/conditioning-exercise/ (2026-12-25 取得)。
  - 2026-12-26 に出し直した古いシリーズ: 全身 HIIT 10 / 筋トレ・全身サーキット・腹筋や体幹の種目 8 / プランクだけの日曜午後メイン② 2.8 / 動的ウォームアップ・モビリティ・ストレッチ 2.3 / 自転車の高強度(高強度ペダリング・坂道ダッシュ・高負荷シッティング)10、上半身・体幹強化 8、乗車のままのウォームアップ 6.8(ゆるゆるペダリングは 3.5)、乗車のままのクールダウンとリカバリーライド 3.5(乗ったまま伸ばす・ほぐす区間は 2.3)。
  - 休憩側の MET: hiit・筋トレ・ボクシング・ゴルフ素振りは 1.5、ストレッチは 1.3。動き続けるものは、休憩側もゆっくりした動きで数える(インターバルウォーキング・インターバル走は上のゆっくり歩き・ジョグ、自転車はイージースピンの 3.5)。
  - 強さの根拠: Adult Compendium of Physical Activities の近い運動に合わせた、おおよその値。ストレッチ 2.3(02101)・プランク 2.8(02024)・自転車のゆっくり 3.5(01018)と巡航 6.8(01020)は 2011 年版と 2024 年版で同じ。筋トレ・サーキットの 8 は 2011 年版の 02020・02040(2024 年版では 7.5)。HIIT の 10 は、2024 年版の 02210(7.0、中程度の努力)と 02214(11.0、激しい努力)の間。出典: https://pacompendium.com/wp-content/uploads/2025/02/4_2024_adult-compendium-tracking-guide-1-2024.pdf (版ごとの比較表、2026-12-26 取得)。
- メニューごとの MET は `test_kcal_formula.py` の表が正。値を持つメニューを足したら、表に id を足す。表に無いメニューや、計算と違う値があるとテストが失敗する(値が違うときは、計算どおりの幅も表示される)。

## 運動の種類(2026-12-26)

- 整数 `exerciseType` は、アプリが取り込むときに読む任意の項目。entry 文書の `menu`(routine なら `routine` と `menus[]` の各要素)の `updatedAt` の直後に書く。index.json には書かない。
- 値: 0 = 運動ではない、1 = HIIT・サーキット、2 = 筋トレ、3 = 自転車、4 = ランニング、5 = ウォーキング、6 = ストレッチ・柔軟、7 = ボクシング、8 = その他の運動。
- アプリは文書の値を使い、無ければ index の `category` から、`category` も無ければ `tags` から決める(対応表は `lint_catalog.py` の `EXERCISE_TYPE_BY_CATEGORY` / `EXERCISE_TYPE_BY_TAG`)。routine は、中の menu のうち `estimatedSeconds` の合計がいちばん長い種類を先に採り、それで決まらなければ自分の `category` / `tags` で決める。
- `category` が `cardio` / `sports` / `health` のものと、`category` が無く `tags` でも決まらないものには書く(書かないと `exercise-type-undecided` の WARN。中の menu から決まる routine には出ない)。
- routine に埋め込んだ menu には単体のエントリと同じ値を、翻訳版には元エントリと同じ値を書く。埋め込んだ menu には index からの補いが無く、文書に値が無ければ「決まっていない」のまま取り込まれる。
- 呼吸法は 0 にする。
- 0〜8 のどれでもない値は、アプリが黙って「決まっていない」として扱う(lint は `exercise-type` の ERROR にする)。
- このキーを知らない版のアプリは無視するので、`schemaVersion` / `minSchemaVersion` は上げない。

## known-pose-ids.txt の更新

アプリ(Intervalian)の `kPoseArt` にポーズが増減したら更新する。**必ずリリース済みの `origin/main` から生成すること。** フィーチャーブランチから作ると、インストール済みアプリが知らない id が lint を通ってしまい、公開後にそのポーズだけ図が出なくなる。アプリのリポジトリで:

```sh
git fetch origin main
git show origin/main:lib/core/illustrations/pose_art_data.dart | grep -o "^    id: '[^']*'" | sed "s/.*'\(.*\)'/\1/"
```

の出力を、先頭の `#` コメント行を残して `known-pose-ids.txt` に貼り替える(`#` で始まる行と空行は無視される)。
アプリより新しいポーズ id をカタログに入れても、古いアプリでは図が表示されない点に注意。

## ルールを追加するには

1. `lint_catalog.py` に検査を足し、`report.error(file, "ルール名", "内容")`(失敗させない場合は `report.warn`)で報告する。根拠にしたアプリ側のコードをモジュール冒頭の docstring かコメントに残す。
2. `test_lint_catalog.py` に、実カタログを一時ディレクトリへコピーして 1 か所だけ壊す異常系テスト(`red_green` ヘルパー: 壊す → exit 1 とメッセージを確認 → 元に戻す → exit 0 を確認)を足す。
3. 実カタログに対して `python3 -B intervalian/catalog/tools/lint_catalog.py` がエラー 0 のままであることを確認する。

## 公開の流れ

GitHub Pages は Actions 経由でデプロイされる(`.github/workflows/pages.yml`)。

1. main に push すると、まず `catalog-lint` ジョブ(このツールの lint とテスト)が走る。
2. lint が通ったときだけ `deploy` ジョブが動く。index.json から字下げと改行を除き(`minify_index.py`。次の節)、リポジトリ全体(`.git` / `.github` / ドットファイルを除く)を公開する。
3. **lint が失敗すると、カタログ以外(offlink / ecoloop / intervalist のマニュアル等)を含めて、その push は一切公開されない。** 直前の公開版がそのまま残るので、lint を直して再度 push するまで更新は反映されない(意図した動作)。
4. 実行状況は GitHub の Actions タブ(workflow 名 `pages`)で確認する。失敗したジョブのログに `ERROR <ファイル>: [ルール名] ...` が出る。
5. pull request では、カタログ関連のファイルか HTML を変更したときだけ lint とテストが走り、デプロイはされない。表のある HTML に狭い画面向けの指定が無いと `test_page_tables.py` が失敗する。
6. 手動で再デプロイしたいときは Actions タブから `pages` を `Run workflow` で実行する(main で実行すること)。

## index.json のサイズ

2026-12-26 の実測(190 エントリ):

| | バイト数 |
|---|---|
| リポジトリのファイル(字下げ・改行あり) | 438,212 |
| 公開されるファイル(字下げ・改行なし) | 336,124(1 エントリ平均 1,769) |

- **字下げと改行は公開の直前にだけ除く。** `deploy` ジョブが、自分で取り出したコピーに `minify_index.py` を実行する。リポジトリのファイルまで 1 行にすると、差分が読めなくなり、index.json を変える PR どうしが必ず衝突する。
- **上限は公開済みのアプリで決まる。** 1.0.33 以前のアプリは 512 KiB を超える index.json を拒否し、カタログを 1 件も表示できない。アプリの上限(`HttpCatalogGateway.maxIndexBytes`)を 1 MiB に上げても、効くのはその変更を含む版だけなので、lint の `MAX_INDEX_BYTES` は 512 KiB のままにする。上げるのは、1.0.33 以前のアプリでカタログが開けなくなってもよいと決めてから。
- **余裕**: 日英 1 組で約 3.5 KB 増える(全エントリの平均 × 2)。WARN(75%)まで約 16 組、上限まで約 53 組。
- **`description` は index から外せない。** アプリの `CatalogEntry.fromJson` の必須項目(`en` が必要)で、欠けたエントリは一覧に出ない(1.0.25 以前は一覧全体が出ない)。
