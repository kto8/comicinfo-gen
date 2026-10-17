#!/usr/bin/env python3
"""
ComicInfo.xml 自動生成スクリプト
カバースキャン画像からバーコード/OCRでISBNを取得し、
楽天Books API + OpenBD API で書誌データを取得して ComicInfo.xml を生成する。
EPUB を渡した場合は OPF のタイトル・著者から国立国会図書館サーチで ISBN を引く。

使い方:
  python comicinfo_gen.py <画像ファイルパス または .epub>
  または .bat ファイルに D&D
"""

import sys
import os
import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from xml.dom import minidom

import requests
from PIL import Image
from pyzbar.pyzbar import decode as pyzbar_decode

try:
    import pytesseract
    HAS_TESSERACT = True
except ImportError:
    HAS_TESSERACT = False

# === 設定 ===
RAKUTEN_APP_ID = "YOUR_APP_ID_HERE"         # ← 楽天APIのアプリID (applicationId)
RAKUTEN_ACCESS_KEY = "YOUR_ACCESS_KEY_HERE" # ← 楽天APIのアクセスキー (accessKey)

# tesseract.exe のパス（PATHが通っていない場合に指定）
# 通常は r"C:\Program Files\Tesseract-OCR\tesseract.exe"
# 不要なら None のまま
TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

if HAS_TESSERACT and TESSERACT_CMD:
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

# 見開き判定のアスペクト比閾値（幅/高さがこれを超えたら見開きと判定）
SPREAD_ASPECT_RATIO = 1.5


# =============================================================================
# ISBN 取得
# =============================================================================

def normalize_isbn(raw: str) -> str | None:
    """ISBN文字列を正規化して13桁に統一する。"""
    digits = re.sub(r"[^0-9X]", "", raw.upper())
    if len(digits) == 13 and digits.startswith("978"):
        return digits
    if len(digits) == 10:
        base = "978" + digits[:9]
        total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(base))
        check = (10 - total % 10) % 10
        return base + str(check)
    return None


