#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
상승 데쉬보드 — 정적 데이터 빌더
=================================
GitHub Pages(정적 호스팅)용 JSON을 생성합니다. Flask 백엔드 없이 동작하도록
원본 미니앱(app.py)의 수집·5축 사전적 스코어링 로직을 그대로 옮겨 담았습니다.

산출물 (repo/data/)
  live.json          전체 스냅샷(지수·수급·글로벌 선행지표·매수추천·수급선행·리포트·업종·선행온도)
  universe.json      검색용 경량 종목 인덱스(코스피·코스닥 시총 상위 + 추천/수급/리포트 종목)
  stocks/{code}.json 종목 상세(60일 차트·5축 분해·밸류·수급·MA·리포트·공시)
  manifest.json      빌드 메타(생성 시각, 상세 JSON이 존재하는 종목 코드 목록)

원천: 네이버 금융 모바일 JSON API(m.stock.naver.com), Yahoo Finance chart API
개인정보·계좌·API 키: 없음 (공개 시장 데이터만 사용)

사용:  python3 scripts/build_data.py [--out data] [--quiet]
종료 코드: 0 정상, 1 수집 실패(기존 데이터 유지 권장)
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FutTimeout

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hermes as HY          # 헤르메스(np1) 핵심 원리 브리지 — 순수 계산 모듈

# ---------------------------------------------------------------- infra
BASE = "https://m.stock.naver.com"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
HDRS = {"User-Agent": UA, "Referer": BASE + "/", "Accept": "application/json, text/plain, */*"}
UA_DESKTOP = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
YAHOO_HOSTS = ("https://query2.finance.yahoo.com", "https://query1.finance.yahoo.com")
KST = dt.timezone(dt.timedelta(hours=9))

# ---- 장기 투자 핵심 종목 (2027~2030 매크로 병목) --------------------------
# 대표님 지정 8종목. live.json 의 long_term_picks 로 내려가고,
# 전 종목이 data/stocks/{code}.json · manifest.json 에 반드시 포함됩니다.
LONG_TERM_HORIZON = "2027~2030"
LONG_TERM = [
    # 1) 전력·송전·발전 — 데이터센터 전력 병목 수혜
    {"code": "267260", "name": "HD현대일렉트릭", "group": "power", "group_label": "전력·송전·발전",
     "thesis": "북미 초고압 변압기·전력망 증설 최선호",
     "entry_hint": "단기 급등 시 눌림 분할 (3회)"},
    {"code": "298040", "name": "효성중공업", "group": "power", "group_label": "전력·송전·발전",
     "thesis": "초고압 변압기·차단기 수주 잔고 및 북미·유럽 증설 수혜",
     "entry_hint": "3분할 — 현재 1/3 · 20일선 눌림 1/3 · 수주 공시 확인 1/3"},
    {"code": "010120", "name": "LS ELECTRIC", "group": "power", "group_label": "전력·송전·발전",
     "thesis": "데이터센터 배전반·전력인프라 턴키 수혜",
     "entry_hint": "3분할 — 조정 시 1/3씩 · 실적 확인 후 마지막 1/3"},
    {"code": "034020", "name": "두산에너빌리티", "group": "power", "group_label": "전력·송전·발전",
     "thesis": "가스터빈·SMR/원전 무탄소 기저전원 수혜",
     "entry_hint": "4분할 — 수주 헤드라인 변동성 활용 · 급등분 추격 금지"},
    # 2) 정제마진·인플레 헤지 — 경유·2차 정제설비 병목
    {"code": "010950", "name": "S-Oil", "group": "refining", "group_label": "정제마진·인플레 헤지",
     "thesis": "고도화율 기반 경유·항공유 정제마진 강세 최대 레버리지",
     "entry_hint": "정제마진 저점 분할 — 3분할 · 유가 급락 구간 비중 확대"},
    {"code": "078930", "name": "GS", "group": "refining", "group_label": "정제마진·인플레 헤지",
     "thesis": "GS칼텍스 정제마진 + 발전 자회사 에너지 밸류체인",
     "entry_hint": "2~3분할 — 배당락·조정 구간 분할 · NAV 할인 축소 확인"},
    # 3) AI 코어·현금창출력 1등 — 설비투자 최전선
    {"code": "000660", "name": "SK하이닉스", "group": "ai", "group_label": "AI 코어·현금창출력 1등",
     "thesis": "HBM·서버용 고부가 메모리 독보적 지위",
     "entry_hint": "3분할 — 조정 시 1/3씩 · HBM 계약·실적 발표 전후"},
    {"code": "005930", "name": "삼성전자", "group": "ai", "group_label": "AI 코어·현금창출력 1등",
     "thesis": "AI 서버·메모리 대형주 및 현금창출력 기반 방어·반등 축",
     "entry_hint": "2분할 — 방어 축으로 비중 확보 · 지수 조정 시 추가"},
]
LONG_TERM_GROUPS = [
    {"key": "power", "label": "전력·송전·발전", "short": "전력",
     "note": "데이터센터 전력 병목 수혜"},
    {"key": "refining", "label": "정제마진·인플레 헤지", "short": "정유",
     "note": "경유·2차 정제설비 병목"},
    {"key": "ai", "label": "AI 코어·현금창출력 1등", "short": "AI코어",
     "note": "설비투자 최전선"},
]
# 미국 병행 참고 종목(메타 정보만). 국내 8종목 논거의 교차 확인용입니다.
US_THEMES = [
    {"ticker": "GEV", "name": "GE Vernova", "theme": "전력",
     "note": "가스터빈·그리드 장비 — HD현대일렉트릭·효성중공업 병행",
     "url": "https://finance.yahoo.com/quote/GEV"},
    {"ticker": "ETN", "name": "Eaton", "theme": "전력",
     "note": "데이터센터 배전·전력관리 — LS ELECTRIC 병행",
     "url": "https://finance.yahoo.com/quote/ETN"},
    {"ticker": "VRT", "name": "Vertiv", "theme": "전력",
     "note": "데이터센터 전원·냉각 — 배전 턴키 수혜 교차 확인",
     "url": "https://finance.yahoo.com/quote/VRT"},
    {"ticker": "VLO", "name": "Valero Energy", "theme": "정유",
     "note": "미국 정제마진 벤치마크 — S-Oil·GS 병행",
     "url": "https://finance.yahoo.com/quote/VLO"},
    {"ticker": "MSFT", "name": "Microsoft", "theme": "AI코어",
     "note": "AI 캐펙스 사이클 — SK하이닉스 HBM 수요 선행",
     "url": "https://finance.yahoo.com/quote/MSFT"},
    {"ticker": "GOOGL", "name": "Alphabet", "theme": "AI코어",
     "note": "AI 인프라 투자 — 메모리·서버 수요 교차 확인",
     "url": "https://finance.yahoo.com/quote/GOOGL"},
]

MAX_DETAIL = 270         # data/stocks/*.json 으로 사전 생성할 상세 종목 수(최소 250 보장)
DETAIL_WORKERS = 28      # 심층 수집 병렬도 (429 방어를 위해 24~32 유지)
HIST_KEEP_DAYS = 60      # picks_history.json 에 보관할 최대 거래일 수
UNIVERSE_PAGES = {"KOSPI": 10, "KOSDAQ": 12}

QUIET = False
RUN_STATS = {"http429": 0, "deep_fail": 0}


def log(msg):
    if not QUIET:
        print(msg, flush=True)


def now_kst():
    return dt.datetime.now(KST)


