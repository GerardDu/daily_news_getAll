#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
zaobao_flash_on_china_to_sqlite.py

功能:
  抓取新加坡《联合早报》的涉华新闻,按发布时间取最新的若干条(LIMIT,当前为
  50),将中文标题译成英文,写入 SQLite 数据库。表的列名与其他 *_news 表一致,
  可以用 UNION ALL 联合查询。

处理流程:
  1. 读取同一文件夹下的 config.ini(数据库路径、关键词)
  2. 抓取 FEEDS 中的 2 个栏目,每个栏目依次尝试 anyfeeder、RSSHub 地址
  3. "中国即时"栏目全部收录;"国际即时"栏目只收录标题含关键词的新闻
     (中文按子串匹配,区分大小写)
  4. 去掉链接中的 ?参数 和 #锚点,本次结果按链接和标题去重
  5. 按发布时间从新到旧排序,取前 LIMIT 条
  6. 翻译标题并写入数据库(与库中记录按链接或中文标题查重)

配置文件 config.ini(UTF-8 编码):
  [database]
  db_path = 数据库文件路径(相对路径以脚本所在文件夹为基准)

  [keywords]
  china_zaobao = 关键词1, 关键词2, ...   (逗号或换行分隔,续行需缩进)
  (本脚本使用单独的 china_zaobao,不使用其他脚本共用的 china)

数据表 zaobao_news:
  id          自增主键
  pub_time    文章发布时间(北京时间);取不到时用本次运行时间
  title_en    英文标题(翻译得到);翻译失败时为 NULL
  title_zh    中文标题(联合早报原文)
  link        新闻链接(唯一)
  fetched_at  首次写入时的抓取时间(北京时间)

写入规则:
  * 数据库文件和数据表不存在时自动创建(所在文件夹须已存在)
  * 规范化链接和中文标题都不存在:插入
  * 已存在但缺英文标题:重新翻译并更新
    (仅当该新闻仍出现在本次抓取结果中时)
  * 已存在且有英文标题:跳过

翻译与网络:
  * 依次尝试 Google 接口、MyMemory 接口,失败原因打印到终端
  * 使用代理时,设置 HTTP_PROXY / HTTPS_PROXY 环境变量
  * 单次网络请求超时时间由 TIMEOUT 设定

说明:
  * 联合早报没有公开的官方 RSS,本脚本使用第三方转发服务
  * 公共服务不稳定时,可自建 RSSHub 并设置环境变量 RSSHUB_BASE
    (例如 set RSSHUB_BASE=http://127.0.0.1:1200)

运行环境与用法:
  Python 3.7+,只用标准库,无需 pip 安装
  python zaobao_flash_on_china_to_sqlite.py
"""
import configparser
import json
import os
import re
import sqlite3
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

RSSHUB = os.environ.get("RSSHUB_BASE", "https://rsshub.app").rstrip("/")
ANYFEEDER = "https://plink.anyfeeder.com"


def feed_urls(kind, section):
    """同一栏目的候选地址,按顺序尝试。"""
    return [f"{ANYFEEDER}/zaobao/{kind}/{section}",
            f"{RSSHUB}/zaobao/{kind}/{section}"]


# (显示名, 是否全部收录, 候选地址列表)
FEEDS = [
    ("中国即时", True,  feed_urls("realtime", "china")),
    ("国际即时", False, feed_urls("realtime", "world")),
]
LIMIT = 50
TIMEOUT = 20
# 数据库文件位置:从脚本所在文件夹的 config.ini 中读取
BASE_DIR = Path(__file__).resolve().parent
_config = configparser.ConfigParser(interpolation=None)
if not _config.read(BASE_DIR / "config.ini", encoding="utf-8-sig"):
    sys.exit(f"找不到配置文件:{BASE_DIR / 'config.ini'}")
_db_path = _config.get("database", "db_path", fallback="").strip()
if not _db_path:
    sys.exit("config.ini 中缺少 [database] 下的 db_path 设置。")
DB_PATH = str(BASE_DIR / _db_path)  # 绝对路径原样使用,相对路径以脚本文件夹为基准
TABLE = "zaobao_news"           # 表名

# 中国相关关键词:从 config.ini 读取(按子串匹配)
CHINA_KEYWORDS = [
    k.strip()
    for k in re.split(r"[,，\n]", _config.get("keywords", "china_zaobao", fallback=""))
    if k.strip()
]
if not CHINA_KEYWORDS:
    sys.exit("config.ini 中缺少 [keywords] 下的 china_zaobao 设置。")
TZ = timezone(timedelta(hours=8))  # 北京时间
UA = {"User-Agent": "Mozilla/5.0 (compatible; zaobao-flash/1.0)"}


def log(msg):
    print(msg, file=sys.stderr)


def http_get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def norm_link(url):
    """去掉 ?ref=... 等查询参数和 # 锚点,只保留 协议+域名+路径。"""
    p = urllib.parse.urlsplit((url or "").strip())
    if not p.netloc:
        return (url or "").strip()
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rstrip("/"), "", ""))