def crop_target_region(image: Image.Image) -> Image.Image:
    """見開き画像なら右半分を切り出す。単体ならそのまま返す。"""
    w, h = image.size
    aspect = w / h
    if aspect > SPREAD_ASPECT_RATIO:
        cropped = image.crop((w // 2, 0, w, h))
        print(f"[画像] 見開き検出 (アスペクト比 {aspect:.2f}) → 右半分を使用")
        return cropped
    else:
        print(f"[画像] 単体画像 (アスペクト比 {aspect:.2f}) → 全体を使用")
        return image


def extract_isbn_barcode(image: Image.Image) -> str | None:
    """pyzbar でバーコードからISBNを読み取る。"""
    barcodes = pyzbar_decode(image)
    for barcode in barcodes:
        data = barcode.data.decode("utf-8", errors="ignore")
        isbn = normalize_isbn(data)
        if isbn:
            print(f"[バーコード] ISBN検出: {isbn}")
            return isbn
    return None


ISBN_PATTERNS = [
    r"ISBN[\s:-]*((97[89][\s-]*(?:\d[\s-]*){9}\d))",
    r"(97[89][\s-]*(?:\d[\s-]*){9}\d)",
]


def match_isbn_text(text: str) -> str | None:
    """OCR結果のテキストからISBNらしき並びを拾う。"""
    flat = text.replace("\n", " ")
    for pat in ISBN_PATTERNS:
        match = re.search(pat, flat)
        if match:
            isbn = normalize_isbn(match.group(1))
            if isbn:
                return isbn
    return None


def binarize_for_ocr(image: Image.Image, threshold: int = 160) -> Image.Image:
    """固定しきい値で2値化する。

    tesseract 内部の Otsu 2値化は、背景がほぼ一色で文字の占める面積が
    極端に小さい画像（カバー端に ISBN が一行だけ、など）でしきい値を外し、
    文字ごと飛ばしてしまう。事前にこちらで2値化して回避する。
    """
    return image.convert("L").point(lambda p: 255 if p > threshold else 0)


def extract_isbn_ocr(image: Image.Image) -> str | None:
    """tesseract OCR でISBN文字列を抽出する。"""
    if not HAS_TESSERACT:
        print("[OCR] pytesseract が未インストールです。スキップします。")
        return None

    print("[OCR] テキスト認識中...")
    # ISBNは英数字なので lang は eng のみ。2値化した画像を先に試す。
    candidates = [
        ("2値化", binarize_for_ocr(image)),
        ("原画", image),
    ]
    for label, img in candidates:
        # psm 11 = 疎なテキスト（カバー端の一行を拾いやすい）、6 = 均一ブロック、3 = 自動
        for psm in ("--psm 11", "--psm 6", "--psm 3"):
            try:
                text = pytesseract.image_to_string(img, lang="eng", config=psm)
            except Exception as e:
                print(f"[OCR] エラー: {e}")
                return None
            isbn = match_isbn_text(text)
            if isbn:
                print(f"[OCR] ISBN検出: {isbn} ({label} / {psm})")
                return isbn

    print("[OCR] ISBNを検出できませんでした。")
    return None


def extract_isbn(image_path: str) -> str | None:
    """画像からISBNを取得する（バーコード → OCR フォールバック）。"""
    image = Image.open(image_path)
    target = crop_target_region(image)

    isbn = extract_isbn_barcode(target)
    if isbn:
        return isbn

    print("[バーコード] 検出できず。グレースケールでリトライ...")
    gray = target.convert("L")
    isbn = extract_isbn_barcode(gray)
    if isbn:
        return isbn

    print("[バーコード] 検出できず。OCRにフォールバックします。")
    isbn = extract_isbn_ocr(target)
    if isbn:
        return isbn

    # 見開き判定で切り出した側にISBNが無いことがあるので、全体でも試す
    if target is not image:
        print("[OCR] 切り出し範囲で見つからず。画像全体で再試行します。")
        isbn = extract_isbn_ocr(image)
    return isbn


# =============================================================================
# EPUB（OPF + 国立国会図書館サーチ）
# =============================================================================

CONTAINER_NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
OPF_NS = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}

NDL_OPENSEARCH_URL = "https://ndlsearch.ndl.go.jp/api/opensearch"
NDL_NS = {
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcndl": "http://ndl.go.jp/dcndl/terms/",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}


def read_epub_opf(epub_path: str) -> dict:
    """EPUB の OPF からタイトル・著者・出版社・識別子を読む。"""
    with zipfile.ZipFile(epub_path) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        rootfile = container.find(".//c:rootfile", CONTAINER_NS)
        opf = ET.fromstring(z.read(rootfile.get("full-path")))

    metadata = opf.find("opf:metadata", OPF_NS)

    # display-seq が付いていればその順、なければ記述順
    seqs = {}
    for meta in metadata.findall("opf:meta", OPF_NS):
        if meta.get("property") == "display-seq" and (meta.text or "").strip().isdigit():
            seqs[meta.get("refines", "").lstrip("#")] = int(meta.text.strip())
    creator_elems = metadata.findall("dc:creator", OPF_NS)
    creator_elems.sort(key=lambda e: seqs.get(e.get("id", ""), len(creator_elems)))

    return {
        "title": (metadata.findtext("dc:title", "", OPF_NS)).strip(),
        "creators": [e.text.strip() for e in creator_elems if e.text and e.text.strip()],
        "publisher": (metadata.findtext("dc:publisher", "", OPF_NS)).strip(),
        "identifiers": [e.text.strip() for e in metadata.findall("dc:identifier", OPF_NS) if e.text],
    }


def normalize_publisher(name: str) -> str:
    """"株式会社ＫＡＤＯＫＡＷＡ" → "KADOKAWA" のように揃える。"""
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r"株式会社|有限会社|\(株\)", "", name)
    return name.strip()


def normalize_for_match(text: str) -> str:
    """比較用に全角半角・空白・記号の差を吸収する。"""
    text = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"[\W_]", "", text)