# ---------------------------------------------------------------- parsing helpers
def num(v, default=0.0):
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace("+", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else default


def pct(v, default=0.0):
    return num(v, default)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


SESSION = requests.Session()
SESSION.headers.update(HDRS)


def getj(path, timeout=6.0, tries=3):
    """네이버 금융 JSON. 429/403/503 은 Retry-After 를 존중해 짧게 백오프 후 재시도."""
    for i in range(tries):
        try:
            r = SESSION.get(BASE + path, timeout=timeout)
            if r.status_code == 200 and r.content:
                return r.json()
            if r.status_code in (429, 403, 503):
                RUN_STATS["http429"] += 1
                wait = 0.5 * (i + 1)
                ra = r.headers.get("Retry-After")
                if ra:
                    try:
                        wait = max(wait, min(3.0, float(ra)))
                    except Exception:
                        pass
                time.sleep(wait)
                continue
        except Exception:
            pass
        time.sleep(0.2 * (i + 1))
    return None


def getj_url(url, timeout=8.0, headers=None):
    try:
        r = requests.get(url, headers=headers or {"User-Agent": UA_DESKTOP,
                                                  "Accept": "application/json"}, timeout=timeout)
        if r.status_code == 200 and r.content:
            return r.json()
    except Exception:
        pass
    return None


def run_batch(ex, tasks, deadline):
    """tasks: list of (key, fn, args). Returns {key: result} for those finished by deadline."""
    futs = {}
    for key, fn, args in tasks:
        try:
            futs[ex.submit(fn, *args)] = key
        except Exception:
            pass
    out = {}
    remain = max(0.4, deadline - time.time())
    try:
        for f in as_completed(futs, timeout=remain):
            try:
                out[futs[f]] = f.result()
            except Exception:
                out[futs[f]] = None
    except FutTimeout:
        pass
    return out


# ---------------------------------------------------------------- upstream fetchers
def fetch_index(code):
    d = getj("/api/index/%s/basic" % code)
    if not d:
        return None
    return {
        "code": code,
        "name": d.get("stockName") or code,
        "value": num(d.get("closePrice")),
        "change": num(d.get("compareToPreviousClosePrice")),
        "ratio": pct(d.get("fluctuationsRatio")),
        "state": d.get("marketStatus") or "",
        "traded_at": d.get("localTradedAt") or "",
    }


def fetch_investor(market):
    d = getj("/api/index/%s/trend" % market)
    if not d:
        return None
    return {
        "market": market,
        "bizdate": d.get("bizdate"),
        "foreign": num(d.get("foreignValue")),
        "organ": num(d.get("institutionalValue")),
        "personal": num(d.get("personalValue")),
    }


# ---- 헤르메스 브리지용 수집 (지수 일별 시계열·종목별 20일 수급) ---------------
def _series_rows(raw):
    """지수 일별 캔들 → [{"d":YYYY-MM-DD, "c":종가, "v":거래량(선택)}] 최신순"""
    out = []
    for x in raw or []:
        px = num(x.get("closePrice"))
        raw_d = str(x.get("localTradedAt") or x.get("localDate") or "")
        if len(raw_d) == 8 and raw_d.isdigit():
            d = "%s-%s-%s" % (raw_d[:4], raw_d[4:6], raw_d[6:8])
        else:
            d = raw_d[:10]
        vol = num(x.get("accumulatedTradingVolume"), None) if x.get("accumulatedTradingVolume") is not None else None
        if px and len(d) == 10 and d[4] == "-":
            row = {"d": d, "c": px}
            if vol is not None and vol > 0:
                row["v"] = vol
            out.append(row)
    out.sort(key=lambda r: r["d"], reverse=True)
    return out


def fetch_index_series(code):
    """국내 지수(KOSPI·KOSDAQ) 일별 시계열 — 차트 API(거래량 포함) 우선, 실패 시 price API 대체."""
    ch = getj_url("https://api.stock.naver.com/chart/domestic/index/%s?periodType=dayCandle" % code, timeout=10)
    rows = _series_rows((ch or {}).get("priceInfos") if isinstance(ch, dict) else [])
    if len(rows) >= 30:
        return rows[:90]
    return _series_rows(getj("/api/index/%s/price?pageSize=60" % code))


def fetch_world_series(sym):
    """해외 지수(.IXIC 등) 일별 60봉 — api.stock.naver.com 경로."""
    d = getj_url("https://api.stock.naver.com/index/%s/price?pageSize=60" % sym, timeout=10)
    return _series_rows(d if isinstance(d, list) else [])


def fetch_flow20(code, days=25):
    """종목별 일별 순매수(최근 days거래일) → [{"d","f","o","p"}] 거래대금 원 단위."""
    d = getj("/api/stock/%s/trend?pageSize=%d" % (code, days))
    rows = []
    for r in d or []:
        bd = str(r.get("bizdate") or "")
        if len(bd) != 8:
            continue
        px = num(r.get("closePrice"))
        day = "%s-%s-%s" % (bd[:4], bd[4:6], bd[6:8])
        rows.append({"d": day,
                     "f": num(r.get("foreignerPureBuyQuant")) * px,
                     "o": num(r.get("organPureBuyQuant")) * px,
                     "p": num(r.get("individualPureBuyQuant")) * px})
    return rows


GLOBAL_DEF = [
    ("^GSPC", "S&P500", "지수", 1),
    ("^IXIC", "나스닥", "지수", 1),
    ("^SOX", "필라델피아 반도체", "지수", 1),
    ("^DJI", "다우", "지수", 0),
    ("ES=F", "S&P500 선물", "선물", 1),
    ("NQ=F", "나스닥 선물", "선물", 1),
    ("^VIX", "VIX 변동성", "변동성", 1),
    ("^TNX", "미 10년물 금리", "금리", 1),
    ("DX-Y.NYB", "달러인덱스", "환율", 0),
    ("KRW=X", "원/달러", "환율", 1),
    ("CL=F", "WTI 유가", "원자재", 0),
    ("^KS200", "코스피200", "지수", 0),
]


# Yahoo가 차단(429)·지연될 때 쓰는 네이버 보조 경로 (지수·환율·원자재 일부)
NAVER_GLOBAL = {
    "^GSPC": ("index", ".INX"),
    "^IXIC": ("index", ".IXIC"),
    "^DJI": ("index", ".DJI"),
    "^SOX": ("index", ".SOX"),
    "^VIX": ("index", ".VIX"),
    "^KS200": ("index", "KPI200"),
    "KRW=X": ("fx", "FX_USDKRW"),
    "CL=F": ("energy", "CLcv1"),
}

# 네이버가 다루지 않는 4종(CME 선물 2종·미 10년물 금리·달러인덱스)의 공개 대체 경로.
#  - TradingView 스캐너: 선물(CME_MINI:ES1!/NQ1!)·US10Y·DXY 모두 제공 (선물은 10분 지연 스트리밍)
#  - CNBC quote 서비스: 미국채 10년물·달러인덱스를 전일 종가와 함께 제공 (교차 검증용)
TV_GLOBAL = {
    "ES=F": ("futures", "CME_MINI:ES1!"),
    "NQ=F": ("futures", "CME_MINI:NQ1!"),
    "^TNX": ("global", "TVC:US10Y"),
    "DX-Y.NYB": ("global", "TVC:DXY"),
    "^GSPC": ("global", "TVC:SPX"),
    "^IXIC": ("global", "TVC:IXIC"),
    "^DJI": ("global", "TVC:DJI"),
    "^VIX": ("global", "TVC:VIX"),
}
CNBC_GLOBAL = {"^TNX": "US10Y", "DX-Y.NYB": ".DXY"}
GLOBAL_STATS = {"yahoo": 0, "naver": 0, "tradingview": 0, "cnbc": 0, "fail": 0}


def fetch_global_naver(sym):
    spec = NAVER_GLOBAL.get(sym)
    if not spec:
        return None
    kind, code = spec
    if kind == "index":
        d = getj_url("https://api.stock.naver.com/index/%s/basic" % code, timeout=6)
        if not isinstance(d, dict) or not d.get("closePrice"):
            d = getj("/api/index/%s/basic" % code, timeout=6)
    elif kind == "energy":
        d = getj_url("https://api.stock.naver.com/marketindex/energy/%s" % code, timeout=6)
    else:
        d = getj_url("https://api.stock.naver.com/marketindex/exchange/%s" % code, timeout=6)
        d = (d or {}).get("exchangeInfo") or None
    if not isinstance(d, dict) or not d.get("closePrice"):
        return None
    price = num(d.get("closePrice"))
    ratio = num(d.get("fluctuationsRatio"))
    if not price:
        return None
    prev = price / (1 + ratio / 100.0) if ratio else None
    return {"price": price, "prev": prev, "ratio": ratio}


def global_record(item, alt, src):
    """보조 경로가 준 값(price/ratio/prev 또는 chg)을 글로벌 지표 레코드로 정규화."""
    sym, name, kind, lead = item
    price = alt.get("price")
    if not price:
        return None
    prev = alt.get("prev") or None
    chg = alt.get("chg")
    if prev is None and chg:
        prev = price - chg          # 등락폭만 줄 때 전일값 복원 (TV는 등락폭 단위 = 지표 단위)
    ratio = alt.get("ratio")
    if ratio is None:
        ratio = ((price / prev - 1) * 100) if prev else 0.0
    bp = None
    if sym == "^TNX" and prev:
        # Yahoo ^TNX는 수익률×10 스케일, TradingView/CNBC는 수익률(%) 그대로
        bp = (price - prev) * (10 if src == "yahoo" else 100)
    return {"sym": sym, "name": name, "kind": kind, "lead": bool(lead),
            "price": round(price, 4), "prev": round(prev, 4) if prev else None,
            "ratio": round(ratio, 2), "bp": round(bp, 1) if bp is not None else None}


def _tv_scan(kind, tickers, timeout=8):
    """TradingView 스캐너 배치 조회 → {ticker: {price, ratio, chg}}"""
    url = "https://scanner.tradingview.com/%s/scan" % kind
    payload = {"symbols": {"tickers": tickers, "query": {"types": []}},
               "columns": ["close", "change", "change_abs"]}
    try:
        r = requests.post(url, json=payload, timeout=timeout,
                          headers={"User-Agent": UA_DESKTOP, "Accept": "application/json",
                                   "Content-Type": "application/json",
                                   "Referer": "https://www.tradingview.com/"})
        if r.status_code != 200 or not r.content:
            return {}
        d = r.json()
    except Exception:
        return {}
    out = {}
    for row in d.get("data") or []:
        vals = row.get("d") or []
        if len(vals) < 3 or not isinstance(vals[0], (int, float)) or not vals[0]:
            continue
        out[row.get("s")] = {"price": float(vals[0]),
                             "ratio": float(vals[1] or 0),
                             "chg": float(vals[2] or 0)}
    return out


def fetch_global_tv_missing(syms):
    """Yahoo·네이버에서 못 받은 지표를 TradingView 공개 스캐너로 보충."""
    want = [(s, TV_GLOBAL[s]) for s in syms if s in TV_GLOBAL]
    if not want:
        return {}
    got = {}
    for kind in ("futures", "global"):
        tickers = sorted({spec[1] for _, spec in want if spec[0] == kind})
        if not tickers:
            continue
        res = _tv_scan(kind, tickers)
        for s, spec in want:
            if spec[0] == kind and spec[1] in res and s not in got:
                got[s] = res[spec[1]]
    # 배치가 막힌 환경에서는 단일 심볼 조회 한 번 더
    for s, spec in want:
        if s in got:
            continue
        try:
            r = requests.get("https://scanner.tradingview.com/symbol?symbol=%s&fields=close,change,change_abs"
                             % requests.utils.quote(spec[1], safe=""), timeout=6,
                             headers={"User-Agent": UA_DESKTOP, "Accept": "application/json"})
            if r.status_code != 200:
                continue
            d = r.json()
            if isinstance(d, dict) and d.get("close"):
                got[s] = {"price": float(d["close"]), "ratio": float(d.get("change") or 0),
                          "chg": float(d.get("change_abs") or 0)}
        except Exception:
            pass
    return got


def fetch_global_cnbc_missing(syms):
    """TradingView까지 실패한 경우 CNBC quote 서비스로 미국채 10년물·달러인덱스 보충."""
    want = [(s, CNBC_GLOBAL[s]) for s in syms if s in CNBC_GLOBAL]
    if not want:
        return {}
    q = "|".join(requests.utils.quote(c, safe="") for _, c in want)
    url = ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
           "?symbols=%s&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=0" % q)
    try:
        r = requests.get(url, timeout=8, headers={"User-Agent": UA_DESKTOP,
                                                  "Accept": "application/json"})
        if r.status_code != 200 or not r.content:
            return {}
        d = r.json()
    except Exception:
        return {}
    quotes = ((d.get("FormattedQuoteResult") or {}).get("FormattedQuote") or [])
    by_code = {x.get("symbol"): x for x in quotes if x.get("code") == 0}
    out = {}
    for s, code in want:
        qd = by_code.get(code)
        if not qd:
            continue
        price = num(qd.get("last"))
        if not price:
            continue
        out[s] = {"price": price,
                  "prev": num(qd.get("previous_day_closing")) or None,
                  "ratio": num(qd.get("change_pct"), None),
                  "chg": num(qd.get("change"))}
    return out


def fetch_global_one(item):
    sym, name, kind, lead = item
    q = requests.utils.quote(sym, safe="")
    d = None
    for host in YAHOO_HOSTS:
        for attempt in range(2):
            d = getj_url("%s/v8/finance/chart/%s?range=5d&interval=1d" % (host, q))
            if d:
                break
            time.sleep(0.3 * (attempt + 1))
        if d:
            break
    price = prev = None
    ratio = None
    tnx = None
    if d:
        try:
            res = d["chart"]["result"][0]
            meta = res["meta"]
        except Exception:
            res, meta = None, None
        if meta:
            price = meta.get("regularMarketPrice")
            # range=5d 응답에서 '전일 종가'는 chartPreviousClose(5일 전)가 아니라 직전 일봉입니다.
            closes = []
            try:
                closes = [c for c in (res["indicators"]["quote"][0].get("close") or [])
                          if c is not None]
            except Exception:
                closes = []
            if len(closes) >= 2:
                prev = closes[-2]
                if price is None:
                    price = closes[-1]
            else:
                prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    if price is not None:
        GLOBAL_STATS["yahoo"] += 1
        return global_record(item, {"price": price, "prev": prev, "ratio": ratio}, "yahoo")
    alt = fetch_global_naver(sym)
    if alt:
        GLOBAL_STATS["naver"] += 1
        return global_record(item, alt, "naver")
    return None   # TradingView·CNBC 보조 경로에서 마저 채운다 (build_snapshot)


def fetch_industries():
    d = getj("/api/stocks/industry?page=1&pageSize=100")
    if not d:
        return []
    out = []
    for g in d.get("groups") or []:
        out.append({"no": g.get("no"), "name": g.get("name"), "ratio": pct(g.get("changeRate")),
                    "up": g.get("riseCount") or 0, "down": g.get("fallCount") or 0,
                    "flat": g.get("steadyCount") or 0, "total": g.get("totalCount") or 0})
    out.sort(key=lambda x: -x["ratio"])
    for i, g in enumerate(out):
        g["rank"] = i + 1
    return out


def fetch_ind_members(no):
    d = getj("/api/stocks/industry/%s?page=1&pageSize=100" % no)
    if not d:
        return []
    return [{"code": s.get("itemCode"), "name": s.get("stockName"),
             "price": num(s.get("closePrice")), "ratio": pct(s.get("fluctuationsRatio")),
             "value": num(s.get("accumulatedTradingValue"))}
            for s in (d.get("stocks") or [])]


def fetch_market_page(market, page):
    d = getj("/api/stocks/marketValue/%s?page=%d&pageSize=100" % (market, page))
    if not d:
        return []
    out = []
    for s in d.get("stocks") or []:
        vol = num(s.get("accumulatedTradingVolume"))
        px = num(s.get("closePrice"))
        out.append({
            "code": s.get("itemCode"), "name": s.get("stockName"),
            "market": "KOSPI" if market == "KOSPI" else "KOSDAQ",
            "price": px, "ratio": pct(s.get("fluctuationsRatio")),
            "volume": vol, "value": px * vol,           # 원
            "cap": num(s.get("marketValue")) * 1e8,     # marketValue 단위: 억원
            "traded_at": s.get("localTradedAt") or "",
        })
    return out


def fetch_research_list(size=50):
    d = getj("/api/research/company?page=1&pageSize=%d" % size)
    if not d or not isinstance(d, list):
        return []
    out = []
    for r in d:
        out.append({"code": r.get("itemCode"), "name": r.get("itemName"),
                    "rid": r.get("researchId"), "title": r.get("title"),
                    "broker": r.get("brokerName"), "date": r.get("writeDate"),
                    "read": num(r.get("readCount"))})
    return out


def fetch_research_detail(rid):
    d = getj("/api/research/company/%s" % rid)
    if not d:
        return None
    c = d.get("researchContent") or {}
    return {"rid": c.get("researchId"), "code": c.get("itemCode"), "name": c.get("itemName"),
            "title": c.get("title"), "broker": c.get("brokerName"), "date": c.get("writeDate"),
            "goal": num(c.get("goalPrice")), "opinion": c.get("opinion") or "",
            "price_at": num(c.get("priceAtWriteDate"))}


def fetch_stock_deep(code):
    integ = getj("/api/stock/%s/integration" % code)
    candles = getj("/api/stock/%s/price?pageSize=60" % code)
    return integ, candles


def fetch_disclosure(code):
    return getj("/api/stock/%s/disclosure" % code) or []


def fetch_basic(code):
    d = getj("/api/stock/%s/basic" % code)
    if not d:
        return None
    return {"code": code, "name": d.get("stockName"), "price": num(d.get("closePrice")),
            "ratio": pct(d.get("fluctuationsRatio")), "state": d.get("marketStatus"),
            "traded_at": d.get("localTradedAt")}


# ---------------------------------------------------------------- universe helpers
FUND_BRANDS = ("KODEX", "TIGER", "ARIRANG", "KBSTAR", "ACE", "SOL", "HANARO", "PLUS", "KOSEF",
               "TIMEFOLIO", "RISE", "WON", "BNK", "히어로즈", "마이다스", "파워", "ETN", "ETF")


def is_fund(name):
    n = (name or "").upper().replace(" ", "")
    if any(n.startswith(b) for b in FUND_BRANDS):
        return True
    if "레버리지" in name or "인버스" in name or "스팩" in name or "ETF" in n or "ETN" in n:
        return True
    return False


def is_preferred(name):
    return bool(re.search(r"\d?우B?$", (name or "").strip())) or "우(전환)" in (name or "")


