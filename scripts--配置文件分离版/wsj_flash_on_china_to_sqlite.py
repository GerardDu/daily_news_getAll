#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wsj_flash_on_china_to_sqlite.py

功能:
  抓取《华尔街日报》RSS 中标题含中国相关关键词的新闻,按发布时间取最新的
  若干条(LIMIT,当前为 15),将英文标题译成中文,写入 SQLite 数据库。

处理流程:
  1. 读取同一文件夹下的 config.ini(数据库路径、关键词)
  2. 依次抓取 FEEDS 中的 6 个栏目:市场、国际、美国商业、科技、经济、政治
  3. 只按标题筛选(不区分大小写;关键词前后不能紧接英文字母)
  4. 去掉链接中的 ?参数 和 #锚点,本次结果按链接和标题去重
  5. 按发布时间从新到旧排序,取前 LIMIT 条
  6. 翻译标题并写入数据库(与库中记录按链接或英文标题查重)

配置文件 config.ini(UTF-8 编码):
  [database]
  db_path = 数据库文件路径(相对路径以脚本所在文件夹为基准)

  [keywords]
  china = 关键词1, 关键词2, ...   (逗号或换行分隔,续行需缩进)

数据表 wsj_news:
  id          自增主键
  pub_time    文章发布时间(北京时间);取不到时用本次运行时间
  title_en    英文标题
  title_zh    中文标题;翻译失败时为 NULL
  link        新闻链接(唯一)
  fetched_at  首次写入时的抓取时间(北京时间)

写入规则:
  * 数据库文件和数据表不存在时自动创建(所在文件夹须已存在)
  * 链接或英文标题未入库:插入
  * 已入库但缺中文标题:重新翻译并更新
    (仅当该新闻仍出现在本次抓取结果中时)
  * 已入库且有中文标题:跳过

翻译与网络:
  * 依次尝试 Google 接口、MyMemory 接口,失败原因打印到终端
  * 使用代理时,设置 HTTP_PROXY / HTTPS_PROXY 环境变量
  * 单次网络请求超时时间由 TIMEOUT 设定

运行环境与用法:
  Python 3.7+,只用标准库,无需 pip 安装
  python wsj_flash_on_china_to_sqlite.py
"""
import configparser
import json
import re
import sqlite3
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

FEEDS = [
    "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain",    # 市场
    "https://feeds.content.dowjones.io/public/rss/RSSWorldNews",      # 国际
    "https://feeds.content.dowjones.io/public/rss/WSJcomUSBusiness",  # 美国商业
    "https://feeds.content.dowjones.io/public/rss/RSSWSJD",           # 科技
    "https://feeds.content.dowjones.io/public/rss/socialeconomyfeed", # 经济
    "https://feeds.content.dowjones.io/public/rss/socialpoliticsfeed",# 政治
]
LIMIT = 15
TIMEOUT = 15
# 数据库文件位置:从脚本所在文件夹的 config.ini 中读取
BASE_DIR = Path(__file__).resolve().parent
_config = configparser.ConfigParser(interpolation=None)
if not _config.read(BASE_DIR / "config.ini", encoding="utf-8-sig"):
    sys.exit(f"找不到配置文件:{BASE_DIR / 'config.ini'}")
_db_path = _config.get("database", "db_path", fallback="").strip()
if not _db_path:
    sys.exit("config.ini 中缺少 [database] 下的 db_path 设置。")
DB_PATH = str(BASE_DIR / _db_path)  # 绝对路径原样使用,相对路径以脚本文件夹为基准
TABLE = "wsj_news"          # 表名

# 中国相关关键词:从 config.ini 读取(不区分大小写,按完整单词匹配)
CHINA_KEYWORDS = [
    k.strip()
    for k in re.split(r"[,，\n]", _config.get("keywords", "china", fallback=""))
    if k.strip()
]
if not CHINA_KEYWORDS:
    sys.exit("config.ini 中缺少 [keywords] 下的 china 设置。")
CHINA_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(k) for k in CHINA_KEYWORDS) + r")(?![A-Za-z])",
    re.IGNORECASE,
)
TZ = timezone(timedelta(hours=8))  # 北京时间
UA = {"User-Agent": "Mozilla/5.0 (compatible; news-flash/2.1)"}


def log(msg):
    print(msg, file=sys.stderr)


def http_get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def norm_link(url):
    """去掉 ?mod=... 等查询参数和 # 锚点,只保留 协议+域名+路径。"""
    p = urllib.parse.urlsplit((url or "").strip())
    if not p.netloc:
        return (url or "").strip()
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rstrip("/"), "", ""))


# ---------------- 抓取 RSS ----------------
def parse_time(text):
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ)
    except Exception:
        pass
    try:  # ISO 8601 兜底
        dt = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ)
    except Exception:
        return None