def search_isbn_ndl(title: str, creators: list[str], publisher: str) -> str | None:
    """国立国会図書館サーチ OpenSearch でタイトル・著者から紙版の ISBN を探す。"""
    queries = []
    if creators:
        queries.append({"title": title, "creator": creators[0]})
    queries.append({"title": title})

    candidates = []
    for query in queries:
        print(f"[NDL] 検索中... {' / '.join(query.values())}")
        try:
            resp = requests.get(NDL_OPENSEARCH_URL, params={**query, "cnt": 20}, timeout=15)
            resp.raise_for_status()
            rss = ET.fromstring(resp.content)
        except Exception as e:
            print(f"[NDL] エラー: {e}")
            return None

        for item in rss.iter("item"):
            # 電子書籍の書誌は除外（紙版の ISBN が欲しい）
            if "紙" not in [c.text for c in item.findall("category")]:
                continue
            isbn = None
            for ident in item.findall("dc:identifier", NDL_NS):
                if "ISBN" in (ident.get(f"{{{NDL_NS['xsi']}}}type") or ""):
                    isbn = normalize_isbn(ident.text or "")
                    if isbn:
                        break
            if not isbn or any(c["isbn"] == isbn for c in candidates):
                continue
            candidates.append({
                "isbn": isbn,
                "title": item.findtext("dc:title", "", NDL_NS),
                "volume": item.findtext("dcndl:volume", "", NDL_NS),
                "publishers": [p.text or "" for p in item.findall("dc:publisher", NDL_NS)],
            })
        if candidates:
            break

    if not candidates:
        print("[NDL] ヒットなし。")
        return None

    want_title = normalize_for_match(title)
    want_pub = normalize_for_match(normalize_publisher(publisher))

    def score(c: dict) -> int:
        s = 0
        if normalize_for_match(c["title"] + c["volume"]) == want_title:
            s += 2
        elif normalize_for_match(c["title"]) == want_title:
            s += 1
        if want_pub:
            for p in c["publishers"]:
                pub = normalize_for_match(normalize_publisher(p))
                if pub and (pub in want_pub or want_pub in pub):
                    s += 2
                    break
        return s

    scored = sorted(((score(c), c) for c in candidates), key=lambda x: -x[0])
    best_score = scored[0][0]
    best = [c for s, c in scored if s == best_score]
    if len(best) > 1:
        print("[NDL] 候補が絞り込めませんでした:")
        for c in best:
            vol = f" {c['volume']}" if c["volume"] else ""
            print(f"  {c['isbn']}  {c['title']}{vol} / {', '.join(c['publishers'])}")
        return None

    c = best[0]
    vol = f" {c['volume']}" if c["volume"] else ""
    print(f"[NDL] ISBN検出: {c['isbn']} ({c['title']}{vol})")
    return c["isbn"]


def extract_isbn_epub(epub_path: str) -> tuple[str | None, dict]:
    """EPUB から ISBN を取得する（OPF の識別子 → NDL 検索）。OPF 情報も返す。"""
    opf = read_epub_opf(epub_path)
    print(f"[OPF] タイトル: {opf['title']}")
    print(f"[OPF] 著者: {', '.join(opf['creators'])}")
    print(f"[OPF] 出版社: {opf['publisher']}")

    for ident in opf["identifiers"]:
        isbn = match_isbn_text(ident)
        if isbn:
            print(f"[OPF] ISBN検出: {isbn}")
            return isbn, opf

    print("[OPF] ISBNなし。国立国会図書館サーチで検索します。")
    if not opf["title"]:
        return None, opf
    return search_isbn_ndl(opf["title"], opf["creators"], opf["publisher"]), opf


# =============================================================================
# API 呼び出し
# =============================================================================

def fetch_rakuten(isbn: str) -> dict | None:
    """楽天Books APIで書誌データを取得する。"""
    if RAKUTEN_APP_ID == "YOUR_APP_ID_HERE" or RAKUTEN_ACCESS_KEY == "YOUR_ACCESS_KEY_HERE":
        print("[楽天] アプリIDまたはアクセスキーが未設定です。スクリプト冒頭の設定を確認してください。")
        return None

    url = "https://openapi.rakuten.co.jp/services/api/BooksBook/Search/20170404"
    params = {
        "applicationId": RAKUTEN_APP_ID,
        "accessKey": RAKUTEN_ACCESS_KEY,
        "isbn": isbn,
    }

    print(f"[楽天] 問い合わせ中... ISBN={isbn}")
    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[楽天] エラー: {e}")
        return None

    if data.get("count", 0) == 0:
        print("[楽天] ヒットなし。")
        return None

    item = data["Items"][0]["Item"]
    print(f"[楽天] ヒット: {item.get('title', '(不明)')}")
    return item


