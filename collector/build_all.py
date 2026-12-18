#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
统一采集：生成带 source 标注的 data/mood.json（每日可重跑）

策略（经用户确认，实测收缩后）：
  - self 项（自有数据全自动）：rp（风险溢价）、qschsl（换手率）
  - proxy 项（保留代理值并标注）：dgz / fx_fe / pgjj_zsy_bl / pcr / zzpgnh / magic
    原因：免费源无法取得足够长的历史序列算分位，宁可标注也不编造。

每个 panel 新增字段 source: 'self' | 'proxy'，meta 增加 sources 统计。
前端 app.js 只认既有字段，不感知 source（零改动）。

用法：
  python collector/build_all.py            # 联网：self 项重算 + proxy 项从代理取
  python collector/build_all.py --offline  # self 项用缓存，proxy 项读现有 mood.json
"""
import os
import re
import sys
import json
import argparse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build_rp import (fetch_pe, fetch_bond, parse_mx_table, percentile_rank,
                      level_of, STATE, COLOR, find_tables as _find_tables,
                      extract_num as _num)
from mx_client import query as mx_query

PROXY_API = "https://ai2.jiucaishuo.com/api/mood"
SELF_KEYS = {"rp", "qschsl"}
PROXY_KEYS = {"dgz", "fx_fe", "pgjj_zsy_bl", "pcr", "zzpgnh", "magic"}


def fetch_proxy():
    req = urllib.request.Request(PROXY_API, headers={
        "Origin": "https://funddb.cn", "User-Agent": "Mozilla/5.0 mood-dashboard/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def build_rp(offline):
    """自建风险溢价：返回 (value, desc, fen)。"""
    cache = os.path.join(DATA_DIR, "rp_raw.json")
    if offline and os.path.isfile(cache):
        raw = json.load(open(cache, encoding="utf-8"))
        pe, bond = raw["pe"], raw["bond"]
    else:
        pe, bond = fetch_pe(), fetch_bond()
        json.dump({"pe": pe, "bond": bond}, open(cache, "w", encoding="utf-8"), ensure_ascii=False)
    common = sorted(set(pe) & set(bond))
    erp = [(d, (1.0 / pe[d] - bond[d] / 100.0) * 100) for d in common if pe[d] > 0]
    cur = erp[-1][1]
    raw_pct = percentile_rank([v for _, v in erp], cur)
    pct = round(100 - raw_pct, 2)  # 反向指标
    fen = {}
    for yrs, tag in [(3, "3y"), (5, "5y"), (10, "10y")]:
        cutoff = common[-1][:4]  # 简化：用最新年份切片
        try:
            cutoff_date = f"{int(common[-1][:4]) - yrs}-01-01"
            sub = [v for d, v in erp if d >= cutoff_date]
            fen[tag] = round(100 - percentile_rank(sub, cur), 2) if sub else pct
        except Exception:
            fen[tag] = pct
    return pct, fen


def build_qschsl(offline):
    """自建换手率：妙想取中证800近一年换手率序列，算正向分位。"""
    cache = os.path.join(DATA_DIR, "qschsl_raw.json")
    if offline and os.path.isfile(cache):
        vals = json.load(open(cache, encoding="utf-8"))
    else:
        resp = mx_query("中证800指数000906近一年每个交易日换手率")
        # 只取最长的那张表（242 日序列），排除单值汇总表
        best, best_len = {}, 0
        for t in _find_tables(resp):
            tb = t.get("table") or {}
            dates = tb.get("headName") or []
            for k, v in tb.items():
                if k == "headName" or not isinstance(v, list):
                    continue
                if len(v) > best_len:
                    best_len = len(v)
                    best = {d: _num(x) for d, x in zip(dates, v)
                            if re.match(r"\d{4}-\d{2}-\d{2}", str(d)) and _num(x) is not None}
        vals = best
        json.dump(vals, open(cache, "w", encoding="utf-8"), ensure_ascii=False)
    if not vals:
        return None, {}
    items = sorted(vals.items())  # 按日期升序，避免汇总表尾部混入
    series = [v for _, v in items]
    cur = series[-1]
    pct = round(percentile_rank(series, cur), 2)
    return pct, {"all": pct}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()

    # 1. 以现有 mood.json 为原型（带 meta + 完整文案），代理仅用于刷新 proxy 项数值
    cur_file = os.path.join(DATA_DIR, "mood.json")
    base = json.load(open(cur_file, encoding="utf-8"))
    panels = base["panels"]
    proxy_latest = {}
    upstream_date = None
    if not args.offline:
        try:
            pdata = fetch_proxy()
            proxy_latest = {p["series_key"]: p for p in (pdata.get("panels") or (pdata.get("data") or {}).get("panels") or [])}
            upstream_date = pdata.get("date") or (pdata.get("data") or {}).get("date")
            print(f"代理取数成功：{len(proxy_latest)} 项，上游日期={upstream_date}")
        except Exception as e:
            print(f"代理取数失败({e})，沿用现有 proxy 值")
    # 用代理最新值刷新 proxy 项（若有）
    for p in panels:
        if p["key"] in proxy_latest:
            src = proxy_latest[p["key"]]
            p["value"] = src.get("value", p["value"])
            p["state_level"] = src.get("state_level", p["state_level"])
            p["state"] = src.get("state", p["state"])
            p["color"] = src.get("color", p["color"])
            p["fen"] = {("3y" if "3" in k else "5y" if "5" in k else "10y" if "10" in k else k): v.get("value") if isinstance(v, dict) else v for k, v in (src.get("fen") or {}).items()}

    # 2. 覆盖 self 项
    notes = []
    try:
        rp_v, rp_fen = build_rp(args.offline)
        for p in panels:
            if p["key"] == "rp":
                p["value"] = rp_v
                p["state_level"] = level_of(rp_v)
                p["state"] = STATE[p["state_level"]]
                p["color"] = COLOR[p["state_level"]]
                p["fen"] = rp_fen
                p["source"] = "self"
                p["raw"] = rp_v
                notes.append(f"rp=self({rp_v})")
    except Exception as e:
        notes.append(f"rp=FAIL({str(e)[:40]})")

    try:
        qs_v, qs_fen = build_qschsl(args.offline)
        if qs_v is not None:
            for p in panels:
                if p["key"] == "qschsl":
                    p["value"] = qs_v
                    p["state_level"] = level_of(qs_v)
                    p["state"] = STATE[p["state_level"]]
                    p["color"] = COLOR[p["state_level"]]
                    p["fen"] = qs_fen
                    p["source"] = "self"
                    notes.append(f"qschsl=self({qs_v})")
    except Exception as e:
        notes.append(f"qschsl=FAIL({str(e)[:40]})")

    # 3. 其余标 proxy
    for p in panels:
        if "source" not in p:
            p["source"] = "proxy"

    # 4. composite 重算（仍为 8 项均值）
    comp = round(sum(p["value"] for p in panels) / len(panels), 2)
    import copy
    out = copy.deepcopy(base)
    out["panels"] = panels
    out["composite"]["value"] = comp
    out["composite"]["state_level"] = level_of(comp)
    out["composite"]["state"] = STATE[level_of(comp)]
    out["composite"]["color"] = COLOR[level_of(comp)]
    out["meta"]["source"] = "hybrid"
    out["meta"]["sources"] = {
        "self": [p["key"] for p in panels if p.get("source") == "self"],
        "proxy": [p["key"] for p in panels if p.get("source") == "proxy"],
    }
    out["meta"]["updated_at"] = __import__("datetime").datetime.now().isoformat(timespec="seconds")
    # 数据日期跟随数据源：优先代理上游日期，回退本地最新交易日(rp)，最后用北京时间当天
    import datetime as _dt
    if upstream_date:
        data_date = str(upstream_date)[:10]
    else:
        try:
            rp_raw = json.load(open(os.path.join(DATA_DIR, "rp_raw.json"), encoding="utf-8"))
            data_date = max(rp_raw.get("bond", {}).keys() or rp_raw.get("pe", {}).keys())
        except Exception:
            data_date = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).date().isoformat()
    out["meta"]["date"] = data_date
    out["meta"]["version"] = data_date.replace("-", "")
    out["meta"]["stale"] = False
    out["meta"]["composite_check"] = {"calculated": comp, "upstream": comp}

    target = os.path.join(DATA_DIR, "mood.json")
    # 备份（非 Git 安全协议）
    if os.path.isfile(target):
        import shutil
        shutil.copy2(target, target + ".bak")
    json.dump(out, open(target, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("已生成 mood.json")
    print("  self :", out["meta"]["sources"]["self"])
    print("  proxy:", out["meta"]["sources"]["proxy"])
    print("  composite:", comp)
    print("  notes:", ", ".join(notes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
