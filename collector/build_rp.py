#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
路线 B 原型：全自动自建「A股风险溢价(rp)」指标（每日可重跑）

原理（与参考面板口径一致）：
    ERP = 1 / 中证800 PE(TTM)  −  10年期国债到期收益率
    分位 = 当前 ERP 在近 N 年 ERP 历史序列中的百分位排名（0-100）
    档位 = ≤33 积极 / ≤66 中立 / >66 谨慎

数据源（均为程序化接口，免人工）：
    PE  : 东方财富妙想 API (MX_APIKEY) — mx_data skill 的 claw/query
          问句："中证800指数000906近10年每个交易日市盈率PE(TTM)" → ~2427 日频点
    国债: akshare.bond_zh_us_yield_em() → "中国国债收益率10年" 列，~9400 日频点

用法：
    python collector/build_rp.py              # 联网拉数 + 计算 + 保存
    python collector/build_rp.py --offline    # 用 data/rp_raw.json 缓存计算
    python collector/build_rp.py --years 5    # 指定回看窗口（默认10年）

输出：控制台打印 ERP / 分位 / 档位，与参考 13% 对比；写 data/rp_raw.json、data/rp_selfbuilt.json
"""
import os
import re
import sys
import json
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mx_client import query as mx_query


# ---------- 妙想 PE ----------
def find_tables(obj):
    found = []
    if isinstance(obj, dict):
        if isinstance(obj.get("dataTableDTOList"), list):
            found.extend(obj["dataTableDTOList"])
        for v in obj.values():
            found.extend(find_tables(v))
    elif isinstance(obj, list):
        for x in obj:
            found.extend(find_tables(x))
    return found


def extract_num(v):
    if v is None:
        return None
    m = re.search(r"-?\d+\.?\d*", str(v).replace(",", ""))
    return float(m.group()) if m else None


def parse_mx_table(resp):
    out = {}
    for t in find_tables(resp):
        tb = t.get("table") or {}
        dates = tb.get("headName") or []
        for k, vals in tb.items():
            if k == "headName" or not isinstance(vals, list):
                continue
            for d, v in zip(dates, vals):
                m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(d))
                if m:
                    n = extract_num(v)
                    if n is not None:
                        out[m.group(0)] = n
    return out


def fetch_pe():
    resp = mx_query("中证800指数000906近10年每个交易日市盈率PE(TTM)")
    return parse_mx_table(resp)


# ---------- akshare 国债 ----------
def fetch_bond():
    import akshare as ak
    df = ak.bond_zh_us_yield_em()
    col = "中国国债收益率10年"
    if col not in df.columns:
        raise RuntimeError(f"akshare 返回列无 {col}: {list(df.columns)}")
    out = {}
    for _, row in df.iterrows():
        d = str(row["日期"])[:10]
        m = re.match(r"(\d{4}-\d{2}-\d{2})", d)
        v = row[col]
        if m and v is not None and str(v) != "nan":
            try:
                out[m.group(1)] = float(v)
            except (ValueError, TypeError):
                pass
    return out


# ---------- 计算 ----------
def percentile_rank(series, current):
    return sum(1 for x in series if x <= current) / len(series) * 100 if series else None


def level_of(pct):
    return 1 if pct <= 33 else (2 if pct <= 66 else 3)


STATE = {1: "积极", 2: "中立", 3: "谨慎"}
COLOR = {1: "#11B66E", 2: "#1E88FF", 3: "#FF2525"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--years", type=int, default=10)
    args = ap.parse_args()

    cache = os.path.join(DATA_DIR, "rp_raw.json")
    if args.offline:
        with open(cache, encoding="utf-8") as f:
            raw = json.load(f)
        pe, bond = raw["pe"], raw["bond"]
        print("[离线] 从缓存读取")
    else:
        print("拉取中证800 PE(妙想)...")
        pe = fetch_pe()
        print("拉取10Y国债收益率(akshare)...")
        bond = fetch_bond()
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"pe": pe, "bond": bond}, f, ensure_ascii=False)
        print(f"[已缓存] {cache}")

    print(f"PE 采样点: {len(pe)}, 国债采样点: {len(bond)}")
    if not pe or not bond:
        print("错误：数据为空")
        return 1

    # 按共有时期对齐，并限制回看窗口
    from datetime import datetime, timedelta
    cutoff = (datetime.now() - timedelta(days=args.years * 365)).strftime("%Y-%m-%d")
    common = sorted(d for d in (set(pe) & set(bond)) if d >= cutoff)
    print(f"对齐后 {len(common)} 交易日 ({common[0]} ~ {common[-1]}, 近{args.years}年)")
    if len(common) < 30:
        print("错误：对齐样本太少")
        return 1

    erp = []
    for d in common:
        if pe[d] <= 0:
            continue
        erp.append((d, round((1.0 / pe[d] - bond[d] / 100.0) * 100, 4)))
    latest_d, latest_erp = erp[-1]
    raw_pct = percentile_rank([v for _, v in erp], latest_erp)
    # 参考面板对风险溢价用「反向分位」：ERP 越高（股票越便宜）→ 显示分位越低 → 越积极
    pct = round(100 - raw_pct, 2)
    lvl = level_of(pct)

    print("\n" + "=" * 52)
    print(f"最新日期       : {latest_d}")
    print(f"中证800 PE     : {pe[latest_d]} 倍")
    print(f"10Y国债收益率  : {bond[latest_d]}%")
    print(f"ERP = 1/PE-10Y : {latest_erp:.4f}%")
    print(f"历史样本数     : {len(erp)}")
    print(f"ERP 原始分位   : {raw_pct:.2f}%  (ERP 越高越便宜)")
    print(f"面板显示分位   : {pct:.2f}%  = 100 − 原始分位  →  {STATE[lvl]} ({COLOR[lvl]})")
    print("=" * 52)

    ref = 13.0
    print(f"\n参考面板 rp 分位: {ref}%")
    print(f"自建 rp 分位    : {pct:.2f}%")
    print(f"偏差            : {abs(pct - ref):.2f} 个百分点")

    out = {
        "meta": {
            "source": "mx-data(PE) + akshare(bond), self-built",
            "formula": "ERP = 1/PE_TTM - Y10; display_percentile = 100 - rank(ERP) [reverse indicator]",
            "latest_date": latest_d, "samples": len(erp),
            "years": args.years, "ref_percentile": ref,
            "raw_percentile": round(raw_pct, 2),
        },
        "latest": {
            "pe": pe[latest_d], "bond_yield": bond[latest_d],
            "erp_pct": latest_erp, "percentile": round(pct, 2),
            "state_level": lvl, "state": STATE[lvl], "color": COLOR[lvl],
        },
        "series": [{"date": d, "erp_pct": v} for d, v in erp],
    }
    op = os.path.join(DATA_DIR, "rp_selfbuilt.json")
    with open(op, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n已写入: {op}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