def fetch_openbd(isbn: str) -> dict | None:
    """OpenBD APIで書誌データを取得する。"""
    url = f"https://api.openbd.jp/v1/get?isbn={isbn}"

    print(f"[OpenBD] 問い合わせ中... ISBN={isbn}")
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[OpenBD] エラー: {e}")
        return None

    if not data or data[0] is None:
        print("[OpenBD] ヒットなし。")
        return None

    record = data[0]
    title = (record.get("summary") or {}).get("title", "(不明)")
    print(f"[OpenBD] ヒット: {title}")
    return record


# =============================================================================
# データ抽出
# =============================================================================

def parse_rakuten_date(sales_date: str) -> tuple[str, str, str]:
    """楽天の salesDate "2024年08月02日頃" から Year, Month, Day を抽出。"""
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", sales_date)
    if m:
        return m.group(1), str(int(m.group(2))), str(int(m.group(3)))
    m = re.search(r"(\d{4})年(\d{1,2})月", sales_date)
    if m:
        return m.group(1), str(int(m.group(2))), ""
    return "", "", ""


def parse_rakuten_author(author: str) -> tuple[str, str]:
    """楽天の author "界達 かたる/古弥月" から Writer, CoverArtist を分離。"""
    parts = [p.strip() for p in author.split("/") if p.strip()]
    writer = parts[0] if len(parts) >= 1 else ""
    cover_artist = parts[1] if len(parts) >= 2 else ""
    return writer, cover_artist


def extract_number_from_openbd(record: dict) -> str:
    """OpenBD の PartNumber からシリーズ巻数を推測する。"""
    try:
        title_elements = record["onix"]["DescriptiveDetail"]["Collection"]["TitleDetail"]["TitleElement"]
        if isinstance(title_elements, dict):
            title_elements = [title_elements]
        for elem in title_elements:
            part_number = elem.get("PartNumber", "")
            if part_number:
                nums = re.findall(r"\d+", part_number)
                if nums:
                    return nums[-1]
    except (KeyError, TypeError):
        pass
    return ""


# =============================================================================
# ComicInfo.xml 構築
# =============================================================================

