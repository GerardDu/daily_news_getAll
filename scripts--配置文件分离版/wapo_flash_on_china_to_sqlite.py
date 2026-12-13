#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wapo_flash_on_china_to_sqlite.py

功能:
  抓取《华盛顿邮报》RSS 中标题含中国相关关键词的新闻,按发布时间取最新的
  若干条(LIMIT,当前为 15),将英文标题译成中文,写入 SQLite 数据库。

处理流程:
  1. 读取同一文件夹下的 config.ini(数据库路径、关键词)
  2. 依次抓取 FEEDS 中的 7 个栏目:亚太、国际、政治、商业、科技、国内、评论
  3. 只按标题筛选(不区分大小写;关键词前后不能紧接英文字母)
  4. 去掉链接中的 ?参数 和 #锚点,避免追踪参数造成重复
  5. 按链接去重,按发布时间从新到旧排序,取前 LIMIT 条
  6. 翻译标题并写入数据库

配置文件 config.ini(UTF-8 编码):
  [database]
  db_path = 数据库文件路径(相对路径以脚本所在文件夹为基准)

  [keywords]
  china_wapo = 关键词1, 关键词2, ...   (逗号或换行分隔,续行需缩进)
  (本脚本使用单独的 china_wapo,不使用其他脚本共用的 china)

数据表 wapo_news:
  id          自增主键
  pub_time    文章发布时间(北京时间);取不到时用本次运行时间
  title_en    英文标题
  title_zh    中文标题;翻译失败时为 NULL
  link        新闻链接(唯一)
  fetched_at  首次写入时的抓取时间(北京时间)

写入规则:
  * 数据库文件和数据表不存在时自动创建(所在文件夹须已存在)
  * 链接未入库:插入
  * 已入库但缺中文标题:重新翻译并更新
    (仅当该新闻仍出现在本次抓取结果中时)
  * 已入库且有中文标题:跳过

翻译与网络:
  * 依次尝试 Google 接口、MyMemory 接口,失败原因打印到终端
  * 使用代理时,设置 HTTP_PROXY / HTTPS_PROXY 环境变量
  * 单次网络请求超时时间由 TIMEOUT 设定

注意:
  * 某个栏目提示 HTTP 403 时,请检查网络/代理,或稍后重试
  * 请把 "wapo_news" 加进 search_news.py、fill_missing_title_zh.py、
    remove_duplicate_news.py 的 TABLES 列表

运行环境与用法:
  Python 3.7+,只用标准库,无需 pip 安装
  python wapo_flash_on_china_to_sqlite.py
  python wapo_flash_on_china_to_sqlite.py D:\\other.db
      (可选:指定数据库路径,优先于 config.ini 中的 db_path;
       config.ini 仍须存在且设置了 db_path)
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
    "https://feeds.washingtonpost.com/rss/world/asia-pacific",
    "https://feeds.washingtonpost.com/rss/world",
    "https://feeds.washingtonpost.com/rss/politics",
    "https://feeds.washingtonpost.com/rss/business",
    "https://feeds.washingtonpost.com/rss/business/technology",
    "https://feeds.washingtonpost.com/rss/national",
    "https://feeds.washingtonpost.com/rss/opinions",
]
LIMIT = 15
# 数据库文件位置:从脚本所在文件夹的 config.ini 中读取
BASE_DIR = Path(__file__).resolve().parent
_config = configparser.ConfigParser(interpolation=None)
if not _config.read(BASE_DIR / "config.ini", encoding="utf-8-sig"):
    sys.exit(f"找不到配置文件:{BASE_DIR / 'config.ini'}")
_db_path = _config.get("database", "db_path", fallback="").strip()
if not _db_path:
    sys.exit("config.ini 中缺少 [database] 下的 db_path 设置。")
DB_PATH = str(BASE_DIR / _db_path)  # 绝对路径原样使用,相对路径以脚本文件夹为基准
TABLE = "wapo_news"               # 表名

# 中国相关关键词:从 config.ini 读取(不区分大小写,按完整单词匹配)
CHINA_KEYWORDS = [
    k.strip()
    for k in re.split(r"[,，\n]", _config.get("keywords", "china_wapo", fallback=""))
    if k.strip()
]
if not CHINA_KEYWORDS:
    sys.exit("config.ini 中缺少 [keywords] 下的 china_wapo 设置。")
CHINA_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(k) for k in CHINA_KEYWORDS) + r")(?![A-Za-z])",
    re.IGNORECASE,
)
TIMEOUT = 15
TZ = timezone(timedelta(hours=8))  # 北京时间
UA = {
    # 邮报对非浏览器的 User-Agent 更容易返回 403,这里使用常见的浏览器标识
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}


def log(msg):
    print(msg, file=sys.stderr)


def http_get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def normalize_link(url):
    """去掉 ?query 和 #fragment,只保留 协议://域名/路径,用于去重和入库。"""
    url = (url or "").strip()
    if not url:
        return ""
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, "", ""))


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
    seen, items = set(), []
    for url in FEEDS:
        try:
            root = ET.fromstring(http_get(url))
        except Exception as ex:
            log(f"[抓取失败] {url}: {type(ex).__name__}: {ex}")
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = normalize_link(it.findtext("link"))
            key = link or (it.findtext("guid") or title)
            if not title or key in seen:
                continue
            if not CHINA_RE.search(title):   # 标题中没有中国相关词就跳过
                continue
            seen.add(key)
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


def save_items(conn, items, now):
    """新链接 -> 插入;已存在但中文标题为空 -> 补译更新;其余跳过。"""
    inserted = updated = skipped = 0
    fetched_at = f"{now:%Y-%m-%d %H:%M:%S}"
    for it in items:
        row = conn.execute(f"SELECT id, title_zh FROM {TABLE} WHERE link = ?",
                           (it["link"],)).fetchone()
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
    db_path = sys.argv[1] if len(sys.argv) > 1 else DB_PATH
    items = fetch_items()
    if not items:
        sys.exit("未找到与中国相关的新闻:请检查网络(或设置代理),或稍后重试。")
    now = datetime.now(TZ)
    try:
        conn = sqlite3.connect(db_path)         # 文件不存在会自动创建
    except sqlite3.Error as ex:
        sys.exit(f"无法打开数据库 {db_path}:{ex}\n请确认 D 盘存在且有写入权限。")
    try:
        with conn:                              # 自动提交/回滚
            init_db(conn)
            ins, upd, skip = save_items(conn, items, now)
    finally:
        conn.close()
    print(f"数据库:{db_path}  表:{TABLE}")
    print(f"新增 {ins} 条,补译 {upd} 条,已存在跳过 {skip} 条。")


if __name__ == "__main__":
    main()