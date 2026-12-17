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

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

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
var __ls={"pos:005930":"{\"avg\":170000,\"qty\":10,\"memo\":\"1차 분할\"}"};
var localStorage={getItem:function(k){return Object.prototype.hasOwnProperty.call(__ls,k)?__ls[k]:null;},
  setItem:function(k,v){__ls[k]=String(v);},removeItem:function(k){delete __ls[k];},
  key:function(i){var ks=Object.keys(__ls);return i<ks.length?ks[i]:null;},get length(){return Object.keys(__ls).length;}};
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
OUT.pos = (function(){var p=posOf("005930");return p?(p.avg+"/"+p.qty+"/"+p.memo):"none";})();
OUT.posMissing = posOf("000660")?"found":"none";
OUT.signed = signedWon(123456)+"|"+signedWon(-123456);
OUT.watchLt = watchLtBar().length>0 ? "has" : "nope";
OUT.regime = renderRegime(T_DATA);
OUT.longterm = renderLongTerm(T_DATA);
OUT.longtermTab = renderLongTermTab(T_DATA);
OUT.tabs = TABS.map(function(t){return t.id+"|"+t.label;}).join(",");
OUT.sheet = sheetHTML(T_STOCK);
S.watch[T_STOCK.code] = T_STOCK.name;
OUT.sheetW = sheetHTML(T_STOCK);
OUT.fallback = fallbackHTML("000660","SK하이닉스");
OUT.built = builtLabel(T_DATA);
OUT.notice = noticeSmall();
OUT.fresh = freshInfo(T_DATA);
OUT.track = renderTrackRecord(T_DATA);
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

# ---- 5) 장기 투자 핵심 종목 8종목 (전용 탭 · 관심담기 · 상세 JSON)
need("longterm", "장기 투자 핵심 종목", "장기투자 8종목 관심담기", "2027~2030", "분할",
     "미국 병행 참고 종목", "전력", "정유", "AI코어")
need("longtermTab", "장기 투자 핵심 종목", "장기투자 8종목 관심담기", "2027~2030", "분할",
     "미국 병행 참고 종목", "전력", "정유", "AI코어", "읽는 법")
# 상단 탭바: 매수추천 바로 다음에 장기투자 전용 탭
TAB_WANT = "home|홈,regime|시장국면,picks|매수추천,longterm|장기투자,supply|수급 선행,reports|리포트,market|업종·시장,watch|관심종목"
if out.get("tabs") != TAB_WANT:
    fails.append("TABS: %r (need %r)" % (out.get("tabs"), TAB_WANT))
if "longterm:renderLongTermTab" not in html:
    fails.append("index.html: 장기투자 탭 렌더 디스패치 없음")
# 홈은 긴 장기투자 섹션 대신 바로가기 카드만 두고 스크롤 부담 경감
need("home", "장기 투자 핵심 종목", 'id="goLongTerm"', "보러가기")
if 'class="lt-group"' in (out.get("home") or "") or "미국 병행 참고 종목" in (out.get("home") or ""):
    fails.append("home: 장기투자 전체 섹션이 남아 있음(중복)")
if 'id="goLongTerm"' not in (out.get("home") or ""):
    fails.append("home: goLongTerm 바로가기 버튼 없음")
need("watchEmpty", "장기 투자 핵심 종목", "장기투자 8종목 관심담기")
lt = live.get("long_term_picks") or {}
lt_items = lt.get("items") or []
LT_WANT = ["267260", "298040", "010120", "034020", "010950", "078930", "000660", "005930"]
if len(lt_items) != 8:
    fails.append("long_term_picks: item count %d (need 8)" % len(lt_items))
if lt.get("count") != len(lt_items):
    fails.append("long_term_picks.count %r != items %d" % (lt.get("count"), len(lt_items)))
lt_codes = [x.get("code") for x in lt_items]
for c in LT_WANT:
    if c not in lt_codes:
        fails.append("long_term_picks: %s 누락" % c)
for it in lt_items:
    for k in ("code", "name", "price", "ratio", "score", "theme", "thesis", "entry_hint"):
        if it.get(k) in (None, ""):
            fails.append("long_term_picks %s: missing field %s" % (it.get("code"), k))
    if it.get("code") not in (mf.get("stocks") or []):
        fails.append("long_term_picks %s: manifest에 없음(클릭 상세 불가)" % it.get("code"))
    if not os.path.exists(REPO + "/data/stocks/%s.json" % it.get("code")):
        fails.append("long_term_picks %s: stocks json 없음" % it.get("code"))
    if it.get("name") and it["name"] not in (out.get("longtermTab") or ""):
        fails.append("long_term_picks %s: 탭에 렌더되지 않음" % it.get("code"))
if set(mf.get("long_term") or []) != set(lt_codes):
    fails.append("manifest.long_term 불일치: %r" % (mf.get("long_term"),))
groups = lt.get("groups") or []
if [len(g.get("items") or []) for g in groups] != [4, 2, 2]:
    fails.append("long_term_picks.groups 구성 이상: %r" % ([len(g.get("items") or []) for g in groups],))