def is_china(title):
    return any(k in title for k in CHINA_KEYWORDS)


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


def load_feed(urls):
    """依次尝试候选地址,返回 (成功的地址, 解析后的 XML 根节点);全部失败返回 (None, None)。"""
    for url in urls:
        try:
            root = ET.fromstring(http_get(url))
            if next(root.iter("item"), None) is None:
                log(f"[无条目] {url}")
                continue
            return url, root
        except Exception as ex:
            log(f"[抓取失败] {url}: {type(ex).__name__}: {ex}")
    return None, None


def fetch_items():
    seen_links, seen_titles, items = set(), set(), []
    ok_feeds = 0
    for name, accept_all, urls in FEEDS:
        used, root = load_feed(urls)
        if root is None:
            log(f"[栏目不可用] {name}:所有候选地址都失败")
            continue
        ok_feeds += 1
        log(f"[栏目] {name} <- {used}")
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = norm_link(it.findtext("link"))
            if not title or not link:
                continue
            if link in seen_links or title in seen_titles:
                continue
            if not accept_all and not is_china(title):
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
    if ok_feeds == 0:
        log("[提示] 所有 RSS 转发服务都不可用:请检查网络/代理,或自建 RSSHub 并设置 RSSHUB_BASE。")
    floor = datetime.min.replace(tzinfo=timezone.utc)
    items.sort(key=lambda x: x["time"] or floor, reverse=True)
    if 0 < len(items) < LIMIT:
        log(f"[提示] 当前符合条件的新闻只有 {len(items)} 条,不足 {LIMIT} 条。")
    return items[:LIMIT]


# ---------------- 翻译(中文 -> 英文)----------------
def tr_google(text):
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx"
           "&sl=zh-CN&tl=en&dt=t&q=" + urllib.parse.quote(text))
    data = json.loads(http_get(url).decode("utf-8"))
    return "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()


def tr_mymemory(text):
    url = ("https://api.mymemory.translated.net/get?langpair=zh-CN|en&q="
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
            en = fn(text)
            if en and en != text:
                return en
        except Exception as ex:
            log(f"[翻译失败] {name}: {type(ex).__name__}: {ex}")
    return None


# ---------------- 写入 SQLite ----------------
def init_db(conn):
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            pub_time   TEXT,               -- 发布时间(北京时间)
            title_en   TEXT,               -- 英文标题(翻译得到;失败时为 NULL,下次运行会补译)
            title_zh   TEXT NOT NULL,      -- 中文标题(联合早报原文)
            link       TEXT NOT NULL UNIQUE,
            fetched_at TEXT NOT NULL       -- 抓取时间(北京时间)
        )""")
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABLE}_pub ON {TABLE}(pub_time)")
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABLE}_title ON {TABLE}(title_zh)")


def save_items(conn, items, now):
    """新文章 -> 插入;已存在但英文标题为空 -> 补译更新;其余跳过。
    "已存在"的判断:规范化链接相同,或中文标题相同。"""
    inserted = updated = skipped = 0
    fetched_at = f"{now:%Y-%m-%d %H:%M:%S}"
    for it in items:
        row = conn.execute(
            f"SELECT id, title_en FROM {TABLE} WHERE link = ? OR title_zh = ? "
            f"ORDER BY (title_en IS NULL), id LIMIT 1",
            (it["link"], it["title"])).fetchone()
        if row and row[1]:                      # 已有且已翻译 -> 跳过
            skipped += 1
            continue
        en = translate(it["title"])             # 只对需要的条目调用翻译
        if row:                                 # 已有但缺英文 -> 补上
            conn.execute(f"UPDATE {TABLE} SET title_en = ? WHERE id = ?", (en, row[0]))
            updated += 1
        else:
            t = it["time"] or now
            conn.execute(
                f"INSERT INTO {TABLE} (pub_time, title_en, title_zh, link, fetched_at) "
                f"VALUES (?, ?, ?, ?, ?)",
                (f"{t:%Y-%m-%d %H:%M:%S}", en, it["title"], it["link"], fetched_at))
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