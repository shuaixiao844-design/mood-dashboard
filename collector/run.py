#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Phase 1 数据采集（路线 A · 代理抓取）
职责：定时拉取 /api/mood + 8 个 series，做健壮解析与校验，原子写入 data/。
零第三方依赖，仅用 Python 标准库（urllib / json / os / datetime / logging）。

用法：
    python collector/run.py                # 常规更新
    python collector/run.py --dry-run      # 只抓取校验，不写文件
    python collector/run.py --with-series  # 同时保存 8 个指标的完整序列

退出码：0=成功/无变化跳过；1=失败（保留旧数据）
"""
import os
import sys
import json
import time
import shutil
import argparse
import logging
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

BASE = "https://ai2.jiucaishuo.com/api"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
SERIES_DIR = os.path.join(DATA_DIR, "series")
ORIGIN = "https://funddb.cn"

# 与方案 config/indicators.yaml 对应；direction 供路线 B 自建采集时参考
KEYS = ["rp", "dgz", "magic", "fx_fe", "pgjj_zsy_bl", "qschsl", "pcr", "zzpgnh"]
REVERSE = {"rp", "dgz", "fx_fe", "pgjj_zsy_bl"}  # 低=积极（仅供注释/后续计算）

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("mood-collector")


def now_cn():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def fetch_json(path, retries=2, timeout=15):
    """带指数退避重试的 GET；失败抛异常由上层捕获降级。"""
    url = BASE + path
    req = urllib.request.Request(url, headers={
        "Origin": ORIGIN,
        "Referer": ORIGIN + "/",
        "User-Agent": "Mozilla/5.0 (compatible; mood-dashboard/1.0)",
        "Accept": "application/json",
    })
    last = None
    for i in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
            last = e
            log.warning("GET %s 第%d次失败: %s", path, i + 1, e)
            if i < retries:
                time.sleep(2 ** i)
    raise RuntimeError(f"GET {path} 失败: {last}")


def pick_last_value(series):
    """从 series 中取最新分位值。兼容两种结构：
    A) line.data = [[date, value], ...]  -> 取末项 [1]
    B) x = [date,...] + line.data = [value,...] -> 取末项
    返回 (value, date)。"""
    lines = series.get("lines") or []
    xs = series.get("x") or []
    for line in lines:
        data = line.get("data") or []
        if not data:
            continue
        last = data[-1]
        if isinstance(last, (list, tuple)) and len(last) >= 2:
            return float(last[1]), str(last[0])
        if xs:
            return float(last), str(xs[-1])
        return float(last), ""
    return None, ""


def build_mood(mood_resp, series_map):
    """把上游响应转换成方案 §4.3 的 mood.json 契约。"""
    data = mood_resp.get("data") or mood_resp
    panels = []
    for p in data.get("panels", []):
        key = p.get("series_key")
        s = series_map.get(key)
        raw_v, raw_d = pick_last_value(s) if s else (None, "")
        fen = {}
        for name, obj in (p.get("fen") or {}).items():
            short = {"近3年": "3y", "近5年": "5y", "近10年": "10y", "全部": "all"}.get(name, name)
            fen[short] = obj.get("value") if isinstance(obj, dict) else obj
        panels.append({
            "id": p.get("id"),
            "key": key,
            "name": p.get("title") or p.get("name"),
            "raw": raw_v,
            "raw_unit": p.get("unit", "%"),
            "value": round(float(p.get("value") or 0), 2),
            "state_level": p.get("state_level"),
            "state": p.get("state"),
            "color": p.get("color"),
            "fen": fen,
            "desc": p.get("paraphrase", ""),
            "available": bool(p.get("available")),
        })

    comp = data.get("composite") or {}
    calc = round(sum(x["value"] for x in panels) / len(panels), 2) if panels else 0
    upstream = round(float(comp.get("value") or 0), 2)
    if upstream and abs(calc - upstream) > 1.0:
        log.warning("composite 偏差: 计算=%s 上游=%s（可能口径变更）", calc, upstream)

    return {
        "meta": {
            "date": data.get("date") or "",
            "updated_at": now_cn(),
            "source": "proxy",
            "version": (data.get("date") or "nodate").replace("-", ""),
            "stale": False,
            "composite_check": {"calculated": calc, "upstream": upstream},
        },
        "composite": {
            "value": upstream or calc,
            "state_level": comp.get("state_level") or (1 if calc <= 33 else 2 if calc <= 66 else 3),
            "state": comp.get("state") or ("积极" if calc <= 33 else "中立" if calc <= 66 else "谨慎"),
            "color": comp.get("color") or "#1E88FF",
        },
        "panels": panels,
    }


def validate(obj):
    errs = []
    if not obj.get("meta", {}).get("date"):
        errs.append("meta.date 缺失")
    ps = obj.get("panels") or []
    if len(ps) < 8:
        errs.append(f"panels 仅 {len(ps)} 项（期望≥8）")
    for p in ps:
        if not p.get("key"):
            errs.append(f"面板缺 key: {p.get('name')}")
        v = p.get("value")
        if not isinstance(v, (int, float)) or not (0 <= v <= 100):
            errs.append(f"{p.get('key')} value 越界: {v}")
        if p.get("state_level") not in (1, 2, 3):
            errs.append(f"{p.get('key')} state_level 异常")
    return errs


def atomic_write(path, obj):
    """临时文件 + os.replace，杜绝半写状态。"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--with-series", action="store_true")
    args = ap.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)
    if args.with_series:
        os.makedirs(SERIES_DIR, exist_ok=True)

    try:
        log.info("拉取 /mood ...")
        mood = fetch_json("/mood")

        series_map = {}
        for k in KEYS:
            try:
                s = fetch_json(f"/mood/series?key={k}")
                series_map[k] = s
                log.info("  series[%s] OK (%d lines)", k, len(s.get("lines") or []))
                if args.with_series:
                    atomic_write(os.path.join(SERIES_DIR, f"{k}.json"), s)
            except Exception as e:
                log.warning("  series[%s] 失败，raw 将为空: %s", k, e)

        obj = build_mood(mood, series_map)
        errs = validate(obj)
        if errs:
            raise ValueError("校验失败: " + "; ".join(errs))

        target = os.path.join(DATA_DIR, "mood.json")
        if os.path.exists(target):
            with open(target, encoding="utf-8") as f:
                old = json.load(f)
            if old.get("meta", {}).get("date") == obj["meta"]["date"] and not args.with_series:
                log.info("数据日期未变(%s)，跳过写入", obj["meta"]["date"])
                return 0

        if args.dry_run:
            log.info("[dry-run] 校验通过，数据日期=%s，composite=%s", obj["meta"]["date"], obj["composite"]["value"])
            return 0

        atomic_write(target, obj)
        atomic_write(os.path.join(DATA_DIR, "manifest.json"), {
            "date": obj["meta"]["date"],
            "updated_at": obj["meta"]["updated_at"],
            "version": obj["meta"]["version"],
            "source": "proxy",
            "status": "ok",
        })
        log.info("写入完成: %s（%d 项指标，综合 %s）", target, len(obj["panels"]), obj["composite"]["value"])
        return 0

    except Exception as e:
        log.error("采集失败: %s —— 保留旧数据，页面将显示陈旧标记", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