us_codes = [x.get("ticker") for x in (live.get("us_themes") or [])]
for t in ("GEV", "ETN", "VRT", "VLO", "MSFT", "GOOGL"):
    if t not in us_codes:
        fails.append("us_themes: %s 누락" % t)

# ---- 3) 두 점수 체계 라벨 구분 (익일 적합도 / 5축 기본)
need("home", '>익일</span>', "익일 적합도", '>기본</span>')
need("picks", '>기본</span>', "5축 기본 점수", "점수 구분", '>익일</span>')
need("sheet", '>기본</span>')
if "알파 스코어" in (out.get("home") or ""):
    fails.append("home: '알파 스코어' 라벨이 남아 있음")

# ---- 4) 데이터 신선도 배지
fresh = out.get("fresh") or {}
if not isinstance(fresh, dict) or "갱신" not in str(fresh.get("text", "")):
    fails.append("freshInfo: unexpected %r" % (fresh,))
if 'id="freshBadge"' not in html:
    fails.append("index.html: freshBadge 없음")
if "updateFresh" not in html:
    fails.append("index.html: updateFresh 없음")

# ---- 1) 상세 JSON 커버리지 (시총 상위 + 추천·수급·리포트)
repo_stocks = sorted(f[:-5] for f in os.listdir(REPO + "/data/stocks") if f.endswith(".json"))
if len(repo_stocks) < 250:
    fails.append("stocks coverage: %d files (<250)" % len(repo_stocks))
if set(repo_stocks) != set(mf.get("stocks") or []):
    fails.append("stocks coverage: manifest 불일치 (files %d / manifest %d)"
                 % (len(repo_stocks), len(mf.get("stocks") or [])))
if mf.get("stocks_count") != len(repo_stocks):
    fails.append("manifest.stocks_count %r != %d" % (mf.get("stocks_count"), len(repo_stocks)))
uni_by_cap = sorted((uni.get("items") or []), key=lambda x: -(x.get("cap") or 0))

def _skip_detail(name):
    n = (name or "").upper().replace(" ", "")
    brands = ("KODEX", "TIGER", "ARIRANG", "KBSTAR", "ACE", "SOL", "HANARO", "PLUS", "KOSEF",
              "TIMEFOLIO", "RISE", "WON", "BNK", "ETN", "ETF")
    if any(n.startswith(b) for b in brands):
        return True
    if any(k in (name or "") for k in ("레버리지", "인버스", "스팩", "ETF", "ETN")):
        return True
    return bool(re.search(r"\d?우B?$", (name or "").strip()))

top_cap = [x for x in uni_by_cap if not _skip_detail(x.get("name"))][:100]
for x in top_cap:
    if x["code"] not in repo_stocks:
        fails.append("시총 상위 종목 %s(%s) 상세 JSON 없음" % (x["name"], x["code"]))

# ---- 2) 추천 이력 · 사후 검증
hp = REPO + "/data/history/picks_history.json"
hist = {}
if not os.path.exists(hp):
    fails.append("picks_history.json 없음")
else:
    hist = json.load(open(hp, encoding="utf-8"))
    days = hist.get("days") or {}
    if not days:
        fails.append("picks_history: days 비어 있음")
    base = (live.get("tomorrow_picks") or {}).get("base_date")
    if base and base not in days:
        if (live.get("session") or {}).get("state") == "OPEN":
            pass          # 장중 빌드: 당일 기록은 15:30 이후 빌드에서 생성된다
        else:
            fails.append("picks_history: %s 기록 없음" % base)
    else:
        rec = days.get(base) or {}
        codes = [x.get("code") for x in rec.get("items") or []]
        tp_codes = [x["code"] for x in ((live.get("tomorrow_picks") or {}).get("items") or [])]
        for c in tp_codes:
            if c not in codes:
                fails.append("picks_history: tomorrow pick %s 미기록" % c)
        for x in rec.get("items") or []:
            if not x.get("base_price"):
                fails.append("picks_history: %s base_price 없음" % x.get("code"))
            if x.get("code") not in repo_stocks:
                fails.append("picks_history: %s 상세 JSON 없음(클릭 404)" % x.get("code"))

tr = live.get("track_record") or {}
if not tr.get("ok") or not tr.get("days_detail"):
    fails.append("live.track_record 비어 있음")
else:
    if tr.get("note") and "이력 누적 시작" not in tr["note"] and tr.get("days", 0) <= 1:
        fails.append("track_record.note: %r" % tr["note"])
    for day in tr["days_detail"]:
        for it in day.get("items") or []:
            for k in ("code", "name", "kind", "base_price"):
                if it.get(k) in (None, "", 0) and k != "base_price":
                    fails.append("track_record %s: missing %s" % (it.get("code"), k))
            if it.get("code") not in repo_stocks:
                fails.append("track_record %s: 상세 JSON 없음" % it.get("code"))
need("home", "추천 성적표", "사후 검증")
need("picks", "추천 성적표")
need("track", "추천 성적표", "기준가", "익일 종가", "익일 추천", "T+5", "T+20")