# ---------------------------------------------------------------- scoring
def parse_integ(integ):
    """integration payload -> flat dict of numbers"""
    if not isinstance(integ, dict):
        return {}
    info = {}
    for it in integ.get("totalInfos") or []:
        info[it.get("code")] = it.get("value")
    return {
        "per": num(info.get("per")), "pbr": num(info.get("pbr")),
        "div": num(info.get("dividendYieldRatio")), "eps": num(info.get("eps")),
        "bps": num(info.get("bps")), "cnsPer": num(info.get("cnsPer")),
        "cnsEps": num(info.get("cnsEps")), "high52": num(info.get("highPriceOf52Weeks")),
        "low52": num(info.get("lowPriceOf52Weeks")), "foreignRate": num(info.get("foreignRate")),
        "trend": integ.get("dealTrendInfos") or [],
    }


def closes_of(candles):
    if not isinstance(candles, list):
        return []
    out = []
    for c in candles:
        p = num(c.get("closePrice"))
        if p:
            out.append(p)
    return out


def vols_of(candles):
    if not isinstance(candles, list):
        return []
    return [num(c.get("accumulatedTradingVolume")) for c in candles]


def supply_block(trend):
    """returns (score, info, tags, risks)"""
    tags, risks = [], []
    if not trend:
        return 7, {"f3": 0, "o3": 0, "f5": 0, "o5": 0, "days": 0, "strength": 0}, tags, risks
    tr = sorted(trend, key=lambda x: str(x.get("bizdate") or ""), reverse=True)[:5]
    f = [num(x.get("foreignerPureBuyQuant")) for x in tr]
    o = [num(x.get("organPureBuyQuant")) for x in tr]
    v = [num(x.get("accumulatedTradingVolume")) for x in tr]
    f3, o3 = sum(f[:3]), sum(o[:3])
    v3avg = mean(v[:3]) or 0
    strength = (f3 + o3) / (v3avg * 3) if v3avg else 0
    pts = 0
    if f3 > 0:
        pts += 5
    if o3 > 0:
        pts += 4
    if f3 > 0 and o3 > 0:
        pts += 3
    if strength >= 0.10:
        pts += 8
    elif strength >= 0.05:
        pts += 6
    elif strength >= 0.02:
        pts += 4
    elif strength >= 0.005:
        pts += 2
    streak = 0
    for i in range(len(f)):
        if f[i] > 0 and o[i] > 0:
            streak += 1
        else:
            break
    if streak >= 3:
        pts += 5
    elif streak >= 2:
        pts += 3
    elif streak >= 1:
        pts += 1
    if streak >= 2:
        tags.append("외인·기관 동반매집 %d일" % streak)
    elif f3 > 0 and f[0] > 0:
        tags.append("외국인 순매수 유입")
    if strength >= 0.08:
        tags.append("순매수 강도 %.0f%%" % (strength * 100))
    if o3 < 0 and (o3 / (v3avg * 3) if v3avg else 0) < -0.03:
        risks.append("기관 3일 순매도")
    if f3 < 0 and (f3 / (v3avg * 3) if v3avg else 0) < -0.03:
        risks.append("외국인 3일 순매도")
    return min(25, pts), {"f3": f3, "o3": o3, "f5": sum(f), "o5": sum(o),
                          "days": streak, "strength": round(strength, 4)}, tags, risks


def report_block(rep, price, today):
    tags, risks = [], []
    if not rep or not rep.get("goal") or not price:
        return 0, None, tags, risks
    upside = rep["goal"] / price - 1
    base = clamp(upside / 0.30 * 14, 0, 14)
    days = 99
    try:
        days = (today - dt.date.fromisoformat(rep["date"])).days
    except Exception:
        pass
    rec_b = 4 if days <= 3 else 3 if days <= 7 else 1 if days <= 14 else 0
    op = 2 if ("buy" in (rep.get("opinion") or "").lower() or "매수" in (rep.get("opinion") or "")
               or "strong" in (rep.get("opinion") or "").lower()) else 0
    if upside >= 0.10:
        tags.append("목표가 +%.0f%% 여력" % (upside * 100))
    if days <= 3:
        tags.append("%s 신규 리포트" % rep.get("broker", ""))
    if upside < 0.05:
        risks.append("목표가 여력 %.0f%%로 제한" % (upside * 100))
    if days > 21:
        risks.append("리포트 경과 %d일" % days)
    info = {"goal": rep["goal"], "upside": round(upside * 100, 1), "opinion": rep.get("opinion") or "",
            "broker": rep.get("broker"), "date": rep.get("date"), "title": rep.get("title"),
            "days": days}
    return min(20, round(base + rec_b + op, 1)), info, tags, risks


def tech_block(closes, vols, price, high52):
    tags, risks = [], []
    if len(closes) < 25:
        return 6, {"ma5": None, "ma20": None, "ma60": None, "vr": None, "pos": None}, tags, risks
    ma5 = mean(closes[:5])
    ma20 = mean(closes[:20])
    ma60 = mean(closes[:60]) if len(closes) >= 55 else mean(closes)
    conv = None
    if ma5 and ma20 and ma60:
        ms = [ma5, ma20, ma60]
        conv = (max(ms) - min(ms)) / (mean(ms) or 1)
    pts = 0
    if conv is not None:
        if conv <= 0.015:
            pts += 7
        elif conv <= 0.03:
            pts += 5
        elif conv <= 0.05:
            pts += 3
        elif conv <= 0.08:
            pts += 1
    d20 = price / ma20 - 1 if ma20 else 0
    d60 = price / ma60 - 1 if ma60 else 0
    if -0.01 <= d20 <= 0.03:
        pts += 6
        tags.append("MA20 돌파 임박")
    elif -0.01 <= d60 <= 0.03:
        pts += 5
        tags.append("60일선 지지선 근접")
    elif 0.03 < d20 <= 0.08:
        pts += 3
    elif -0.03 <= d20 < -0.01:
        pts += 1
    if conv is not None and conv <= 0.03:
        tags.append("이동평균 수렴")
    if ma20 and ma60 and price > ma20 > ma60:
        pts += 3
    elif ma20 and ma60 and ma20 > ma60:
        pts += 2
    v5 = mean(vols[1:6]) if len(vols) > 5 else None
    vr = (vols[0] / v5) if (v5 and vols) else None
    if vr is not None:
        if vr >= 1.6:
            pts += 5
            tags.append("거래대금 %.1f배 급증" % vr)
        elif vr >= 1.25:
            pts += 4
            tags.append("거래대금 %.1f배 점증" % vr)
        elif vr >= 1.05:
            pts += 2
    pos = (price / high52) if high52 else None
    if pos is not None:
        if 0.70 <= pos <= 0.93:
            pts += 4
            tags.append("고점 대비 %d%% 조정 자리" % round((1 - pos) * 100))
        elif 0.93 < pos < 1.0:
            pts += 1
        if pos > 0.97:
            risks.append("52주 최고가 -%d%% 근접" % round((1 - pos) * 100))
    if vr is not None and vr < 0.65:
        risks.append("거래대금 5일 평균 하회")
    if d20 > 0.12:
        risks.append("단기 이격 과대(+%.0f%%)" % (d20 * 100))
    return min(25, pts), {"ma5": round(ma5, 1) if ma5 else None, "ma20": round(ma20, 1) if ma20 else None,
                          "ma60": round(ma60, 1) if ma60 else None,
                          "vr": round(vr, 2) if vr else None, "pos": round(pos, 3) if pos else None,
                          "d20": round(d20 * 100, 1)}, tags, risks


def industry_block(ind, ratio):
    tags, risks = [], []
    if not ind:
        return 6, tags, risks
    total = ind.get("gcnt") or ind.get("total") or 1
    rank = ind.get("rank") or total
    pctile = rank / total
    ir = ind.get("ratio") or 0
    if pctile <= 0.15:
        lag = ir - ratio
        if lag >= 2:
            pts = 14
        elif lag >= 0.5:
            pts = 11
        elif lag >= -1.5:
            pts = 8
        else:
            pts = 4
            risks.append("업종 내 선두(추격 주의)")
        if lag >= 0.5:
            tags.append("%s 후발 순환매" % ind.get("name"))
        else:
            tags.append("%s 주도 업종" % ind.get("name"))
    elif pctile <= 0.45:
        pts = 7
    else:
        pts = 3
        if ratio > 2:
            pts += 2
    return min(15, pts), tags, risks


def value_block(val):
    tags, risks = [], []
    per, pbr, div, cns = val.get("per", 0), val.get("pbr", 0), val.get("div", 0), val.get("cnsPer", 0)
    pts = 0
    if 0 < per <= 8:
        pts += 7
        tags.append("PER %.1f배 저평가" % per)
    elif 0 < per <= 12:
        pts += 5
    elif 0 < per <= 18:
        pts += 3
    elif 0 < per <= 30:
        pts += 1
    if 0 < pbr <= 1:
        pts += 4
        tags.append("PBR %.2f배" % pbr)
    elif 0 < pbr <= 2:
        pts += 2
    elif 0 < pbr <= 3:
        pts += 1
    if div >= 3:
        pts += 3
        tags.append("배당 %.1f%%" % div)
    elif div >= 1.5:
        pts += 2
    if per and cns and cns < per * 0.85:
        pts += 2
        tags.append("추정이익 개선")
    if per >= 60:
        risks.append("PER %.0f배 부담" % per)
    if per <= 0:
        risks.append("적자(이익 없음)")
    return min(15, pts), tags, risks


def score_stock(rec):
    price = rec["price"]
    today = rec["today"]
    integ = rec.get("integ") or {}
    val = parse_integ(integ)
    closes = rec.get("closes") or []
    vols = rec.get("vols") or []
    s1, sup, t1, r1 = supply_block(val.get("trend"))
    s2, rep, t2, r2 = report_block(rec.get("report"), price, today)
    s3, tech, t3, r3 = tech_block(closes, vols, price, val.get("high52") or 0)
    s4, t4, r4 = industry_block(rec.get("ind"), rec.get("ratio", 0))
    s5, t5, r5 = value_block(val)

    total = s1 + s2 + s3 + s4 + s5
    risks = r1 + r2 + r3 + r4 + r5
    # 사후 급등 · 유동성 감점
    if rec.get("ratio", 0) >= 8:
        total -= 10
        risks.insert(0, "당일 +%.1f%% 단기 과열" % rec["ratio"])
    if val.get("high52") and price / val["high52"] > 0.97:
        total -= 4
    if rec.get("value", 0) and rec["value"] < 10e8:
        total -= 6
        risks.append("거래대금 10억 미만")
    if rec.get("cap", 0) and rec["cap"] < 1000e8:
        total -= 5
        risks.append("시총 %.0f억 소형주" % (rec["cap"] / 1e8))
    total = int(round(clamp(total, 0, 100)))

    tags = []
    for t in (t1 + t2 + t3 + t4 + t5):
        if t and t not in tags:
            tags.append(t)
    why_parts = []
    if sup.get("days"):
        why_parts.append("외국인·기관 %d일 연속 동반 순매수" % sup["days"])
    elif sup.get("strength", 0) >= 0.06:
        why_parts.append("3일 외인+기관 순매수 = 거래량의 %.0f%%" % (sup["strength"] * 100))
    if rep:
        why_parts.append("증권사 목표가 %s원(+%.0f%%)" % (format(int(rep["goal"]), ","), rep["upside"]))
    if tech.get("d20") is not None and -1 <= tech["d20"] <= 3:
        why_parts.append("MA20 %+.1f%% 위치로 돌파 직전" % tech["d20"])
    if rec.get("ind") and rec["ind"].get("ratio") is not None:
        why_parts.append("%s 업종 %+.2f%% 대비 %+.2f%%" %
                         (rec["ind"]["name"], rec["ind"]["ratio"], rec.get("ratio", 0)))
    if why_parts:
        why = " · ".join(why_parts[:3])
    elif tags:
        why = " · ".join(tags[:2])
    else:
        why = "정량 신호가 중립 구간입니다."
    band = "강한 선행" if total >= 65 else "선행 신호" if total >= 50 else "관찰" if total >= 38 else "약함"
    return {
        "score": total, "band": band,
        "parts": {"supply": s1, "report": s2, "tech": s3, "industry": s4, "value": s5},
        "tags": tags[:4], "risks": risks[:3], "why": why,
        "supply": sup, "report": rep, "tech": tech,
        "val": {k: val.get(k) for k in ("per", "pbr", "div", "cnsPer", "high52", "low52", "foreignRate")},
    }


# ---------------------------------------------------------------- 익일 공략 후보
# 당일 종가 기준 '사전적 선행 신호'로 내일(익일) 대응 후보를 고릅니다.
#   5축 스코어(수급·리포트·기술·업종·밸류) 기반
#   + 당일 외인/기관 동반 순매수·연속 순매수 가중
#   + 과열 추격 배제(당일 급등·20일선 이격·52주 고점 근접 감점, 눌림/돌파 초기 우대)
#   + 리포트 목표가 괴리율

def next_trading_day(d):
    x = d
    for _ in range(10):
        x = x + dt.timedelta(days=1)
        if x.weekday() < 5:
            return x
    return None


