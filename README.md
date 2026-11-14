# comicinfo-gen (cover-to-comicinfo-generator)

スキャンした書籍カバー画像から `ComicInfo.xml` を自動生成するスクリプト。
Claude Opus 4.7 が書きました。

カバー画像のバーコード（または OCR）からISBNを取得し、楽天Books APIとOpenBD APIを使って書誌データを引き、[ComicInfo.xml](https://github.com/anansi-project/comicinfo) を出力します。

Kavita、ComicRack、Komga などの漫画・電子書籍管理ソフトで利用できる形式です。

## 特徴

- **見開きカバー対応**: アスペクト比から見開き画像を自動判定し、裏表紙側（右半分）から情報を取得
- **OCRフォールバック**: バーコードがビニルカバー側にしかない書籍でも、印字されたISBN文字列をOCRで認識
- **2段階API**: 楽天Books API（主）+ OpenBD API（副）で書誌データを取得
- **EPUB対応**: バーコードの無い電子書籍は、OPF のタイトル・著者から国立国会図書館サーチで紙版の ISBN を検索
- **D&D実行**: `.bat` ファイルに画像（または `.epub`）をドラッグ&ドロップするだけで生成

## 出力例

```xml
<?xml version='1.0' encoding='utf-8'?>
<ComicInfo>
  <Series>七月の蝉と、八日目の空 -晴れ、ときどき風そよぐ季の約束ー</Series>
  <Title>七月の蝉と、八日目の空 -晴れ、ときどき風そよぐ季の約束ー</Title>
  <Genre></Genre>
  <Summary>一生忘れたくない一週間ーー金色に輝く髪の少女と...</Summary>
  <Publisher>講談社</Publisher>
  <Imprint>講談社ラノベ文庫</Imprint>
  <Day>2</Day>
  <Month>8</Month>
  <Year>2024</Year>
  <LanguageISO>ja</LanguageISO>
  <Manga>YesAndRightToLeft</Manga>
  <AgeRating>Everyone</AgeRating>
  <Writer>界達 かたる</Writer>
  <CoverArtist>古弥月</CoverArtist>
  <Number>1</Number>
  <BlackAndWhite>Yes</BlackAndWhite>
  <GTIN>9784065364246</GTIN>
</ComicInfo>
```

## 必要なもの

- Windows
- Python 3.10 以上
- 楽天Web Service のアプリID（無料）
- Tesseract OCR（OCRフォールバック用）- なくても可

## セットアップ

### 1. Pythonライブラリのインストール

```cmd
pip install -r requirements.txt
```

### 2. Tesseract OCR のインストール

OCR機能（バーコードなしのカバー対策）に必要です。

[UB Mannheim版インストーラー](https://github.com/UB-Mannheim/tesseract/wiki) からダウンロードしてインストールしてください。

インストール時の注意：
- 「Additional language data (download)」で **Japanese** を選択する
- デフォルトのインストール先は `C:\Program Files\Tesseract-OCR\`

PATHを通すか、スクリプト冒頭の `TESSERACT_CMD` にインストール先を指定してください。

### 3. 楽天APIアプリの登録

[Rakuten Developer Portal](https://webservice.rakuten.co.jp/) でアプリを新規登録します。

設定例：
- アプリケーションタイプ: **APIバックエンドサービス**
- 許可されたIPアドレス: 自宅のグローバルIP（IPv4 + IPv6両方推奨、CIDR表記可）
- 予想QPS: 1

登録後に `applicationId` と `accessKey` が発行されます。

### 4. スクリプトの設定

`comicinfo_gen.py` の冒頭を編集します：

```python
RAKUTEN_APP_ID = "YOUR_APP_ID_HERE"         # ← applicationId を貼る
RAKUTEN_ACCESS_KEY = "YOUR_ACCESS_KEY_HERE" # ← accessKey を貼る

TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"  # ← インストール先
```

## 使い方

### D&D（推奨）

`comicinfo_gen.bat` にカバー画像または `.epub` をドラッグ&ドロップ。

画像の場合は同じフォルダに `ComicInfo.xml` が生成されます。

### CLI

```cmd
python comicinfo_gen.py <画像ファイルパス または .epub>
```

## EPUB について

電子書籍のカバー画像はバーコード・ISBN が消されていることが多く、OPF の `dc:identifier` も UUID だけのことがほとんどなので、次の順で ISBN を探します。

1. OPF の `dc:identifier` に ISBN があればそれを使う
2. なければ OPF の `dc:title` と最初の `dc:creator` で国立国会図書館サーチ（OpenSearch、キー不要）を検索し、紙版の書誌から ISBN を取る
   - 候補が複数あるときは、タイトル（+巻次）と出版社が OPF と一致するものを選ぶ
   - それでも絞り込めなければ候補を表示して ISBN なしで続行

ISBN が取れなかった場合や API で埋まらなかった項目は、OPF のタイトル・著者（1人目→Writer、2人目→CoverArtist）・出版社で補完します。
生成した `ComicInfo.xml` は EPUB のルートに直接埋め込みます（EPUB ファイル自体を書き換えます）。

- EPUB 内にすでに `ComicInfo.xml` がある場合は中身を引き継ぎます
  - 既存の値はそのまま残し、空のタグと既存にないタグ（GTIN など）だけ新しい値で埋めます
  - `Pages` や `Summary` など、このスクリプトが生成しないタグもそのまま残ります
  - 既存の `ComicInfo.xml` が壊れていて読めない場合は、EPUB に手を加えずに終了します
- 書き込みは一時ファイルで行い、検査が通ってから元の EPUB と差し替えます。途中で失敗しても元の EPUB は変わりません
- `mimetype` の位置（先頭）と無圧縮はそのまま保たれ、ほかのファイルには手を加えません
- リーダー等で EPUB を開いていると差し替えに失敗するので、閉じてから実行してください

## 入力画像について

- 形式: PNG、JPEG など Pillow が読める形式
- 推奨: カバー見開き（表紙+背+裏表紙を1枚にスキャンしたもの）
- 単体画像（裏表紙のみ）でもOK

幅 / 高さ > 1.5 のとき見開きと判定し、右半分（裏表紙側）でバーコード検出・OCRを行います。

## 動作の流れ

### カバー画像の場合

```
カバー画像
   ↓
[1] 画像判定（見開き or 単体）
   ↓
[2] バーコード検出（pyzbar）
   ├─ 成功 → ISBN取得
   └─ 失敗 → OCR（tesseract）でISBN文字列を抽出
   ↓
[3] 書誌データ取得
   ├─ 楽天Books API（主）
   │   → Title, Summary, Publisher, Imprint,
   │     Writer, CoverArtist, Year/Month/Day
   └─ OpenBD API（副）
       → Number(巻数), 楽天で取れなかったフィールドを補完
   ↓
[4] ComicInfo.xml 生成（画像と同じフォルダに出力）
```

### EPUB の場合

```
.epub
   ↓
[1] OPF からタイトル・著者・出版社を読む
   ↓
[2] ISBN を探す
   ├─ OPF の dc:identifier に ISBN がある → それを使う
   └─ ない → 国立国会図書館サーチをタイトル・著者で検索
       ├─ 紙版が1件に絞れた → ISBN取得
       └─ 絞れない／ヒットなし／通信エラー → ISBNなしで続行
   ↓
[3] 書誌データ取得（ISBN が取れたとき）
   ├─ 楽天Books API（主）
   └─ OpenBD API（副）
   ↓
[4] ComicInfo.xml 生成
   └─ APIで埋まらなかった項目を OPF のタイトル・著者・出版社で補完
   ↓
[5] EPUB に埋め込み
   ├─ 既存の ComicInfo.xml あり → 既存の値を残し、空のタグ・無いタグだけ埋める
   └─ なし → そのまま追加
```

## フィールドマッピング

| ComicInfoフィールド | 取得元 | 備考 |
|---|---|---|
| Series / Title | 楽天 `title` | 同一値で出力 |
| Summary | 楽天 `itemCaption` | |
| Publisher | 楽天 `publisherName` | |
| Imprint | 楽天 `seriesName` | レーベル名 |
| Writer | 楽天 `author` の `/` 分割[0] | |
| CoverArtist | 楽天 `author` の `/` 分割[1] | あれば |
| Year/Month/Day | 楽天 `salesDate` | パース |
| Number | OpenBD `PartNumber` 末尾 | 目視確認推奨 |
| GTIN | バーコード/OCR（EPUBはOPF/NDL検索）で取得したISBN | |
| Genre | （空タグ） | 手修正用 |
| LanguageISO | `ja` | 固定 |
| Manga | `YesAndRightToLeft` | 固定 |
| AgeRating | `Everyone` | 固定 |
| BlackAndWhite | `Yes` | 固定 |

## エラー時の挙動

- **ISBN取得失敗**: 固定値のみのスケルトンXMLを出力（EPUB は OPF のタイトル・著者・出版社も入る）
- **API取得失敗**: 固定値 + GTIN のみのXMLを出力（EPUB は OPF の情報で補完）

どちらのケースでも処理は止まらず、最小限のXMLは生成されます。

EPUB への埋め込みだけは、次の場合に中止して元の EPUB をそのまま残します。

- **EPUB を開いたまま**: リーダー等が掴んでいて差し替えられない
- **既存の ComicInfo.xml が壊れている**: 読めないまま上書きすると手入力の値が消えるため

## ライセンス

MIT License

## 利用しているAPI

- [楽天Books書籍検索API](https://webservice.rakuten.co.jp/documentation/books-book-search) — 楽天株式会社
- [openBD](https://openbd.jp/) — 版元ドットコム + カーリル
- [国立国会図書館サーチ API](https://ndlsearch.ndl.go.jp/help/api) — 国立国会図書館（EPUB の ISBN 検索）

## 参考

- [ComicInfo.xml 仕様](https://github.com/anansi-project/comicinfo)
