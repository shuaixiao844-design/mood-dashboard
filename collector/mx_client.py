#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
轻量妙想 API 客户端：把 mx-data skill 的调用逻辑内联到项目，去掉本机路径硬编码。
依赖：requests（或 urllib 兜底）、环境变量 MX_APIKEY。
跨平台：Windows / Linux / GitHub Actions 通用。
"""
import os
import json
import urllib.request

BASE_URL = "https://mkapi2.dfcfs.com/finskillshub/api/claw/query"


def query(tool_query: str, timeout: int = 30) -> dict:
    api_key = os.getenv("MX_APIKEY", "")
    if not api_key:
        raise RuntimeError("MX_APIKEY 环境变量未设置")
    payload = {"toolQuery": tool_query}
    headers = {"Content-Type": "application/json", "apikey": api_key}
    try:
        import requests
        resp = requests.post(BASE_URL, headers=headers, json=payload, timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except ImportError:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(BASE_URL, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))


def find_tables(obj):
    """递归查找 dataTableDTOList，兼容多层嵌套。"""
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