def tomorrow_points(x, sup, rep, tech):
    """5축 스코어 위에 익일 대응 가중치를 더한 0~100 점수"""
    pts = 0.0
    f3, o3 = sup.get("f3") or 0, sup.get("o3") or 0
    days = sup.get("days") or 0
    strength = sup.get("strength") or 0
    ratio = x.get("ratio") or 0
    d20 = tech.get("d20")
    pos = tech.get("pos")

    # 1) 수급: 동반 순매수·연속성·강도
    if f3 > 0 and o3 > 0:
        pts += 8
    elif f3 > 0 or o3 > 0:
        pts += 3
    if days >= 3:
        pts += 7
    elif days == 2:
        pts += 5
    elif days == 1:
        pts += 2
    if strength >= 0.08:
        pts += 4
    elif strength >= 0.04:
        pts += 2

    # 2) 과열 추격 배제 / 눌림목·돌파 초기 우대
    if ratio >= 6:
        pts -= 12
    elif ratio >= 4:
        pts -= 7
    elif ratio >= 2.5:
        pts -= 3
    elif ratio <= 0:
        pts += 3
    if d20 is not None:
        if d20 > 12:
            pts -= 10
        elif d20 > 7:
            pts -= 6
        elif -2 <= d20 <= 2:
            pts += 5
        elif d20 < -6:
            pts -= 4
    if pos is not None:
        if pos >= 0.99:
            pts -= 6
        elif pos >= 0.95:
            pts -= 3
        elif 0.75 <= pos <= 0.92:
            pts += 3

    # 3) 목표가 괴리율
    if rep and rep.get("upside") is not None:
        up = rep["upside"]
        if up >= 30:
            pts += 6
        elif up >= 18:
            pts += 5
        elif up >= 10:
            pts += 3
        elif up < 3:
            pts -= 3
        if (rep.get("days") if rep.get("days") is not None else 99) <= 5:
            pts += 3

    # 4) 유동성·규모
    if (x.get("value") or 0) >= 300:
        pts += 3
    elif (x.get("value") or 0) >= 100:
        pts += 1
    if (x.get("cap") or 0) < 1500:
        pts -= 3

    total = (x.get("score") or 0) * 0.65 + 20 + pts * 1.4
    return round(clamp(total, 0, 99), 1)


def tomorrow_reason(x, sup, rep):
    parts = []
    f3, o3 = sup.get("f3") or 0, sup.get("o3") or 0
    days = sup.get("days") or 0
    strength = sup.get("strength") or 0
    if days >= 2:
        parts.append("외인·기관 %d일 연속 동반 순매수" % days)
    elif f3 > 0 and o3 > 0:
        parts.append("당일 외인·기관 동반 순매수")
    elif f3 > 0:
        parts.append("외국인 순매수 유입")
    elif o3 > 0:
        parts.append("기관 순매수 유입")
    if strength >= 0.05:
        parts.append("순매수 강도 거래량의 %.0f%%" % (strength * 100))
    t = x.get("tech") or {}
    d20 = t.get("d20")
    if d20 is not None and -2 <= d20 <= 2:
        parts.append("20일선 부근 눌림 자리")
    elif d20 is not None and 2 < d20 <= 7:
        parts.append("20일선 돌파 초기(%+.1f%%)" % d20)
    if rep and rep.get("upside") is not None and rep["upside"] >= 10:
        parts.append("%s 목표가 %+.0f%% 여력" % (rep.get("broker") or "증권사", rep["upside"]))
    if not parts:
        parts = [x.get("why") or "5축 신호 상위"]
    return " · ".join(parts[:3])


def tomorrow_strategy(x, sup):
    t = x.get("tech") or {}
    d20 = t.get("d20")
    pos = t.get("pos")
    ratio = x.get("ratio") or 0
    days = sup.get("days") or 0
    if ratio <= -2.5:
        return "시초 반등 확인 후 진입 — 약세 지속이면 관망"
    if d20 is not None and d20 <= -3:
        return "20일선 아래 — 반등 확인 후 소량 진입"
    if d20 is not None and d20 <= 0:
        return "눌림목 분할 — 20일선 지지 확인 후 매수"
    if d20 is not None and d20 <= 3:
        return "MA20 돌파 확인 — 시초가가 20일선 위에서 지지되면 진입"
    if pos is not None and pos >= 0.93 and (d20 is None or d20 <= 7):
        return "전고점 돌파 확인 매수 — 돌파 실패 시 당일 청산"
    if d20 is not None and d20 <= 7:
        return "시초 -1% 눌림 지정가 분할"
    if d20 is not None and d20 <= 12:
        return "시초 갭 추격 금지 — 20일선 회귀 시 분할"
    if d20 is not None:
        return "장 초반 관망 — 2차 눌림(전일 종가 부근)만 분할"
    if days >= 2:
        return "시초 강세 추격보다 10시 이후 눌림 분할"
    return "시초가 5분 관망 후 분할 진입"


def tomorrow_target(x, rep):
    price = x.get("price") or 0
    if rep and rep.get("goal"):
        return "리포트 목표가 %s원 (%+.1f%%)" % (format(int(rep["goal"]), ","),
                                                rep.get("upside") or 0)
    high52 = (x.get("val") or {}).get("high52")
    if high52 and price:
        return "52주 고점 %s원 (%+.1f%%)" % (format(int(round(high52)), ","),
                                             (high52 / price - 1) * 100)
    ma20 = (x.get("tech") or {}).get("ma20")
    if ma20:
        return "MA20 %s원 회복 시 1차 목표" % format(int(round(ma20)), ",")
    return "리포트·저항 없음 · 단기 상승분 익절"


def tomorrow_risk(x, sup, rep):
    t = x.get("tech") or {}
    d20 = t.get("d20")
    pos = t.get("pos")
    ratio = x.get("ratio") or 0
    if d20 is not None and d20 > 8:
        return "20일선 %+.1f%% 이격 — 추격 시 되돌림 위험" % d20
    if pos is not None and pos >= 0.97:
        return "52주 최고가 근접 — 돌파 실패 시 급락 위험"
    if ratio >= 3:
        return "당일 %+.1f%% 상승분 반납 가능" % ratio
    if rep and rep.get("upside") is not None and rep["upside"] < 5:
        return "목표가 여력 %.0f%%로 제한" % rep["upside"]
    keys = ("이격", "과열", "반납", "여력", "순매도", "거래대금", "최고가", "이탈")
    for r in (x.get("risks") or []):
        if any(k in r for k in keys):
            return r
    if d20 is not None and d20 > 7:
        return "20일선 %+.1f%% 이격 — 추격 시 되돌림 위험" % d20
    if (sup.get("days") or 0) >= 2:
        return "연속 순매수 끊기면 탄력 둔화"
    if not (sup.get("days") or 0):
        return "연속 매수세 미확인 — 시초 수급 재확인"
    return "외인·기관 순매수 중단 시 모멘텀 약화"


def build_tomorrow_picks(scored, now, sess_state, limit=7):
    """당일 종가 기준 익일 공략 후보 5~7종목"""
    def ok_supply(sup):
        f3, o3 = sup.get("f3") or 0, sup.get("o3") or 0
        return ((f3 > 0 and o3 > 0) or (sup.get("days") or 0) >= 2
                or (f3 > 0 and (sup.get("strength") or 0) >= 0.02))

    pool = []
    for x in scored:
        sup = x.get("supply") or {}
        tech = x.get("tech") or {}
        if (x.get("price") or 0) <= 0:
            continue
        if (x.get("ratio") or 0) >= 6:      # 당일 급등 과열 제외
            continue
        if tech.get("d20") is not None and tech["d20"] > 18:   # 20일선 이격 과대 제외
            continue
        pool.append(x)

    tiers = [
        lambda x: ok_supply(x.get("supply") or {}) and (x.get("value") or 0) >= 30,
        lambda x: ok_supply(x.get("supply") or {}) and (x.get("value") or 0) >= 10,
        lambda x: ok_supply(x.get("supply") or {}),
        lambda x: (x.get("supply") or {}).get("f3", 0) > 0,
        lambda x: True,
    ]
    chosen = []
    seen = set()
    ind_used = {}
    for test in tiers:
        for x in pool:
            if len(chosen) >= limit:
                break
            if x["code"] in seen or not test(x):
                continue
            ind = ((x.get("ind") or {}).get("name") or x.get("market") or "-")
            if ind_used.get(ind, 0) >= 2:      # 같은 업종 2종목까지만
                continue
            chosen.append(x)
            seen.add(x["code"])
            ind_used[ind] = ind_used.get(ind, 0) + 1
        if len(chosen) >= 5:
            break

    items = []
    for x in chosen:
        sup = x.get("supply") or {}
        rep = x.get("report")
        items.append({
            "code": x["code"], "name": x["name"], "market": x.get("market") or "",
            "price": x.get("price"), "change_pct": x.get("ratio"),
            "score": tomorrow_points(x, sup, rep, x.get("tech") or {}),
            "alpha": x.get("score"),
            "ind": (x.get("ind") or {}).get("name"),
            "supply_days": sup.get("days") or 0,
            "upside": (rep or {}).get("upside"),
            "reason": tomorrow_reason(x, sup, rep),
            "strategy": tomorrow_strategy(x, sup),
            "target_hint": tomorrow_target(x, rep),
            "risk": tomorrow_risk(x, sup, rep),
        })
    items.sort(key=lambda z: -z["score"])
    strong = [z for z in items if z["score"] >= 50]
    if len(strong) >= 5:
        items = strong[:limit]
    for i, z in enumerate(items):
        z["rank"] = i + 1

    tgt = next_trading_day(now.date())
    after_close = sess_state in ("AFTER", "CLOSED")
    if after_close:
        note = ("당일 종가·수급 확정 기준입니다. 익일 시초가 갭이 크면 추격하지 말고 "
                "제시한 공략 위치까지 기다리는 것을 전제로 한 후보입니다.")
        mode = "CLOSE"
    else:
        note = ("장중 잠정 기준입니다. 마감 수급(15:30)이 확정되면 후보와 점수가 다시 계산됩니다.")
        mode = "LIVE"
    return {
        "ok": len(items) >= 3,
        "mode": mode,
        "after_close": after_close,
        "base_date": now.date().isoformat(),
        "base_date_label": now.strftime("%m/%d"),
        "target_date": tgt.isoformat() if tgt else "",
        "target_date_label": tgt.strftime("%m/%d") if tgt else "",
        "label": "내일 투자 추천 종목" if after_close else "익일·단기 주목 후보",
        "note": note,
        "basis": "5축 스코어 + 당일 외인·기관 동반/연속 순매수 + 과열 추격 배제 + 목표가 괴리율",
        "items": items,
    }


# ---------------------------------------------------------------- pipeline
def session_info(now):
    wd = now.weekday()
    t = now.hour * 60 + now.minute
    if wd < 5 and 9 * 60 <= t < 15 * 60 + 30:
        return "OPEN", "정규장 진행 중"
    if wd < 5 and 8 * 60 + 30 <= t < 9 * 60:
        return "PRE", "장 개시 전"
    if wd < 5 and 15 * 60 + 30 <= t < 18 * 60:
        return "AFTER", "정규장 마감 (시간외)"
    return "CLOSED", "장 마감"


def next_open_label(now):
    d = now
    for _ in range(9):
        d = d + dt.timedelta(days=1)
        if d.weekday() < 5:
            return d.strftime("%m/%d") + " 09:00 개장"
    return ""


def pick_candidates(universe):
    cand = []
    for s in universe:
        if is_fund(s["name"]) or is_preferred(s["name"]):
            continue
        if s["price"] <= 0 or s["value"] <= 0:
            continue
        cand.append(s)
    # 사전적 조건: 이미 급등한 종목은 후보에서 제외
    cand = [c for c in cand if -8 <= c["ratio"] <= 8]
    cand = [c for c in cand if c["value"] >= 8e8]
    cand.sort(key=lambda x: -(x["value"] ** 0.5) * (1 + min(x["cap"], 3e13) / 3e13))
    return cand[:60]


def spark_points(closes):
    if not closes:
        return []
    mx, mn = max(closes), min(closes)
    rng = (mx - mn) or 1
    pts = [int(round((mx - c) / rng * 100)) for c in reversed(closes)]
    return pts


def compute_regime(globals_, investors, breadth, indices):
    gm = {g["sym"]: g for g in globals_}
    s = 50.0
    drivers = []

    def g(name):
        return gm.get(name, {}).get("ratio")

    if g("^SOX") is not None:
        s += clamp(g("^SOX") * 2.0, -18, 18)
        drivers.append(("필라 반도체 %+.1f%%" % g("^SOX"), g("^SOX")))
    if g("NQ=F") is not None:
        s += clamp(g("NQ=F") * 1.8, -14, 14)
        drivers.append(("나스닥 선물 %+.1f%%" % g("NQ=F"), g("NQ=F")))
    if g("^IXIC") is not None and g("NQ=F") is None:
        s += clamp(g("^IXIC") * 1.5, -14, 14)
        drivers.append(("나스닥 %+.1f%%" % g("^IXIC"), g("^IXIC")))
    if g("KRW=X") is not None:
        s += clamp(-g("KRW=X") * 6, -8, 8)
        drivers.append(("원/달러 %+.1f%% (원화%s)" % (g("KRW=X"), "강세" if g("KRW=X") < 0 else "약세"),
                        -g("KRW=X")))
    vix = gm.get("^VIX", {}).get("price")
    if vix:
        if vix < 15:
            s += 10
        elif vix < 20:
            s += 5
        elif vix < 26:
            s -= 2
        else:
            s -= 12
        drivers.append(("VIX %.1f" % vix, 20 - vix))
    if breadth.get("total"):
        upr = breadth["up"] / breadth["total"]
        s += (upr - 0.5) * 26
        drivers.append(("상승 종목 비중 %.0f%%" % (upr * 100), (upr - 0.5) * 100))
    net = sum(i.get("foreign", 0) + i.get("organ", 0) for i in investors) if investors else 0
    if investors:
        s += clamp(net / 6000, -8, 8)
        drivers.append(("외인+기관 순매수 %+.0f억" % net, net / 1000))
    s = int(round(clamp(s, 0, 100)))
    if s >= 68:
        label = "우호적"
    elif s >= 56:
        label = "완만한 우호"
    elif s >= 45:
        label = "중립"
    elif s >= 34:
        label = "경계"
    else:
        label = "위험회피"
    drivers.sort(key=lambda x: -abs(x[1]))
    return {"score": s, "label": label, "drivers": [d[0] for d in drivers[:5]],
            "basis": "글로벌 야간·환율·변동성·수급·시장 폭 단순 가중 (참고용)"}