# ---- 관심종목 손익·메모 (매수가·수량·메모 저장 → 평가손익 계산)
need("watchOne", "내 손익", "관심종목", 'data-edit="1"', "평가손익", "수익률")
if out.get("pos") != "170000/10/1차 분할":
    fails.append("posOf: %r" % (out.get("pos"),))
if out.get("posMissing") != "none":
    fails.append("posOf(미기록): %r" % (out.get("posMissing"),))
if out.get("signed") != "+123,456원|-123,456원":
    fails.append("signedWon: %r" % (out.get("signed"),))
if out.get("watchLt") != "has":
    fails.append("watchLtBar: %r" % (out.get("watchLt"),))
if 'id="posSheet"' not in html or 'id="posMask"' not in html:
    fails.append("index.html: 손익 기록 시트 없음")
if "function paintWatchNumbers" not in html or "function openPos" not in html:
    fails.append("index.html: 손익 렌더/편집 함수 없음")
if '#posMask' not in html:
    fails.append("index.html: posMask 이벤트 없음")
need("sheetW", 'id="shPos"', "손익·메모")

# ---- 헤르메스(np1) 핵심 원리 반영
hm = live.get("hermes") or {}
need("regime", "4국면", "수급 다이버전스", "3시장 국면", "투자 행동 브리지", "매크로 수혜 섹터",
     "시장 폭 · 바닥(FTD) · 천장(분배일)")
need("market", "시장 폭 · 바닥(FTD) · 천장(분배일)", "AI 에이전트 · 증권사 MCP 연동", 'id="btnMcpTopCopy"')
need("sheet", "1R 포지션 사이징", 'id="psBudget"', 'id="shMcpCopy"')
if "regime:renderRegime" not in html:
    fails.append("index.html: 시장국면 탭 렌더 디스패치 없음")
if not hm.get("version"):
    fails.append("hermes: version 없음")
mk = hm.get("market") or {}
if mk.get("phase") not in (1, 2, 3, 4):
    fails.append("hermes.market.phase: %r" % (mk.get("phase"),))
if not mk.get("alert"):
    fails.append("hermes.market.alert 없음")
if not (mk.get("evidence") or []):
    fails.append("hermes.market.evidence 없음")
if not hm.get("bridge") or len(hm["bridge"]) != 3:
    fails.append("hermes.bridge: 3줄 브리지 아님 %r" % (hm.get("bridge"),))
if len(hm.get("markets") or []) != 3:
    fails.append("hermes.markets: 3시장 아님")
for m in hm.get("markets") or []:
    if m.get("phase") is None and not m.get("ok"):
        fails.append("hermes.markets %s: phase 미산출" % m.get("code"))
fl = hm.get("flow") or {}
if fl and fl.get("days") and not fl.get("label"):
    fails.append("hermes.flow: 라벨 없음")
pb = (hm.get("pullback") or {})
if not pb.get("items"):
    fails.append("hermes.pullback: 후보 없음")
for it in pb.get("items") or []:
    for k in ("code", "name", "score", "badge", "line", "verdict"):
        if it.get(k) in (None, ""):
            fails.append("pullback %s: missing %s" % (it.get("code"), k))
    if it.get("code") not in repo_stocks:
        fails.append("pullback %s: 상세 JSON 없음" % it.get("code"))
if pb.get("items") and (pb["items"][0].get("name") or "") not in (out.get("picks") or ""):
    fails.append("picks: 눌림목 후보가 렌더되지 않음")
if "R-179 v4" not in (out.get("picks") or ""):
    fails.append("picks: R-179 v4 섹션 없음")
# 3단계 판정·S/A/B·낙폭 등급이 종목 카드/상세에 붙었는지
for it in (live.get("picks") or [])[:3]:
    h = (it.get("hermes") or {})
    if not h.get("verdict") or h["verdict"].get("stage") not in ("매수", "보유", "매도"):
        fails.append("picks %s: 3단계 판정 없음" % it.get("code"))
    if not (h.get("pull") or {}).get("badge"):
        fails.append("picks %s: 눌림목 배지 없음" % it.get("code"))
need("sheet", "헤르메스 판정", "신호 분해")
if not (stock.get("hermes") or {}).get("checks"):
    fails.append("stocks/%s: 눌림목 조건 체크리스트 없음" % pick)
bf = hm.get("breadth_ftd") or {}
if not bf or bf.get("ma20_above_pct") is None:
    fails.append("hermes.breadth_ftd: MA20 상회 비율 없음")
vc = hm.get("vcp_candidates") or {}
if vc.get("items") and "VCP 변동성 수축" not in (out.get("picks") or ""):
    fails.append("picks: VCP 변동성 수축 섹션 미렌더")
hr = (tr.get("summary") or {}).get("horizons") or {}
for h in ("1", "5", "20"):
    if h not in hr:
        fails.append("track_record: T+%s 지평 없음" % h)
if "T+5" not in (out.get("track") or ""):
    fails.append("track_record: T+5 열 없음")
if not (tr.get("horizons") or []):
    fails.append("track_record.horizons 없음")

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
for sec in ("home", "picks", "supply", "reports", "market", "watchOne", "watchEmpty", "sheet",
            "fallback", "longterm", "longtermTab", "regime", "sheetW"):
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