def build_comicinfo(isbn: str | None, rakuten: dict | None, openbd: dict | None,
                    opf: dict | None = None) -> ET.Element:
    """書誌データから ComicInfo XML を構築する。opf は API で埋まらなかった項目の補完用。"""
    root = ET.Element("ComicInfo")

    title = ""
    summary = ""
    publisher = ""
    imprint = ""
    writer = ""
    cover_artist = ""
    year, month, day = "", "", ""

    if rakuten:
        title = rakuten.get("title", "")
        summary = rakuten.get("itemCaption", "")
        publisher = rakuten.get("publisherName", "")
        imprint = rakuten.get("seriesName", "")
        writer, cover_artist = parse_rakuten_author(rakuten.get("author", ""))
        year, month, day = parse_rakuten_date(rakuten.get("salesDate", ""))

    if not title and openbd:
        title = (openbd.get("summary") or {}).get("title", "")
    if not publisher and openbd:
        try:
            publisher = openbd["onix"]["PublishingDetail"]["Imprint"]["ImprintName"]
        except (KeyError, TypeError):
            publisher = (openbd.get("summary") or {}).get("publisher", "")
    if not imprint and openbd:
        try:
            elems = openbd["onix"]["DescriptiveDetail"]["Collection"]["TitleDetail"]["TitleElement"]
            if isinstance(elems, list):
                for e in elems:
                    content = (e.get("TitleText") or {}).get("content", "")
                    if content:
                        imprint = content
                        break
            elif isinstance(elems, dict):
                imprint = (elems.get("TitleText") or {}).get("content", "")
        except (KeyError, TypeError):
            pass
    if not writer and openbd:
        try:
            contributors = openbd["onix"]["DescriptiveDetail"]["Contributor"]
            if contributors:
                writer = contributors[0].get("PersonName", {}).get("content", "")
        except (KeyError, TypeError):
            writer = (openbd.get("summary") or {}).get("author", "")
    if not year and openbd:
        try:
            pub_dates = openbd["onix"]["PublishingDetail"]["PublishingDate"]
            if isinstance(pub_dates, list) and pub_dates:
                date_str = pub_dates[0].get("Date", "")
            elif isinstance(pub_dates, dict):
                date_str = pub_dates.get("Date", "")
            else:
                date_str = ""
            if len(date_str) >= 4:
                year = date_str[:4]
            if len(date_str) >= 6:
                month = str(int(date_str[4:6]))
            if len(date_str) >= 8:
                day = str(int(date_str[6:8]))
        except (KeyError, TypeError):
            pass

    if opf:
        if not title:
            title = opf["title"]
        if not publisher:
            publisher = normalize_publisher(opf["publisher"])
        if not writer and opf["creators"]:
            writer = opf["creators"][0]
        if not cover_artist and len(opf["creators"]) >= 2:
            cover_artist = opf["creators"][1]

    number = ""
    if openbd:
        number = extract_number_from_openbd(openbd)

    def add(tag: str, value: str):
        """値があれば設定、なければ空タグで出力。"""
        ET.SubElement(root, tag).text = value if value else ""

    def add_if(tag: str, value: str):
        """値がある時だけタグを追加（空ならタグ自体を出さない）。"""
        if value:
            ET.SubElement(root, tag).text = value

    # 空タグ固定出力（手修正用の枠を確保）
    add("Series", title)
    add("Title", title)
    add("Genre", "")
    add_if("Summary", summary)  # ComicTaggerで入れるので空タグ不要
    add("Publisher", publisher)
    add("Imprint", imprint)
    add("Number", number)
    add("Writer", writer)
    add("Year", year)
    add("Month", month)

    # 条件付き出力（値があるときだけ）
    add_if("Day", day)
    add_if("CoverArtist", cover_artist)

    # 固定値
    add("LanguageISO", "ja")
    add("Manga", "YesAndRightToLeft")
    add("AgeRating", "Everyone")
    add("BlackAndWhite", "Yes")
    add_if("GTIN", isbn)

    return root


# =============================================================================
# XML 出力
# =============================================================================

def prettify_xml(elem: ET.Element) -> str:
    """XML を整形して文字列にする。"""
    rough = ET.tostring(elem, encoding="unicode", short_empty_elements=False)
    parsed = minidom.parseString(rough)
    pretty = parsed.toprettyxml(indent="  ", encoding=None)
    lines = pretty.split("\n")
    lines[0] = "<?xml version='1.0' encoding='utf-8'?>"
    result = "\n".join(line for line in lines if line.strip())
    result = re.sub(r"<(\w+)\s*/>", r"<\1></\1>", result)
    return result


def write_xml(root: ET.Element, output_path: str):
    """XML をファイルに書き出し、プレビューを表示する。"""
    xml_str = prettify_xml(root)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(xml_str)
    print(f"\n=== 生成完了 ===")
    print(f"出力: {output_path}")
    print()
    print("--- 内容プレビュー ---")
    print(xml_str)


def merge_comicinfo(existing: ET.Element, new: ET.Element) -> list[str]:
    """既存の ComicInfo に、空のタグ・存在しないタグだけ新しい値を入れる。

    既存の値と、こちらで生成しないタグ（Pages, Summary など）はそのまま残す。
    埋めたタグ名のリストを返す。
    """
    # 元の改行・インデントは prettify_xml でやり直すので落としておく
    for elem in existing.iter():
        if elem.text and not elem.text.strip():
            elem.text = None
        if elem.tail and not elem.tail.strip():
            elem.tail = None

    filled = []
    for new_elem in new:
        old_elem = existing.find(new_elem.tag)
        if old_elem is None:
            existing.append(new_elem)
        elif not (old_elem.text or "").strip() and len(old_elem) == 0:
            old_elem.text = new_elem.text
        else:
            continue
        if new_elem.text:
            filled.append(new_elem.tag)
    return filled