# ---------------------------------------------------------------- 헤르메스(np1) 브리지
HERMES_VERSION = "hermes-bridge-1"


def index_ret60(idx_series):
    """지수별 60거래일 수익률(상대강도 기준)."""
    out = {}
    for k, rows in (idx_series or {}).items():
        s = [r["c"] for r in (rows or [])]
        out[k] = HY.ret_pct(s, min(59, len(s) - 1)) if len(s) > 20 else None
    return out


def hermes_bridge(globals_, investors, breadth, idx_series, flow_rows, industries):
    """np1-macro-forecast의 4국면·급변동 경보·수급 다이버전스·투자 행동 브리지를
    대시보드 지표로 계산한다(KOSPI·KOSDAQ·NASDAQ)."""
    gm = {g["sym"]: g for g in globals_ if g}
    vix = (gm.get("^VIX") or {}).get("price")
    upr = (breadth.get("up", 0) / breadth["total"]) if breadth.get("total") else None

    def series(key):
        return [p["c"] for p in (idx_series.get(key) or [])]

    markets = []
    for code, label, key in (("KOSPI", "코스피", "KOSPI"), ("NASDAQ", "나스닥", "IXIC"),
                             ("KOSDAQ", "코스닥", "KOSDAQ")):
        mp = HY.market_phase(series(key), vix=vix, up_ratio=(upr if code != "NASDAQ" else None))
        mp["code"] = code
        mp["label"] = label
        mp["close"] = series(key)[0] if series(key) else None
        markets.append(mp)

    primary = next((m for m in markets if m.get("ok")), markets[0])
    phase = primary.get("phase")
    div = HY.flow_divergence(flow_rows) if flow_rows else None
    hints = HY.sector_hints(gm, industries, phase) if phase else []

    # 투자 행동 브리지 3줄 (np1-macro-forecast §2)
    tone_note = ""
    if primary.get("ok"):
        tone_note = "%s 국면 · %s · %s" % (primary.get("short"),
                                          ("60일 낙폭 %+.1f%%" % primary["dd60"]) if primary.get("dd60") is not None else "낙폭 확인 불가",
                                          ("변동성 %.0f%%" % primary["vol20_ann"]) if primary.get("vol20_ann") is not None else "변동성 확인 불가")
    bridge = [
        {"k": "주식 비중 톤", "v": primary.get("tone") or "확인 불가", "note": tone_note},
        {"k": "매크로 섹터",
         "v": ", ".join(h["name"] for h in hints) if hints else "해당 없음",
         "note": hints[0]["reason"] if hints else "금리·달러·유가 변화가 작아 업종을 고르지 않음"},
        {"k": "경계 이벤트", "v": "확인 필요",
         "note": "FOMC·CPI·고용 캘린더 미연결 — 대표님 캘린더 기준으로 확인 필요"},
    ]

    return {
        "version": HERMES_VERSION,
        "primary": primary.get("code"),
        "market": primary,
        "markets": markets,
        "flow": div,
        "sectors": hints,
        "bridge": bridge,
        "basis": ("헤르메스 np1-macro-forecast 국면·경보·수급 다이버전스 규칙을 상승 데쉬보드 지표로 적용. "
                  "수급 누적은 시총 상위 20종목 순매수 거래대금 합산(시장 전체 대체 지표)입니다."),
        "disclaimer": "정량 신호이며 매수 권유가 아닙니다. 판단과 책임은 이용자에게 있습니다.",
    }


def hermes_stock(candles, price, high52, bench_ret60):
    """종목 1개의 R-179 v4 눌림목 신호 + VCP 돌파 + 1R 사이징."""
    bars = HY.bars_of(candles)
    pull = HY.pullback_signal(bars, price=price, high52=(high52 or None), bench_ret60=bench_ret60)
    return bars, pull


def hermes_attach(item, sc, pull, bars, supply_days, price=None):
    """종목 항목에 3단계 판정·신호 등급·낙폭 등급·VCP·1R 사이징을 붙인다."""
    vd = HY.verdict(sc["score"], sc["parts"], pull, None, sc.get("risks") or [],
                    supply_days=supply_days, bars=len(bars))
    px = price or item.get("price") or (bars[0]["c"] if bars else None)
    vcp = HY.vcp_breakout_signal(bars, price=px)
    plan = HY.position_plan(px, stop=pull.get("stop"), target=pull.get("target"))
    return {"pull": {k: pull.get(k) for k in ("ok", "score", "label", "badge", "stage", "line", "fails",
                                              "d20", "dd60", "vol_shrink", "rr", "rs60_rel",
                                              "stop", "target", "basis")},
            "checks": pull.get("checks") or [],
            "verdict": vd,
            "vcp": {k: vcp.get(k) for k in ("ok", "score", "stage", "badge", "tightness",
                                            "range5_pct", "near_high20", "high20",
                                            "vol_dry", "breakout_now", "line", "checks")},
            "plan": plan,
            "cycle": HY.drawdown_grade(pull.get("dd60"))}


# ---------------------------------------------------------------- 추천 이력 · 사후 검증
HIST_SUBDIR = "history"
HIST_NAME = "picks_history.json"


def history_path(out_dir):
    """--out 미지정 시에도 저장소 data/ 를 가리킨다(cwd에 따라 이력이 초기화되는 것 방지)."""
    if not out_dir:
        out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    return os.path.join(out_dir, HIST_SUBDIR, HIST_NAME)


def load_picks_history(out_dir):
    """data/history/picks_history.json 로드. 파일이 없으면 빈 구조.
    파일은 있는데 읽거나 해석할 수 없으면 예외를 올려 빌드를 중단한다
    (빈 히스토리로 덮어써 누적 기록을 잃는 것보다 실패가 낫다)."""
    p = history_path(out_dir)
    if not os.path.exists(p):
        return {"ok": True, "version": 1, "days": {}}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        raise RuntimeError("picks_history.json 읽기 실패(%s) — 덮어쓰지 않고 중단" % e)
    if not (isinstance(d, dict) and isinstance(d.get("days"), dict)):
        raise RuntimeError("picks_history.json 구조 이상 — 덮어쓰지 않고 중단: %s" % p)
    return d


def record_picks_history(hist, snap, now, sess_state, trading_date):
    """장 마감 이후(15:30~) 당일(base_date) 종가 기준 추천을 idempotent하게 기록.
    - 대상: tomorrow_picks 전체 + picks Top5
    - 이미 당일 기록이 있으면 종목·순위는 유지하고 종가(last_close)만 최신값으로 보정
    """
    if now.weekday() >= 5:
        return False
    if sess_state not in ("AFTER", "CLOSED"):
        return False
    if now.hour * 60 + now.minute < 15 * 60 + 30:
        return False
    if not trading_date or trading_date != now.date().isoformat():
        return False                      # 휴장일: 시세 기준일이 오늘이 아님
    if not snap.get("picks"):
        return False

    items = []
    seen = set()
    for z in (snap.get("tomorrow_picks") or {}).get("items") or []:
        if not z.get("code") or z["code"] in seen:
            continue
        seen.add(z["code"])
        items.append({"code": z["code"], "name": z.get("name"), "kind": "tomorrow",
                      "rank": z.get("rank"), "score": z.get("score"),
                      "base_price": int(z.get("price") or 0)})
    for i, z in enumerate((snap.get("picks") or [])[:5]):
        if not z.get("code"):
            continue
        if z["code"] in seen:
            for it in items:
                if it["code"] == z["code"]:
                    it["also_picks"] = i + 1
            continue
        seen.add(z["code"])
        items.append({"code": z["code"], "name": z.get("name"), "kind": "picks",
                      "rank": i + 1, "score": z.get("score"),
                      "base_price": int(z.get("price") or 0)})
    if not items:
        return False

    day = hist["days"].get(trading_date)
    if day:
        old = {x.get("code"): x for x in day.get("items") or []}
        for x in items:
            o = old.get(x["code"])
            if not o:
                continue
            if not o.get("base_price"):
                o["base_price"] = x["base_price"]
            o["last_close"] = x["base_price"]
        day["updated_at"] = now.isoformat(timespec="seconds")
        return False

    hist["days"][trading_date] = {
        "base_date": trading_date,
        "recorded_at": now.isoformat(timespec="seconds"),
        "updated_at": now.isoformat(timespec="seconds"),
        "source": "tomorrow_picks 전체 + picks Top5 (당일 종가)",
        "items": items,
    }
    return True


def prune_history(hist):
    keys = sorted(hist["days"].keys())
    for k in keys[:-HIST_KEEP_DAYS]:
        hist["days"].pop(k, None)


def candle_series(candles):
    """raw 캔들 → [(YYYY-MM-DD, 종가)] 최신순"""
    out = []
    for c in candles or []:
        d = str(c.get("localTradedAt") or "")[:10]
        px = num(c.get("closePrice"))
        if len(d) == 10 and px:
            out.append((d, px))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


def track_stats(rows):
    cur = [r["ret_current"] for r in rows if r.get("ret_current") is not None]
    nxt = [r["ret_next"] for r in rows if r.get("ret_next") is not None]
    return {"n": len(rows), "n_current": len(cur), "n_next": len(nxt),
            "avg_return": round(mean(cur), 2) if cur else None,
            "win_rate": round(sum(1 for x in cur if x > 0) / len(cur) * 100, 1) if cur else None,
            "avg_return_next": round(mean(nxt), 2) if nxt else None,
            "win_rate_next": round(sum(1 for x in nxt if x > 0) / len(nxt) * 100, 1) if nxt else None}


def compute_track_record(hist, series_by_code, snap, now, bench_series=None):
    """기록된 거래일별 종목 수익률(현재가·익일 종가 대비)과 승률·평균을 계산.
    헤르메스 사후 채점(T+1·T+5·T+20)과 지수 대비 초과수익도 함께 계산한다."""
    days_detail = []
    tot_cur, tot_next = [], []
    all_rows = []
    latest_trading = (snap.get("data_time") or "")[:10]

    for d in sorted(hist["days"].keys()):
        day = hist["days"][d]
        rows = []
        for it in day.get("items") or []:
            code = it.get("code")
            pairs = series_by_code.get(code) or []
            base = it.get("base_price") or 0
            if not base and pairs:
                for dd, px in pairs:
                    if dd == d:
                        base = px
                        break
            cur = pairs[0][1] if pairs else None
            next_close = None
            ahead = [px for dd, px in pairs if dd > d] if pairs else []
            if ahead:
                next_close = ahead[-1]          # 최신순이므로 가장 가까운 다음 거래일
            ret_cur = round((cur / base - 1) * 100, 2) if (base and cur and d != latest_trading) else None
            ret_next = round((next_close / base - 1) * 100, 2) if (base and next_close) else None
            hz = HY.horizon_returns(pairs, d, base, bench_series) if base else {}
            rows.append({"code": code, "name": it.get("name"), "kind": it.get("kind"),
                         "rank": it.get("rank"), "score": it.get("score"),
                         "base_price": int(base) if base else 0,
                         "current_price": int(cur) if cur else None,
                         "ret_current": ret_cur,
                         "next_close": int(next_close) if next_close else None,
                         "ret_next": ret_next,
                         "horizons": {str(h): hz.get(h, {}) for h in HY.HORIZONS}})
            if ret_cur is not None:
                tot_cur.append(ret_cur)
            if ret_next is not None:
                tot_next.append(ret_next)
        nxt = next_trading_day(dt.date.fromisoformat(d)) if len(d) == 10 else None
        day_stats = track_stats(rows)
        day_stats["horizons"] = {str(h): HY.horizon_stats(rows, h) for h in HY.HORIZONS}
        days_detail.append({"date": d, "label": d[5:].replace("-", "/"),
                            "next_label": nxt.strftime("%m/%d") if nxt else "",
                            "items": rows, "stats": day_stats})
        all_rows.extend(rows)

    overall = {"n": len(tot_cur),
               "avg_return": round(mean(tot_cur), 2) if tot_cur else None,
               "win_rate": round(sum(1 for x in tot_cur if x > 0) / len(tot_cur) * 100, 1) if tot_cur else None,
               "avg_return_next": round(mean(tot_next), 2) if tot_next else None,
               "win_rate_next": round(sum(1 for x in tot_next if x > 0) / len(tot_next) * 100, 1) if tot_next else None}
    overall["horizons"] = {str(h): HY.horizon_stats(all_rows, h) for h in HY.HORIZONS}
    overall["bands5"] = HY.score_band_stats(all_rows, lambda s: ("70+" if (s or 0) >= 70 else "60~69" if (s or 0) >= 60 else "50~59" if (s or 0) >= 50 else "~49"))
    overall["pending5"] = sum(1 for r in all_rows if ((r.get("horizons") or {}).get("5") or {}).get("pending"))

    days = sorted(hist["days"].keys())
    start = days[0] if days else ""
    start_label = start[5:].replace("-", "/") if start else ""
    if days and not tot_next:
        nxt = next_trading_day(now.date())
        note = ("%s부터 이력 누적 시작 · 내일(%s) 장중/마감부터 실시간 수익률 자동 집계"
                % (start_label, nxt.strftime("%m/%d") if nxt else ""))
    elif tot_next:
        note = ("%d거래일 기록 · 익일 종가 기준 평균 %+.2f%% · 승률 %.0f%% · T+5 %s"
                % (len(days), overall["avg_return_next"], overall["win_rate_next"] or 0,
                   ("평균 %+.2f%% (n=%d)" % (overall["horizons"]["5"]["avg"], overall["horizons"]["5"]["n"]))
                   if overall["horizons"]["5"].get("avg") is not None else "대기"))
    elif tot_cur:
        note = ("%d거래일 기록 · 현재가 기준 평균 %+.2f%% · 승률 %.0f%%"
                % (len(days), overall["avg_return"], overall["win_rate"] or 0))
    else:
        note = "기록이 쌓이면 수익률·승률이 자동 집계됩니다."

    return {"ok": bool(days), "started_at": start, "start_label": start_label,
            "updated_at": now.isoformat(timespec="seconds"),
            "days": len(days), "latest_date": days[-1] if days else "",
            "note": note, "summary": overall, "days_detail": days_detail,
            "horizons": [{"h": h, "label": "T+%d" % h,
                          "stats": overall["horizons"][str(h)]} for h in HY.HORIZONS],
            "basis": ("기준가 = 추천 당일 종가 · 현재가 = 최신 종가 · 익일 종가 = 기준일 다음 거래일 종가 · "
                      "T+5·T+20 = 이후 5·20번째 거래일 종가(미도래는 '대기') · 초과수익 = KOSPI 동일 구간 대비. "
                      "승률 = 수익률 양수 비율(단순 참고용, 수수료·세금 미반영)")}