def fetch_items():
    seen_links, seen_titles, items = set(), set(), []
    for url in FEEDS:
        try:
            root = ET.fromstring(http_get(url))
        except Exception as ex:
            log(f"[抓取失败] {url}: {type(ex).__name__}: {ex}")
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = norm_link(it.findtext("link"))     # 规范化:去掉 ?mod= 等参数
            if not title or not link:
                continue
            if link in seen_links or title in seen_titles:
                continue                              # 本次运行内去重(链接或标题相同)
            if not CHINA_RE.search(title):            # 标题中没有中国相关词就跳过
                continue
            seen_links.add(link)
            seen_titles.add(title)
            pub = parse_time(it.findtext("pubDate"))
            if pub is None:
                for child in it:  # 兼容 dc:date 之类的标签
                    if child.tag.lower().endswith("date"):
                        pub = parse_time(child.text)
                        break
            items.append({"title": title, "link": link, "time": pub})
    floor = datetime.min.replace(tzinfo=timezone.utc)
    items.sort(key=lambda x: x["time"] or floor, reverse=True)
    if 0 < len(items) < LIMIT:
        log(f"[提示] 当前各栏目中标题含中国相关词的新闻只有 {len(items)} 条,不足 {LIMIT} 条。")
    return items[:LIMIT]


# ---------------- 翻译 ----------------
def tr_google(text):
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx"
           "&sl=en&tl=zh-CN&dt=t&q=" + urllib.parse.quote(text))
    data = json.loads(http_get(url).decode("utf-8"))
    return "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()


def tr_mymemory(text):
    url = ("https://api.mymemory.translated.net/get?langpair=en|zh-CN&q="
           + urllib.parse.quote(text))
    data = json.loads(http_get(url).decode("utf-8"))
    if str(data.get("responseStatus")) != "200":
        raise RuntimeError(f"MyMemory 返回状态 {data.get('responseStatus')}: "
                           f"{data.get('responseDetails')}")
    return data["responseData"]["translatedText"].strip()


TRANSLATORS = [("Google", tr_google), ("MyMemory", tr_mymemory)]


def translate(text):
    for name, fn in TRANSLATORS:
        try:
            zh = fn(text)
            if zh and zh != text:
                return zh
        except Exception as ex:
            log(f"[翻译失败] {name}: {type(ex).__name__}: {ex}")
    return None


# ---------------- 写入 SQLite ----------------
def init_db(conn):
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            pub_time   TEXT,               -- 发布时间(北京时间)
            title_en   TEXT NOT NULL,      -- 英文标题
            title_zh   TEXT,               -- 中文标题(翻译失败时为 NULL,下次运行会补译)
            link       TEXT NOT NULL UNIQUE,
            fetched_at TEXT NOT NULL       -- 抓取时间(北京时间)
        )""")
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABLE}_pub ON {TABLE}(pub_time)")
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABLE}_title ON {TABLE}(title_en)")


def save_items(conn, items, now):
    """新文章 -> 插入;已存在但中文标题为空 -> 补译更新;其余跳过。
    "已存在"的判断:规范化链接相同,或英文标题相同(兼容库中带 ?mod= 的旧记录)。"""
    inserted = updated = skipped = 0
    fetched_at = f"{now:%Y-%m-%d %H:%M:%S}"
    for it in items:
        row = conn.execute(
            f"SELECT id, title_zh FROM {TABLE} WHERE link = ? OR title_en = ? "
            f"ORDER BY (title_zh IS NULL), id LIMIT 1",
            (it["link"], it["title"])).fetchone()
        if row and row[1]:                      # 已有且已翻译 -> 跳过
            skipped += 1
            continue
        zh = translate(it["title"])             # 只对需要的条目调用翻译
        if row:                                 # 已有但缺中文 -> 补上
            conn.execute(f"UPDATE {TABLE} SET title_zh = ? WHERE id = ?", (zh, row[0]))
            updated += 1
        else:
            t = it["time"] or now
            conn.execute(
                f"INSERT INTO {TABLE} (pub_time, title_en, title_zh, link, fetched_at) "
                f"VALUES (?, ?, ?, ?, ?)",
                (f"{t:%Y-%m-%d %H:%M:%S}", it["title"], zh, it["link"], fetched_at))
            inserted += 1
    return inserted, updated, skipped


def main():
    items = fetch_items()
    if not items:
        sys.exit("未找到与中国相关的新闻:请检查网络(或设置代理),或稍后重试。")
    now = datetime.now(TZ)
    try:
        conn = sqlite3.connect(DB_PATH)         # 文件不存在会自动创建
    except sqlite3.Error as ex:
        sys.exit(f"无法打开数据库 {DB_PATH}:{ex}\n请确认 D 盘存在且有写入权限。")
    try:
        with conn:                              # 自动提交/回滚
            init_db(conn)
            ins, upd, skip = save_items(conn, items, now)
    finally:
        conn.close()
    print(f"数据库:{DB_PATH}  表:{TABLE}")
    print(f"新增 {ins} 条,补译 {upd} 条,已存在跳过 {skip} 条。")


if __name__ == "__main__":
    main()