def embed_xml_epub(root: ET.Element, epub_path: str):
    """EPUB のルートに ComicInfo.xml を埋め込み、プレビューを表示する。

    EPUB にすでに ComicInfo.xml があれば merge_comicinfo で中身を引き継ぐ。
    zipfile は中身の削除・差し替えができないので、既存の ComicInfo.xml を除いて
    一時ファイルに全体をコピーし直し、検査が通ってから元の EPUB と置き換える。
    各エントリの ZipInfo をそのまま使うので、mimetype の位置（先頭）と無圧縮は保たれる。
    """
    tmp_path = epub_path + ".tmp"
    try:
        with zipfile.ZipFile(epub_path) as src:
            existing_name = next(
                (n for n in src.namelist() if n.lower() == "comicinfo.xml"), None)
            if existing_name:
                try:
                    existing = ET.fromstring(src.read(existing_name))
                except ET.ParseError as e:
                    # 読めないものを上書きすると手入力の値が消えるので、EPUB は触らない
                    print(f"\n[エラー] EPUB内の既存 ComicInfo.xml を読めませんでした: {e}")
                    print("  元のEPUBはそのままです。既存の ComicInfo.xml を確認してください。")
                    return
                filled = merge_comicinfo(existing, root)
                root = existing
                print("\n[EPUB] 既存の ComicInfo.xml を引き継ぎます。")
                print(f"[EPUB] 追加・補完したタグ: {', '.join(filled) if filled else '(なし)'}")
        xml_str = prettify_xml(root)

        with zipfile.ZipFile(epub_path) as src, zipfile.ZipFile(tmp_path, "w") as dst:
            for info in src.infolist():
                if info.filename.lower() == "comicinfo.xml":
                    continue
                dst.writestr(info, src.read(info))
            dst.writestr("ComicInfo.xml", xml_str.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(tmp_path) as check:
            bad = check.testzip()
            if bad:
                raise RuntimeError(f"書き出したEPUBの検査に失敗しました: {bad}")
        os.replace(tmp_path, epub_path)
    except Exception as e:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        print(f"\n[エラー] EPUBへの埋め込みに失敗しました（元のEPUBはそのままです）: {e}")
        print("  リーダー等でEPUBを開いている場合は閉じてから再実行してください。")
        return
    print(f"\n=== 生成完了 ===")
    print(f"埋め込み先: {epub_path}")
    print()
    print("--- 内容プレビュー ---")
    print(xml_str)


# =============================================================================
# メイン
# =============================================================================

def main():
    if len(sys.argv) < 2:
        print("使い方: python comicinfo_gen.py <画像ファイルパス または .epub>")
        print("  または .bat ファイルに画像/EPUB を D&D")
        sys.exit(1)

    input_path = sys.argv[1]
    if not os.path.isfile(input_path):
        print(f"エラー: ファイルが見つかりません: {input_path}")
        sys.exit(1)

    output_dir = os.path.dirname(os.path.abspath(input_path))
    output_path = os.path.join(output_dir, "ComicInfo.xml")
    is_epub = input_path.lower().endswith(".epub")

    def output(root: ET.Element):
        # EPUB は中に埋め込む。画像は同じフォルダに ComicInfo.xml を書く
        if is_epub:
            embed_xml_epub(root, input_path)
        else:
            write_xml(root, output_path)

    print(f"=== ComicInfo.xml 生成 ===")
    print(f"入力{'EPUB' if is_epub else '画像'}: {input_path}")
    print()

    opf = None
    if is_epub:
        isbn, opf = extract_isbn_epub(input_path)
    else:
        isbn = extract_isbn(input_path)

    if not isbn:
        if opf:
            print("\n[警告] ISBNを取得できませんでした。固定値+OPFの情報で生成します。")
        else:
            print("\n[警告] ISBNを取得できませんでした。固定値のみで生成します。")
        root = build_comicinfo(None, None, None, opf)
        output(root)
        print()
        input("Enterキーで終了...")
        return

    print(f"\n--- ISBN: {isbn} ---\n")

    rakuten = fetch_rakuten(isbn)
    openbd = fetch_openbd(isbn)

    if not rakuten and not openbd:
        print("\n[警告] どちらのAPIからも書誌データを取得できませんでした。固定値+ISBNのみで生成します。")

    root = build_comicinfo(isbn, rakuten, openbd, opf)
    output(root)
    print()
    input("Enterキーで終了...")


if __name__ == "__main__":
    main()