def build_snapshot(out_dir=None):
    t0 = time.time()
    now = now_kst()
    today = now.date()
    ex = ThreadPoolExecutor(max_workers=DETAIL_WORKERS)

    log("[1/7] 시장·업종·글로벌 수집 중…")
    phase1 = [
        ("idx_kospi", fetch_index, ("KOSPI",)),
        ("idx_kosdaq", fetch_index, ("KOSDAQ",)),
        ("inv_kospi", fetch_investor, ("KOSPI",)),
        ("inv_kosdaq", fetch_investor, ("KOSDAQ",)),
        ("industries", fetch_industries, ()),
        ("research", fetch_research_list, (50,)),
        ("ser_kospi", fetch_index_series, ("KOSPI",)),
        ("ser_kosdaq", fetch_index_series, ("KOSDAQ",)),
        ("ser_ixic", fetch_world_series, (".IXIC",)),
    ]
    for mk, pages in UNIVERSE_PAGES.items():
        for p in range(1, pages + 1):
            phase1.append(("mk_%s_%d" % (mk, p), fetch_market_page, (mk, p)))
    for gd in GLOBAL_DEF:
        phase1.append(("g_" + gd[0], fetch_global_one, (gd,)))

    r1 = run_batch(ex, phase1, time.time() + 70)

    indices = [x for x in (r1.get("idx_kospi"), r1.get("idx_kosdaq")) if x]
    investors = [x for x in (r1.get("inv_kospi"), r1.get("inv_kosdaq")) if x]
    industries = r1.get("industries") or []
    universe = []
    for mk, pages in UNIVERSE_PAGES.items():
        for p in range(1, pages + 1):
            universe += (r1.get("mk_%s_%d" % (mk, p)) or [])
    research = r1.get("research") or []
    idx_series = {"KOSPI": r1.get("ser_kospi") or [], "KOSDAQ": r1.get("ser_kosdaq") or [],
                  "IXIC": r1.get("ser_ixic") or []}
    idx_ret60 = index_ret60(idx_series)
    globals_ = [r1.get("g_" + gd[0]) for gd in GLOBAL_DEF]
    globals_ = [g for g in globals_ if g]
    gmap = {g["sym"]: g for g in globals_}
    miss = [gd for gd in GLOBAL_DEF if gd[0] not in gmap]
    if miss:
        log("      글로벌 보조 경로(CNBC/TradingView) 수집: %s"
            % ", ".join(gd[1] for gd in miss))
        msyms = [gd[0] for gd in miss]
        # CNBC는 미국채·달러인덱스를 '전일 종가'와 함께 주므로 먼저, 선물은 TradingView가 담당
        for src, fn in (("cnbc", fetch_global_cnbc_missing), ("tradingview", fetch_global_tv_missing)):
            if not msyms:
                break
            try:
                got = fn(msyms) or {}
            except Exception:
                got = {}
            for gd in miss:
                if gd[0] in got and gd[0] not in gmap:
                    rec = global_record(gd, got[gd[0]], src)
                    if rec:
                        gmap[gd[0]] = rec
                        GLOBAL_STATS[src] += 1
            msyms = [s for s in msyms if s not in gmap]
        globals_ = [gmap[gd[0]] for gd in GLOBAL_DEF if gd[0] in gmap]
    GLOBAL_STATS["fail"] = len([gd for gd in GLOBAL_DEF if gd[0] not in gmap])

    log("      지수 %d · 수급 %d · 업종 %d · 유니버스 %d · 리서치 %d · 글로벌 %d"
        % (len(indices), len(investors), len(industries), len(universe), len(research), len(globals_)))
    log("      글로벌 출처: Yahoo %d · 네이버 %d · TradingView %d · CNBC %d · 실패 %d"
        % (GLOBAL_STATS["yahoo"], GLOBAL_STATS["naver"], GLOBAL_STATS["tradingview"],
           GLOBAL_STATS["cnbc"], GLOBAL_STATS["fail"]))

    # ---- phase 2: 업종 구성종목 + 리포트 상세
    log("[2/7] 업종 구성종목 · 리포트 상세 수집 중…")
    need = industries[:12]
    phase2 = [("ind_%s" % g["no"], fetch_ind_members, (g["no"],)) for g in need]

    latest_by_code = {}
    for r in research:
        c = r.get("code")
        if not c or c in latest_by_code:
            continue
        try:
            if r.get("date") and (today - dt.date.fromisoformat(r["date"])).days > 45:
                continue
        except Exception:
            pass
        latest_by_code[c] = r
    rep_targets = list(latest_by_code.items())[:30]
    for c, r in rep_targets:
        phase2.append(("rep_%s" % c, fetch_research_detail, (r["rid"],)))

    r2 = run_batch(ex, phase2, time.time() + 60)

    ind_cache = {}
    for g in need:
        members = r2.get("ind_%s" % g["no"])
        if members:
            ind_cache[str(g["no"])] = {
                "name": g["name"],
                "members": [[m["code"], m["name"], round(m.get("ratio") or 0, 2),
                             int(m.get("value") or 0)] for m in members if m.get("code")],
            }
    ind_by_no = {str(g["no"]): g for g in industries}
    gcnt = len(industries) or 1
    ind_map = {}
    for no, ent in ind_cache.items():
        g = ind_by_no.get(no)
        if not g:
            continue
        g = dict(g, gcnt=gcnt)
        for m in ent.get("members") or []:
            if m[0] not in ind_map:
                ind_map[m[0]] = g

    reports = []
    rep_by_code = {}
    for c, r in rep_targets:
        det = r2.get("rep_%s" % c)
        if det and det.get("goal"):
            rep_by_code[c] = det
            reports.append(det)

    if not universe:
        raise RuntimeError("universe empty — 네이버 금융 응답 없음")

    uniq = {}
    for s in universe:
        if s["code"] and s["code"] not in uniq:
            uniq[s["code"]] = s

    # ---- 헤르메스: 시장 수급 다이버전스용 시총 상위 20종목 20일 수급
    basket = sorted((s for s in uniq.values() if (s.get("cap") or 0) > 0
                     and not is_fund(s.get("name")) and not is_preferred(s.get("name"))),
                    key=lambda s: -(s.get("cap") or 0))[:20]
    flow_rows = []
    if basket:
        r3f = run_batch(ex, [("fl_%s" % s["code"], fetch_flow20, (s["code"],)) for s in basket],
                        time.time() + 30)
        for s in basket:
            rows = r3f.get("fl_%s" % s["code"])
            if rows:
                flow_rows.append(rows)
        log("      수급 20일 표본 %d/%d종목" % (len(flow_rows), len(basket)))

    # 리포트만 있고 시총 상위 목록에 없는 종목은 개별 시세 조회
    missing = [c for c in rep_by_code if c not in uniq][:15]
    if missing:
        r3 = run_batch(ex, [("b_%s" % c, fetch_basic, (c,)) for c in missing], time.time() + 25)
        for c in missing:
            b = r3.get("b_%s" % c)
            if b and b.get("price"):
                uniq[c] = {"code": c, "name": b["name"] or c, "market": "", "price": b["price"],
                           "ratio": b["ratio"], "volume": 0, "value": 0, "cap": 0,
                           "traded_at": b.get("traded_at") or ""}

    # 장기 투자 핵심 8종목: 시총 상위 목록에 없더라도 시세를 확보해야 상세·5축 점수가 나옴
    lt_noquote = [lt["code"] for lt in LONG_TERM if lt["code"] not in uniq]
    if lt_noquote:
        rl0 = run_batch(ex, [("b_%s" % c, fetch_basic, (c,)) for c in lt_noquote], time.time() + 25)
        for c in lt_noquote:
            b = rl0.get("b_%s" % c)
            if b and b.get("price"):
                uniq[c] = {"code": c, "name": b.get("name") or c, "market": "", "price": b["price"],
                           "ratio": b["ratio"], "volume": 0, "value": 0, "cap": 0,
                           "traded_at": b.get("traded_at") or ""}
            else:
                log("      경고: 장기 종목 %s 시세 확보 실패" % c)

    # 후보 선정
    cands = pick_candidates(list(uniq.values()))
    have = {c["code"] for c in cands}
    # 장기 투자 8종목은 심층(수급·차트) 수집 대상에 반드시 포함
    for lt in LONG_TERM:
        c = lt["code"]
        if c in have:
            continue
        s = uniq.get(c)
        if not s or not (s.get("price") or 0):
            continue
        cands.append(s)
        have.add(c)
    for c in list(rep_by_code.keys()):
        if c in have:
            continue
        s = uniq.get(c)
        if not s or s["ratio"] >= 14 or is_fund(s["name"]) or is_preferred(s["name"]):
            continue
        cands.append(s)
        have.add(c)
        if len(cands) >= MAX_DETAIL:
            break

    # ---- phase 3: 종목 심층(수급·재무·60일 차트)
    log("[3/7] 종목 심층 데이터 수집 중… (%d종목)" % len(cands))
    r4 = run_batch(ex, [("deep_%s" % s["code"], fetch_stock_deep, (s["code"],)) for s in cands],
                   time.time() + 150)

    scored = []
    deep_by_code = {}
    bars_by_code = {}
    ok_deep = 0
    for s in cands:
        integ, candles = r4.get("deep_%s" % s["code"]) or (None, None)
        if integ or candles:
            ok_deep += 1
        closes = closes_of(candles)
        vols = vols_of(candles)
        if closes:
            s = dict(s, price=closes[0])
        rec = dict(s)
        rec["integ"] = integ
        rec["closes"] = closes
        rec["vols"] = vols
        rec["report"] = rep_by_code.get(s["code"])
        rec["ind"] = ind_map.get(s["code"])
        rec["today"] = today
        sc = score_stock(rec)
        item = {
            "code": s["code"], "name": s["name"], "market": s.get("market") or "",
            "price": int(s["price"]), "ratio": round(float(s.get("ratio") or 0), 2),
            "cap": int((s.get("cap") or 0) / 1e8),
            "value": int((s.get("value") or 0) / 1e8),
            "score": sc["score"], "band": sc["band"], "parts": sc["parts"], "tags": sc["tags"],
            "risks": sc["risks"], "why": sc["why"],
            "supply": sc["supply"], "report": sc["report"], "tech": sc["tech"], "val": sc["val"],
            "ind": {"name": (rec["ind"] or {}).get("name"),
                    "ratio": (rec["ind"] or {}).get("ratio"),
                    "rank": (rec["ind"] or {}).get("rank"),
                    "gcnt": (rec["ind"] or {}).get("gcnt")} if rec["ind"] else None,
            "spark": spark_points(closes[:22]),
        }
        bench = idx_ret60.get("KOSDAQ") if (s.get("market") == "KOSDAQ") else idx_ret60.get("KOSPI")
        bars, pull = hermes_stock(candles, s["price"], (sc.get("val") or {}).get("high52"), bench)
        bars_by_code[s["code"]] = bars
        item["hermes"] = hermes_attach(item, sc, pull, bars, (sc.get("supply") or {}).get("days") or 0, price=s["price"])
        scored.append(item)
        deep_by_code[s["code"]] = (integ, candles)

    log("      심층 수집 성공 %d/%d" % (ok_deep, len(cands)))

    scored.sort(key=lambda x: -x["score"])
    picks = []
    ind_count = {}
    for x in scored:
        if x.get("ratio", 0) >= 8:          # 당일 급등주는 추천에서 제외 (사후 추격 방지)
            continue
        if x["score"] < 40 and len(picks) >= 6:
            continue
        key = (x.get("ind") or {}).get("name") or x.get("market") or "-"
        if ind_count.get(key, 0) >= 3:
            continue
        ind_count[key] = ind_count.get(key, 0) + 1
        picks.append(x)
        if len(picks) >= 10:
            break
    if len(picks) < 6:
        picks = [x for x in scored if x.get("ratio", 0) < 10][:6]

    tomorrow = build_tomorrow_picks(scored, now, session_info(now)[0])

    supply_list = sorted(scored, key=lambda x: -(x["supply"]["strength"] * 120 + x["score"] * 0.25))[:18]
    supply_list = [x for x in supply_list if x["supply"]["f3"] + x["supply"]["o3"] > 0][:14]

    sector_lag = []
    for g in industries[:5]:
        ent = ind_cache.get(str(g["no"])) or {}
        lag = [m for m in (ent.get("members") or []) if m[2] < g["ratio"] - 1.0 and m[3] > 0]
        lag.sort(key=lambda m: -m[3])
        if lag:
            sector_lag.append({"name": g["name"], "ratio": round(g["ratio"], 2),
                               "laggards": [{"code": m[0], "name": m[1], "ratio": m[2]} for m in lag[:4]]})

    ind_out = [{"no": g["no"], "name": g["name"], "ratio": round(g["ratio"], 2),
                "up": g["up"], "down": g["down"], "total": g["total"], "rank": g["rank"]}
               for g in industries]
    breadth = {"up": sum(g["up"] for g in industries), "down": sum(g["down"] for g in industries),
               "flat": sum(g["flat"] for g in industries), "total": sum(g["total"] for g in industries)}

    # ---- 헤르메스 브리지: 4국면·경보·수급 다이버전스·투자 행동 가이드
    hermes_block = hermes_bridge(globals_, investors, breadth, idx_series, flow_rows, industries)
    vd_counts = {"매수": 0, "보유": 0, "매도": 0}
    grade_counts = {"S": 0, "A": 0, "B": 0, "–": 0}
    for x in scored:
        hb = (x.get("hermes") or {}).get("verdict") or {}
        if hb.get("stage") in vd_counts:
            vd_counts[hb["stage"]] += 1
        g = hb.get("grade") or "–"
        grade_counts[g] = grade_counts.get(g, 0) + 1
    hermes_block["verdict_counts"] = vd_counts
    hermes_block["grade_counts"] = grade_counts

    pull_items = []
    for x in sorted(scored, key=lambda z: -((z.get("hermes") or {}).get("pull") or {}).get("score", 0)):
        hb = x.get("hermes") or {}
        pl = hb.get("pull") or {}
        if not pl.get("ok") or (pl.get("score") or 0) < 40:
            continue
        pull_items.append({
            "code": x["code"], "name": x["name"], "price": x["price"], "ratio": x["ratio"],
            "market": x.get("market") or "", "ind": (x.get("ind") or {}).get("name"),
            "score": pl.get("score"), "label": pl.get("label"), "badge": pl.get("badge"),
            "stage": pl.get("stage"), "line": pl.get("line"), "fails": pl.get("fails") or [],
            "d20": pl.get("d20"), "dd60": pl.get("dd60"), "vol_shrink": pl.get("vol_shrink"),
            "rr": pl.get("rr"), "rs60_rel": pl.get("rs60_rel"),
            "verdict": hb.get("verdict"), "cycle": hb.get("cycle"),
            "supply_days": (x.get("supply") or {}).get("days") or 0,
            "spark": x.get("spark") or [],
        })
        if len(pull_items) >= 8:
            break
    hermes_block["pullback"] = {
        "ok": bool(pull_items),
        "items": pull_items,
        "basis": ("R-179 v4 20일선 눌림목: 주도주 추세(20·60일선 우상향) · 20일선 근접 · "
                  "전고점 대비 -8~-18% 눌림 · 조정 중 거래량 감소 · 지수 대비 상대강도 · 손익비 1.5배. "
                  "60봉 한도로 MA120·MA200은 제외했습니다."),
        "note": "A-2 눌림목은 '지금 추격'이 아니라 진입 자리 후보입니다. 실패 신호(60일선 이탈·윗꼬리 반복·고점 대량급락)가 있으면 배지보다 경고를 먼저 보세요.",
    }

    # ---- claude-trading-skills + day-trader-skill: 시장 폭 심화(MA20·MA60·분배일·FTD) + VCP 돌파 후보
    hermes_block["breadth_ftd"] = HY.breadth_signals(
        list(bars_by_code.values()), idx_series, industries=industries,
        market_open=(session_info(now)[0] == "OPEN"),
    )
    vcp_items = []
    for x in sorted(scored, key=lambda z: -((z.get("hermes") or {}).get("vcp") or {}).get("score", 0)):
        hb = x.get("hermes") or {}
        vp = hb.get("vcp") or {}
        if not vp.get("ok") or (vp.get("score") or 0) < 55:
            continue
        vcp_items.append({
            "code": x["code"], "name": x["name"], "price": x["price"], "ratio": x["ratio"],
            "market": x.get("market") or "", "ind": (x.get("ind") or {}).get("name"),
            "score": vp.get("score"), "stage": vp.get("stage"), "badge": vp.get("badge"),
            "line": vp.get("line"), "tightness": vp.get("tightness"),
            "range5_pct": vp.get("range5_pct"), "near_high20": vp.get("near_high20"),
            "high20": vp.get("high20"), "vol_dry": vp.get("vol_dry"),
            "breakout_now": vp.get("breakout_now"),
            "verdict": hb.get("verdict"), "plan": hb.get("plan"),
            "supply_days": (x.get("supply") or {}).get("days") or 0,
        })
        if len(vcp_items) >= 8:
            break
    hermes_block["vcp_candidates"] = {
        "ok": bool(vcp_items),
        "items": vcp_items,
        "basis": ("claude-trading-skills(VCP) + day-trader-skill(돌파 스캔): 10일/20일 변동폭 수축 · "
                  "5봉 밀집 · 20일 고점 근접(-4~+4%) · 거래량 건조/돌파 동반."),
        "note": "돌파 직전·수축 후보는 장중 거래량 동반 돌파 여부와 아래 1R 손절선을 확인한 뒤 분할 접근하세요.",
    }

    reps_out = []
    for det in sorted(reports, key=lambda x: str(x.get("date")), reverse=True)[:18]:
        c = det["code"]
        px = (uniq.get(c) or {}).get("price") or det.get("price_at") or 0
        upside = (det["goal"] / px - 1) * 100 if px else None
        days = None
        try:
            days = (today - dt.date.fromisoformat(det["date"])).days
        except Exception:
            pass
        reps_out.append({"code": c, "name": det.get("name"), "broker": det.get("broker"),
                         "title": det.get("title"), "date": det.get("date"), "days": days,
                         "goal": int(det["goal"]), "price": int(px),
                         "upside": round(upside, 1) if upside is not None else None,
                         "opinion": det.get("opinion") or ""})

    regime = compute_regime(globals_, investors, breadth, indices)

    upr = (breadth.get("up", 0) / breadth["total"]) if breadth.get("total") else 0.5
    if upr >= 0.66:
        context_note = ("당일 상승 종목 %.0f%% 급등일 — 추세 추종보다 눌림 대기 구간입니다. "
                        "MA20 이격이 커 기술적 선행 점수가 낮게 나오는 것이 정상입니다.") % (upr * 100)
    elif upr <= 0.34:
        context_note = "당일 하락 우세 — 수급이 먼저 돌아서는 종목을 보세요."
    else:
        context_note = "혼조 구간 — 수급과 목표가 괴리가 함께 있는 종목이 상대적으로 유리합니다."
    sess_state, sess_label = session_info(now)
    data_time = (indices[0].get("traded_at") if indices else "") or now.isoformat(timespec="seconds")
    built_at = now.isoformat(timespec="seconds")

    sources = [
        {"name": "네이버 금융 · 지수/수급", "ok": bool(indices), "n": len(indices) + len(investors)},
        {"name": "네이버 금융 · 종목 시세", "ok": bool(universe), "n": len(universe)},
        {"name": "네이버 금융 · 업종", "ok": bool(industries), "n": len(industries)},
        {"name": "네이버 금융 · 리서치", "ok": bool(research), "n": len(research)},
        {"name": "글로벌 선행 지표 · Yahoo/네이버/TradingView", "ok": bool(globals_), "n": len(globals_)},
        {"name": "종목별 수급·재무·차트", "ok": ok_deep > 0, "n": ok_deep},
    ]

    snap = {
        "ok": True,
        "as_of": built_at,
        "built_at": built_at,
        "data_time": data_time,
        "session": {"state": sess_state, "label": sess_label, "next": next_open_label(now)},
        "indices": indices,
        "breadth": breadth,
        "investor": investors,
        "global": globals_,
        "regime": regime,
        "hermes": hermes_block,
        "context_note": context_note,
        "industries": ind_out,
        "sector_lag": sector_lag,
        "picks": picks,
        "tomorrow_picks": tomorrow,
        "supply": supply_list,
        "reports": reps_out,
        "sources": sources,
        "stats": {"universe": len(uniq), "scored": len(scored), "picks": len(picks),
                  "tomorrow": len(tomorrow["items"]),
                  "reports": len(reps_out), "collect_ms": int((time.time() - t0) * 1000),
                  "pullback": len(pull_items), "verdict": vd_counts},
        "meta": {"cached": False, "stale": False, "mode": "static", "built_at": built_at},
    }

    # ---- phase 4: 상세 JSON 대상 종목 (시총 상위 + 추천 · 수급 · 리포트 · 스코어 상위)
    detail_codes = []

    def add_detail(c):
        if c and c not in detail_codes:
            detail_codes.append(c)

    # 장기 투자 8종목: 클릭 시 상세 시트가 반드시 열리도록 상세 JSON 최우선 확보
    for lt in LONG_TERM:
        add_detail(lt["code"])
    for lst in (picks, tomorrow["items"], supply_list):
        for x in lst:
            add_detail(x["code"])
    for r in reps_out:
        add_detail(r["code"])

    # 성적표에 남은 과거 추천 종목도 클릭하면 상세가 열리도록(사후 채점 확인용)
    try:
        _hist_peek = load_picks_history(out_dir)
        for _d, _day in (_hist_peek.get("days") or {}).items():
            for _it in _day.get("items") or []:
                add_detail(_it.get("code"))
    except Exception as _e:
        log("      경고: 이력 종목 상세 대상 추가 생략(%s)" % _e)

    # 시총 상위(코스피·코스닥): 검색에서 상위권 종목을 눌렀을 때 상세 시트가 바로 열리도록
    cap_sorted = sorted((s for s in uniq.values()
                         if s.get("code") and (s.get("price") or 0) > 0
                         and not is_fund(s.get("name")) and not is_preferred(s.get("name"))),
                        key=lambda s: -(s.get("cap") or 0))
    for s in cap_sorted:
        if len(detail_codes) >= MAX_DETAIL:
            break
        add_detail(s["code"])
    for x in scored:
        if len(detail_codes) >= MAX_DETAIL:
            break
        add_detail(x["code"])
    detail_codes = detail_codes[:MAX_DETAIL]

    log("[4/7] 상세 JSON 생성 중… (%d종목 · 시총 상위 %d)" % (len(detail_codes), len(cap_sorted)))
    need_deep = [c for c in detail_codes if c not in deep_by_code]
    if need_deep:
        rd = run_batch(ex, [("deep_%s" % c, fetch_stock_deep, (c,)) for c in need_deep],
                       time.time() + 75)
        missed = []
        for c in need_deep:
            v = rd.get("deep_%s" % c)
            if not v:
                missed.append(c)
            deep_by_code[c] = v or (None, None)
        if missed:
            RUN_STATS["deep_fail"] += len(missed)
            log("      심층 미수집 %d종목(시세만으로 상세 생성): %s" % (len(missed), ",".join(missed[:8])))

    # 장기 종목은 60일 차트까지 확보 실패하면 한 번 더 시도 (카드 스파크·상세 시트 품질)
    lt_nocandle = [lt["code"] for lt in LONG_TERM
                   if lt["code"] in detail_codes
                   and not ((deep_by_code.get(lt["code"]) or (None, None))[1])]
    if lt_nocandle:
        rl2 = run_batch(ex, [("deep_%s" % c, fetch_stock_deep, (c,)) for c in lt_nocandle],
                        time.time() + 40)
        for c in lt_nocandle:
            v = rl2.get("deep_%s" % c)
            if v and v[1]:
                deep_by_code[c] = v

    r5 = run_batch(ex, [("disc_%s" % c, fetch_disclosure, (c,)) for c in detail_codes],
                   time.time() + 60)

    stocks = {}
    for code in detail_codes:
        s = uniq.get(code) or {}
        integ, candles = deep_by_code.get(code) or (None, None)
        closes = closes_of(candles)
        vols = vols_of(candles)
        price = closes[0] if closes else (s.get("price") or 0)
        if not price:
            RUN_STATS["deep_fail"] += 1
            continue                       # 시세도 차트도 없으면 상세 생성 불가
        ratio = s.get("ratio")
        if ratio is None:
            ratio = num((candles or [{}])[0].get("fluctuationsRatio")) if candles else 0
        rec = {"price": price, "ratio": ratio or 0, "integ": integ, "closes": closes, "vols": vols,
               "report": rep_by_code.get(code), "ind": ind_map.get(code), "today": today,
               "cap": s.get("cap") or 0, "value": s.get("value") or 0, "name": s.get("name")}
        sc = score_stock(rec)
        det = rep_by_code.get(code)
        rep_list = []
        if det:
            rep_list.append({"broker": det.get("broker"), "title": det.get("title"),
                             "date": det.get("date"),
                             "goal": int(det["goal"]) if det.get("goal") else None,
                             "opinion": det.get("opinion"),
                             "upside": round((det["goal"] / price - 1) * 100, 1)
                             if det.get("goal") and price else None})
        disc = [{"title": d.get("title"), "time": (d.get("datetime") or "")[:16]}
                for d in (r5.get("disc_%s" % code) or [])[:8]]
        ind = ind_map.get(code)
        mb = idx_ret60.get("KOSDAQ") if (s.get("market") == "KOSDAQ") else idx_ret60.get("KOSPI")
        dbars = bars_by_code.get(code)
        if not dbars:
            dbars = HY.bars_of(candles)
        dpull = HY.pullback_signal(dbars, price=price, high52=(sc.get("val") or {}).get("high52"),
                                   bench_ret60=mb)
        stocks[code] = {
            "ok": True, "code": code,
            "name": s.get("name") or rec.get("name") or code,
            "market": s.get("market") or "",
            "price": int(price), "ratio": round(float(ratio or 0), 2),
            "state": "OPEN" if sess_state == "OPEN" else "CLOSE",
            "traded_at": s.get("traded_at") or data_time,
            "score": sc["score"], "band": sc["band"], "parts": sc["parts"], "tags": sc["tags"],
            "risks": sc["risks"], "why": sc["why"], "supply": sc["supply"],
            "tech": sc["tech"], "val": sc["val"], "report": sc["report"],
            "ind": {"name": ind.get("name"), "ratio": ind.get("ratio"),
                    "rank": ind.get("rank"), "gcnt": ind.get("gcnt")} if ind else None,
            "cap": int((s.get("cap") or 0) / 1e8), "value": int((s.get("value") or 0) / 1e8),
            "spark": spark_points(closes[:40]),
            "candles": [{"d": (c.get("localTradedAt") or "")[5:],
                         "c": int(num(c.get("closePrice"))),
                         "r": num(c.get("fluctuationsRatio"))} for c in (candles or [])[:30]],
            "disclosure": disc, "reports": rep_list,
            "hermes": hermes_attach({"code": code}, sc, dpull, dbars,
                                     (sc.get("supply") or {}).get("days") or 0, price=price),
            "as_of": built_at,
            "built_at": built_at,
        }

    # 익일 추천 종목은 반드시 상세 JSON이 있어야 함(클릭 시 404 방지)
    missing_tp = [z["code"] for z in tomorrow["items"] if z["code"] not in stocks]
    if missing_tp:
        log("      경고: 익일 추천 상세 누락 %s → 목록에서 제외" % ",".join(missing_tp))
        tomorrow["items"] = [z for z in tomorrow["items"] if z["code"] in stocks]
        for i, z in enumerate(tomorrow["items"]):
            z["rank"] = i + 1

    # ---- 장기 투자 핵심 종목 (2027~2030 매크로 병목)
    #      카드와 상세 시트가 같은 숫자를 보도록 stocks[code] 의 시세·점수를 그대로 사용합니다.
    lt_items = []
    for lt in LONG_TERM:
        st = stocks.get(lt["code"])
        if not st:
            log("      경고: 장기 종목 %s(%s) 상세 미생성 → 섹션에서 제외" % (lt["name"], lt["code"]))
            continue
        rep = st.get("report") or {}
        lt_items.append({
            "code": lt["code"], "name": st.get("name") or lt["name"],
            "market": st.get("market") or "",
            "theme": lt["group_label"], "theme_key": lt["group"],
            "thesis": lt["thesis"], "entry_hint": lt["entry_hint"],
            "price": st.get("price"), "ratio": st.get("ratio"),
            "score": st.get("score"), "band": st.get("band"),
            "parts": st.get("parts"), "spark": st.get("spark") or [],
            "supply_days": (st.get("supply") or {}).get("days") or 0,
            "goal": rep.get("goal"), "upside": rep.get("upside"),
        })
    lt_groups = []
    for g in LONG_TERM_GROUPS:
        lt_groups.append({"key": g["key"], "label": g["label"], "short": g["short"],
                          "note": g["note"],
                          "items": [z for z in lt_items if z["theme_key"] == g["key"]]})
    lt_have = {z["code"] for z in lt_items}
    snap["long_term_picks"] = {
        "ok": len(lt_items) == len(LONG_TERM),
        "count": len(lt_items), "horizon": LONG_TERM_HORIZON, "as_of": data_time,
        "basis": "%s 매크로 병목(전력·정제·AI 설비투자) — 장기 보유 후보 %d종목"
                 % (LONG_TERM_HORIZON, len(LONG_TERM)),
        "note": "점수는 매수추천 탭과 같은 5축 기본 점수(중기 잣대)입니다. 당일 급등 종목은 추격 감점이 반영돼 낮게 나오는 것이 정상이라, 장기 논거와는 다른 잣대로 보세요. 분할 전략은 참고용 제안입니다.",
        "foot": "장기 후보는 지정 8종목입니다. 오늘 등락률은 기준 시각 값이라 장기 논거와 단기 주가는 다를 수 있습니다.",
        "groups": lt_groups, "items": lt_items,
        "missing": [lt["code"] for lt in LONG_TERM if lt["code"] not in lt_have],
    }
    snap["us_themes"] = US_THEMES
    snap["stats"]["long_term"] = len(lt_items)

    # 검색 인덱스(경량)
    uni_items = []
    seen = set()
    for code, s in uniq.items():
        if code in seen:
            continue
        seen.add(code)
        uni_items.append({"code": code, "name": s.get("name") or code,
                          "market": s.get("market") or "",
                          "price": int(s.get("price") or 0),
                          "ratio": round(float(s.get("ratio") or 0), 2),
                          "cap": int((s.get("cap") or 0) / 1e8),
                          "value": int((s.get("value") or 0) / 1e8)})
    uni_items.sort(key=lambda x: -(x["cap"] or 0))

    universe_doc = {"ok": True, "built_at": built_at, "as_of": built_at,
                    "count": len(uni_items), "items": uni_items}

    # ---- 추천 이력 기록 · 사후 검증(track_record)
    trading_date = str(data_time or "")[:10]
    hist = load_picks_history(out_dir)
    recorded = record_picks_history(hist, snap, now, sess_state, trading_date)
    prune_history(hist)

    series_by_code = {}
    hist_codes = set()
    for d, day in hist["days"].items():
        for it in day.get("items") or []:
            if it.get("code"):
                hist_codes.add(it["code"])
    for c in hist_codes:
        integ, candles = deep_by_code.get(c) or (None, None)
        ser = candle_series(candles)
        if ser:
            series_by_code[c] = ser
    miss_hist = sorted(c for c in hist_codes if c not in series_by_code)[:40]
    if miss_hist:
        rh = run_batch(ex, [("hist_%s" % c, fetch_stock_deep, (c,)) for c in miss_hist],
                       time.time() + 20)
        for c in miss_hist:
            integ, candles = rh.get("hist_%s" % c) or (None, None)
            ser = candle_series(candles)
            if ser:
                series_by_code[c] = ser

    bench_series = [(r["d"], r["c"]) for r in (idx_series.get("KOSPI") or [])]
    track = compute_track_record(hist, series_by_code, snap, now, bench_series)
    snap["track_record"] = track
    snap["stats"]["track_days"] = track["days"]
    snap["stats"]["track_items"] = sum(len(d["items"]) for d in track["days_detail"])
    if recorded:
        log("      추천 이력 신규 기록: %s (%d종목)"
            % (trading_date, len(hist["days"].get(trading_date, {}).get("items") or [])))

    manifest = {"app": "상승 데쉬보드", "version": "static-1", "built_at": built_at,
                "mode": "GitHub Pages · 정적 JSON",
                "stocks": sorted(stocks.keys()),
                "stocks_count": len(stocks),
                "long_term": [z["code"] for z in lt_items],
                "long_term_count": len(lt_items),
                "universe_count": len(uni_items),
                "history_file": "%s/%s" % (HIST_SUBDIR, HIST_NAME),
                "history_days": track["days"],
                "hermes": {"version": HERMES_VERSION,
                           "phase": (hermes_block.get("market") or {}).get("phase"),
                           "alert": (hermes_block.get("market") or {}).get("alert"),
                           "pullback": len(pull_items), "horizons": [1, 5, 20]},
                "detail_target": MAX_DETAIL,
                "schedule": "평일 08:30·08:50 / 09:00~15:30 매 30분 / 16:00·18:00 (KST)"}

    log("[5/7] 산출물 스코어 %d종목 · 추천 %d · 수급 %d · 리포트 %d · 상세 %d · 이력 %d거래일 · 장기 %d"
        % (len(scored), len(picks), len(supply_list), len(reps_out), len(stocks), track["days"],
           len(lt_items)))
    log("      헤르메스: %s국면 · %s · 눌림목 후보 %d · 판정 매수 %d/보유 %d/매도 %d"
        % ((hermes_block.get("market") or {}).get("phase") or "-",
           (hermes_block.get("market") or {}).get("alert") or "-",
           len(pull_items), vd_counts["매수"], vd_counts["보유"], vd_counts["매도"]))
    return snap, universe_doc, stocks, manifest, hist, (time.time() - t0)


