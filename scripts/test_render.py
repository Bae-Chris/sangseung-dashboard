#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""index.html 렌더러를 실제 data/*.json 으로 실행해 보는 오프라인 검증 하네스.
DOM 없이 renderHome/renderPicks/renderSupply/renderReports/renderMarket/sheetHTML/
fallbackHTML 을 호출해 생성 HTML을 검사합니다 (dukpy = ES5 엔진)."""
import json
import os
import re
import sys
import dukpy

REPO = "work/repos/sangseung-dashboard"

html = open(REPO + "/index.html", encoding="utf-8").read()
js = re.findall(r"<script>(.*?)</script>", html, re.S)[0]
live = json.load(open(REPO + "/data/live.json", encoding="utf-8"))
uni = json.load(open(REPO + "/data/universe.json", encoding="utf-8"))
mf = json.load(open(REPO + "/data/manifest.json", encoding="utf-8"))
pick = live["picks"][0]["code"]
stock = json.load(open(REPO + "/data/stocks/%s.json" % pick, encoding="utf-8"))

stub = r"""
var __nodes={};
function __node(){return {textContent:"",className:"",innerHTML:"",title:"",
  classList:{add:function(){},remove:function(){},contains:function(){return false;},toggle:function(){}},
  addEventListener:function(){},setAttribute:function(){},getAttribute:function(){return "dark";},
  querySelector:function(){return __node();},querySelectorAll:function(){return [];},
  appendChild:function(){},dataset:{},style:{}};}
var document={querySelector:function(){return __node();},querySelectorAll:function(){return [];},
  documentElement:{setAttribute:function(){},getAttribute:function(){return "dark";}},
  body:{style:{},setAttribute:function(){}},addEventListener:function(){},hidden:false,
  createElement:function(){return __node();}};
var window={matchMedia:function(){return {matches:false};},addEventListener:function(){}};
var localStorage={getItem:function(){return null;},setItem:function(){},removeItem:function(){},
  key:function(){return null;},length:0};
var sessionStorage={getItem:function(){return null;},setItem:function(){}};
var navigator={userAgent:"test"};
function fetch(){return {then:function(){return {catch:function(){}};}};}
var AbortController=undefined;
"""

# boot() 호출을 검증 코드로 교체
js = js.replace("boot();\n})();", r"""
S.data = T_DATA;
S.watch = {};
UNI = T_UNI; UNI_MAP = {}; T_UNI.items.forEach(function(x){UNI_MAP[x.code]=x;});
MF = T_MF;
var OUT = {};
OUT.home = renderHome(T_DATA);
OUT.picks = renderPicks(T_DATA);
OUT.supply = renderSupply(T_DATA);
OUT.reports = renderReports(T_DATA);
OUT.market = renderMarket(T_DATA);
OUT.watchEmpty = renderWatch(T_DATA);
S.watch = {"005930":"삼성전자"};
OUT.watchOne = renderWatch(T_DATA);
OUT.sheet = sheetHTML(T_STOCK);
OUT.fallback = fallbackHTML("000660","SK하이닉스");
OUT.built = builtLabel(T_DATA);
OUT.notice = noticeSmall();
OUT.search = searchUniverse(T_UNI.items, "삼성").map(function(x){return x.code+":"+x.name;}).join(",");
OUT.search2 = searchUniverse(T_UNI.items, "005930").map(function(x){return x.code+":"+x.name;}).join(",");
window.__OUT = OUT;
})();""")

if "window.__OUT" not in js:
    print("FAIL: injection point not found")
    sys.exit(1)

pre = ("var T_DATA=%s;\nvar T_UNI=%s;\nvar T_STOCK=%s;\nvar T_MF=%s;\n"
       % (json.dumps(live, ensure_ascii=False), json.dumps(uni, ensure_ascii=False),
          json.dumps(stock, ensure_ascii=False), json.dumps(mf, ensure_ascii=False)))

interp = dukpy.JSInterpreter()
try:
    interp.evaljs(stub + pre + js)
except Exception as e:
    print("JS RUNTIME ERROR:\n", e)
    sys.exit(1)

out = interp.evaljs("window.__OUT")
fails = []

def need(name, *subs):
    h = out.get(name) or ""
    if not h:
        fails.append("%s: empty output" % name)
        return
    for s in subs:
        if s not in h:
            fails.append("%s: missing %r" % (name, s))
    if "undefined" in h:
        fails.append("%s: contains 'undefined' -> %s" % (name, h[max(0, h.find("undefined") - 60):h.find("undefined") + 40]))

need("home", "시장 온도", "다음 거래일 선행 온도", "선행 레이더", "글로벌 선행 지표", "오늘의 선행 신호",
     live["picks"][0]["name"])
need("picks", "산정", live["picks"][0]["name"], "장세")
need("supply", "수급 선행", live["supply"][0]["name"])
need("reports", "최신 종목 리포트", live["reports"][0]["name"])
need("market", "업종 순환매", live["industries"][0]["name"], "시장 폭", "수집 소스")
need("watchEmpty", "아직 담은 종목이 없습니다")
need("watchOne", "삼성전자")
need("sheet", stock["name"], "신호 분해", "60일 주가", "수급 (최근 3거래일)", "관심종목")
need("fallback", "SK하이닉스", "finance.naver.com/item/main.naver?code=000660", "네이버 증권에서")
need("notice", "데이터 생성")

# ---- 익일(내일) 투자 추천 종목 ----
tp = live.get("tomorrow_picks") or {}
tp_items = tp.get("items") or []
need("home", "내일 투자 추천 종목", "공략", "리스크")
need("picks", "내일 투자 추천 종목")
if not (5 <= len(tp_items) <= 7):
    fails.append("tomorrow_picks: item count %d (need 5~7)" % len(tp_items))
if not tp.get("target_date"):
    fails.append("tomorrow_picks: missing target_date")
for it in tp_items:
    for k in ("code", "name", "price", "change_pct", "score", "reason",
              "strategy", "target_hint", "risk"):
        if it.get(k) in (None, ""):
            fails.append("tomorrow_picks %s: missing field %s" % (it.get("code"), k))
    if it["code"] not in (mf.get("stocks") or []):
        fails.append("tomorrow_picks %s: not in manifest.stocks" % it["code"])
    if not os.path.exists(REPO + "/data/stocks/%s.json" % it["code"]):
        fails.append("tomorrow_picks %s: no stocks json" % it["code"])
    if it.get("name") and it["name"] not in (out.get("home") or ""):
        fails.append("tomorrow_picks %s: not rendered in home" % it["code"])

# 태그 균형 검사 (렌더 결과가 깨진 마크업이면 레이아웃이 무너짐)
for sec in ("home", "picks", "supply", "reports", "market", "watchOne", "sheet", "fallback"):
    h = out.get(sec) or ""
    for tag in ("div", "article", "button"):
        o = len(re.findall(r"<%s[ >]" % tag, h))
        c = len(re.findall(r"</%s>" % tag, h))
        if o != c:
            fails.append("%s: <%s> open=%d close=%d" % (sec, tag, o, c))

print("built badge      :", out.get("built"))
print("search '삼성'     :", (out.get("search") or "")[:80])
print("search '005930'  :", out.get("search2"))
print("home html chars  :", len(out.get("home") or ""))
print("sheet html chars :", len(out.get("sheet") or ""))
print("picks html chars :", len(out.get("picks") or ""))
if fails:
    print("\nFAILURES:")
    for f in fails:
        print(" -", f)
    sys.exit(1)
print("\nALL RENDER CHECKS PASSED")