def write_json(path, obj, compact=True):
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def main():
    global QUIET
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "data"))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    QUIET = args.quiet
    out = os.path.abspath(args.out)

    log("상승 데쉬보드 · 정적 데이터 빌드 시작 (%s KST)" % now_kst().strftime("%Y-%m-%d %H:%M:%S"))
    try:
        snap, universe_doc, stocks, manifest, hist, elapsed = build_snapshot(out)
    except Exception as e:
        print("BUILD FAILED: %s" % e, file=sys.stderr)
        return 1

    log("[6/7] 파일 쓰기 → %s" % out)
    write_json(os.path.join(out, "live.json"), snap)
    write_json(os.path.join(out, "universe.json"), universe_doc)
    for code, doc in stocks.items():
        write_json(os.path.join(out, "stocks", "%s.json" % code), doc)
    write_json(os.path.join(out, "manifest.json"), manifest)
    write_json(os.path.join(out, HIST_SUBDIR, HIST_NAME), hist, compact=False)
    # 지난 실행에서 만든 상세 파일 중 이번 대상이 아닌 것은 정리
    sdir = os.path.join(out, "stocks")
    keep = {"%s.json" % c for c in stocks}
    if os.path.isdir(sdir):
        for fn in os.listdir(sdir):
            if fn.endswith(".json") and fn not in keep:
                os.remove(os.path.join(sdir, fn))

    # manifest.json ↔ data/stocks/*.json 100% 일치 검증
    files = {fn[:-5] for fn in os.listdir(sdir) if fn.endswith(".json")} if os.path.isdir(sdir) else set()
    if files != set(stocks.keys()) or set(manifest["stocks"]) != set(stocks.keys()):
        print("MANIFEST MISMATCH: manifest=%d files=%d stocks=%d"
              % (len(manifest["stocks"]), len(files), len(stocks)), file=sys.stderr)
        return 1
    if len(stocks) < 250:
        print("DETAIL COVERAGE SHORT: %d (<250)" % len(stocks), file=sys.stderr)
        return 1
    lt_n = len(manifest.get("long_term") or [])
    if lt_n < len(LONG_TERM):
        print("LONG TERM SHORT: %d/%d — 상세 미생성 종목 있음" % (lt_n, len(LONG_TERM)), file=sys.stderr)

    def size(p):
        return os.path.getsize(p) / 1024.0

    log("[7/7] 완료 — %.1f초" % elapsed)
    log("      live.json      %7.1f KB" % size(os.path.join(out, "live.json")))
    log("      universe.json  %7.1f KB (%d종목)" % (size(os.path.join(out, "universe.json")),
                                                   universe_doc["count"]))
    log("      stocks/*.json  %7.1f KB (%d파일 · manifest 일치)" % (
        sum(size(os.path.join(sdir, "%s.json" % c)) for c in stocks), len(stocks)))
    log("      history/%s  %6.1f KB (%d거래일)" % (
        HIST_NAME, size(history_path(out)), snap.get("track_record", {}).get("days", 0)))
    log("      추천 성적표: %s" % (snap.get("track_record", {}).get("note") or "—"))
    log("      장기 투자 %d/%d종목 · 관심담기 대상 %s"
        % (snap["long_term_picks"]["count"], len(LONG_TERM),
           ",".join(z["code"] for z in snap["long_term_picks"]["items"])))
    log("      429 응답 %d회 · 심층 실패 %d종목" % (RUN_STATS["http429"], RUN_STATS["deep_fail"]))
    log("      기준시각 %s · 세션 %s" % (snap["data_time"], snap["session"]["label"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
