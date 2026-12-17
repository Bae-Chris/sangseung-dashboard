# -*- coding: utf-8 -*-
"""헤르메스(np1) 핵심 원리 브리지 — 상승 데쉬보드 계산 모듈.

출처(정본): github.com/newparadigm-investment/hermes-stock-investment-skills
  · skills/np1-chart-only-analysis
    + equity-market-research/references/leader-pullback-hybrid-alert-workflow-20260626.md
      → R-179 v4 20일선 눌림목 (주도주 조정 거래량 감소·20일선 근접·손익비 1.5배)
  · skills/np1-macro-forecast → 4국면·급변동 경보·수급 다이버전스·투자 행동 브리지
  · skills/np1-three-stage-stock-analysis → 매수/보유/매도 3단계 판정
  · skills/np1-stock-cycle-analysis → 고점 대비 낙폭 4등급(A~D)
  · skills/tenbagger-research → S/A/B 등급 골격(이 대시보드에서는 '신호 등급'으로 적응)
  · equity-market-research/references/recommendation-performance-review-workflow.md
    → T+1·T+5·T+20 사후 채점·적중률

원칙
  · 이 모듈은 순수 계산만 한다(네트워크·파일 접근 없음).
  · 봉·종가 시계열은 항상 '최신순'(index 0 = 가장 최근 거래일)으로 받는다.
  · 확인할 수 없는 값은 0으로 채우지 않고 None + '확인 불가' 문구로 남긴다.
  · 여기서 나오는 판정은 정량 신호이며 매수 권유가 아니다.
"""

import math

# 데이터 한도: 종목 일봉은 60봉(pageSize=60)만 받으므로 MA120·MA200은 계산하지 않는다.
MAX_BARS = 60
MIN_BARS = 30          # 이보다 짧으면 눌림목 판정을 하지 않는다
HORIZONS = (1, 5, 20)  # 사후 채점 지평(T+1·T+5·T+20)


# ------------------------------------------------------------------ 기초 통계
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _std(xs):
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _r(x, n=2):
    return None if x is None else round(x, n)


def ma(desc, n):
    """이동평균(최신순 시계열). 봉이 모자라면 None."""
    if not desc or len(desc) < n:
        return None
    return _mean(desc[:n])


def ma_slope(desc, n, lookback=5):
    """이평선 기울기(%): 현재 MA(n) 대비 lookback봉 전 MA(n)."""
    a = ma(desc, n)
    b = ma(desc[lookback:], n)
    if not a or not b:
        return None
    return (a / b - 1.0) * 100.0


def ret_pct(desc, n):
    """n거래일 수익률(%)."""
    if not desc or len(desc) <= n:
        return None
    base = desc[n]
    if not base:
        return None
    return (desc[0] / base - 1.0) * 100.0


def ann_vol(desc, n=20):
    """일간 수익률 표준편차 → 연율 변동성(%)."""
    if not desc or len(desc) < n + 1:
        return None
    rets = []
    for i in range(n):
        a, b = desc[i], desc[i + 1]
        if a and b:
            rets.append(a / b - 1.0)
    sd = _std(rets)
    return None if sd is None else sd * math.sqrt(252) * 100.0


def bars_of(candles):
    """네이버 캔들(최신순) → [{d,o,h,l,c,v}] 최신순."""
    out = []
    for c in candles or []:
        try:
            close = float(str(c.get("closePrice")).replace(",", ""))
        except Exception:
            continue
        if not close:
            continue

        def f(key):
            try:
                return float(str(c.get(key)).replace(",", ""))
            except Exception:
                return None

        out.append({
            "d": str(c.get("localTradedAt") or "")[:10],
            "o": f("openPrice"), "h": f("highPrice"), "l": f("lowPrice"),
            "c": close,
            "v": f("accumulatedTradingVolume") or 0.0,
            "r": f("fluctuationsRatio"),
        })
    return out


def series_of(bars):
    return [b["c"] for b in bars if b.get("c")]


def vols_of(bars):
    return [b.get("v") or 0.0 for b in bars]


# ------------------------------------------------------------------ 낙폭 4등급
def drawdown_grade(dd_pct):
    """np1-stock-cycle-analysis 낙폭 4등급.
    d = (저점 ÷ 기준 고점 − 1)×100, A가 가장 깊고 D가 가장 약하다.
    경계값은 반올림 전 원시값으로 판정한다."""
    if dd_pct is None:
        return {"grade": "–", "zone": "판정 불가", "label": "낙폭 판정 불가"}
    d = dd_pct
    if d <= -35:
        g, z = "A", "A (d ≤ -35%)"
    elif d <= -30:
        g, z = "B", "B (-35% < d ≤ -30%)"
    elif d <= -25:
        g, z = "C", "C (-30% < d ≤ -25%)"
    elif d <= -20:
        g, z = "D", "D (-25% < d ≤ -20%)"
    else:
        g, z = "–", "등급 외 (20% 미만 조정)"
    return {"grade": g, "zone": z, "dd": _r(d, 1),
            "label": ("낙폭 %s등급" % g) if g != "–" else "낙폭 등급 외"}


# ------------------------------------------------------------------ R-179 v4 20일선 눌림목
def _touch_clusters(desc, tol=0.03, window=25):
    """최근 window봉에서 20일선 근접(|이격| ≤ tol) 봉의 '군집' 수와 현재 위치.
    군집이 2개 이상이고 마지막 봉도 근접이면 2차 눌림목으로 본다."""
    hits = []
    for i in range(0, min(window, len(desc) - 20)):
        m = _mean(desc[i:i + 20])
        if not m:
            continue
        if abs(desc[i] / m - 1.0) <= tol:
            hits.append(i)
    if not hits:
        return {"touches": 0, "clusters": 0, "current": False}
    clusters = 1
    prev = hits[0]
    for h in hits[1:]:
        if h - prev >= 4:          # 4봉 이상 벌어지면 다른 눌림으로 센다
            clusters += 1
        prev = h
    return {"touches": len(hits), "clusters": clusters, "current": hits and hits[0] <= 1}


def pullback_signal(bars, price=None, high52=None, bench_ret60=None):
    """R-179 v4 20일선 눌림목 선행 시그널.

    박대표님 승인 조합(leader-pullback-hybrid-alert-workflow):
      주도주 상대강도 우수 · 20/60일선 우상향 · 20일선(또는 지지선) 근접 ·
      조정 중 거래량 감소 · 전고점 대비 -8~-18% 눌림 · 손익비 1.5배 이상.
    실패 신호: 고점 대량거래 후 급락, 긴 윗꼬리 반복, 20일선 회복 실패, 60일선 이탈,
              반등 거래량 부족.
    """
    out = {"ok": False, "score": 0, "label": "판정 불가", "badge": "–",
           "stage": "데이터 부족", "checks": [], "fails": [], "line": "일봉 데이터가 부족해 눌림목 판정을 하지 않습니다."}
    desc = series_of(bars)
    if len(desc) < MIN_BARS:
        out["bars"] = len(desc)
        return out
    vols = vols_of(bars)
    px = price or desc[0]
    ma20, ma60 = ma(desc, 20), ma(desc, 60)
    s20, s60 = ma_slope(desc, 20), ma_slope(desc, 60)
    d20 = (px / ma20 - 1.0) * 100.0 if ma20 else None
    d60 = (px / ma60 - 1.0) * 100.0 if ma60 else None
    hi = max(desc[:MAX_BARS])
    dd60 = (px / hi - 1.0) * 100.0 if hi else None
    dd52 = (px / high52 - 1.0) * 100.0 if high52 else None
    rs60 = ret_pct(desc, min(59, len(desc) - 1))
    if rs60 is not None and bench_ret60 is not None:
        rs60_rel = rs60 - bench_ret60
    else:
        rs60_rel = None
    # 조정 중 거래량 감소: 당일(부분 거래량)은 제외하고 직전 5일 vs 직전 20일
    v5, v20 = _mean(vols[1:6]), _mean(vols[1:21])
    shrink = (v5 / v20) if (v5 and v20) else None
    # 반등 확인: 당일 상승 + 5일선 위
    ma5 = ma(desc, 5)
    rebound = bool(len(desc) > 1 and desc[0] > desc[1] and ma5 and desc[0] >= ma5)
    # 손익비: 목표 = 60일 고점(전고점), 손절 = 20일선 -3%와 최근 3봉 저가 중 낮은 쪽
    lows = [b["l"] for b in bars[:3] if b.get("l")]
    stop_ref = min([x for x in [ma20 * 0.97 if ma20 else None] + lows if x] or [0]) or None
    target = hi
    rr = None
    if target and stop_ref and px > stop_ref:
        rr = (target - px) / (px - stop_ref)
        if rr <= 0:
            rr = None
    rr_disp = min(rr, 9.99) if rr is not None else None
    cur = _touch_clusters(desc)

    checks = []

    def add(k, ok, note=""):
        checks.append({"k": k, "ok": bool(ok), "v": note})

    # 1) 추세 (20/60일선 우상향) — 25점
    p_trend = 0
    if s20 is not None:
        p_trend += 12 if s20 > 0 else 0
        add("20일선 우상향", s20 > 0, "%+.2f%%/5봉" % s20)
    if s60 is not None:
        p_trend += 8 if s60 > 0 else 0
        add("60일선 우상향", s60 > 0, "%+.2f%%/5봉" % s60)
    above60 = bool(ma60 and px > ma60)
    p_trend += 5 if above60 else 0
    add("60일선 위", above60, ("%+.1f%%" % d60) if d60 is not None else "")

    # 2) 20일선 근접 — 25점
    p_pos = 0
    if d20 is not None:
        if -3 <= d20 <= 3:
            p_pos = 25
        elif -6 <= d20 < -3 or 3 < d20 <= 6:
            p_pos = 12
    add("20일선 근접(-3~+3%)", p_pos == 25, ("%+.1f%%" % d20) if d20 is not None else "확인 불가")

    # 3) 눌림 깊이 -8~-18% — 15점
    p_dd = 0
    if dd60 is not None:
        if -18 <= dd60 <= -8:
            p_dd = 15
        elif -25 <= dd60 < -18 or -8 < dd60 <= -4:
            p_dd = 8
    add("전고점 대비 -8~-18% 눌림", p_dd == 15, ("%+.1f%%" % dd60) if dd60 is not None else "확인 불가")

    # 4) 조정 중 거래량 감소 — 15점
    p_vol = 0
    if shrink is not None:
        if shrink <= 0.70:
            p_vol = 15
        elif shrink <= 0.90:
            p_vol = 11
        elif shrink <= 1.00:
            p_vol = 5
    add("조정 중 거래량 감소", shrink is not None and shrink <= 0.90,
        ("5일/20일 %.2f배" % shrink) if shrink is not None else "확인 불가")

    # 5) 상대강도 — 10점
    p_rs = 0
    if rs60_rel is not None:
        if rs60_rel > 5:
            p_rs = 10
        elif rs60_rel > 0:
            p_rs = 7
        elif rs60_rel > -5:
            p_rs = 3
    add("60일 상대강도(지수 대비)", rs60_rel is not None and rs60_rel > 0,
        ("%+.1f%%p" % rs60_rel) if rs60_rel is not None else "확인 불가")

    # 6) 반등 확인 — 10점
    p_reb = 10 if rebound else 0
    add("반등 확인(상승+5일선 위)", rebound, "")

    # 7) 손익비 — 10점
    p_rr = 0
    if rr is not None:
        if rr >= 2.0:
            p_rr = 10
        elif rr >= 1.5:
            p_rr = 7
        elif rr >= 1.2:
            p_rr = 3
    add("손익비 1.5배 이상", rr is not None and rr >= 1.5,
        ("%.2f배" % rr) if rr is not None else "확인 불가")

    score = p_trend + p_pos + p_dd + p_vol + p_rs + p_reb + p_rr

    # 실패 신호(하드 감점)
    fails = []
    if ma60 and px < ma60 * 0.98:
        score -= 20
        fails.append("60일선 이탈")
    if d20 is not None and d20 < -8:
        score -= 10
        fails.append("20일선 회복 실패(이격 %+.1f%%)" % d20)
    if d20 is not None and d20 > 10:
        score -= 12
        fails.append("20일선 이격 과대(+%.1f%%)" % d20)
    upper_tails = 0
    for b in bars[:10]:
        h, l, o, c = b.get("h"), b.get("l"), b.get("o"), b.get("c")
        if None in (h, l, o, c) or not h or not l:
            continue
        rng = h - l
        if rng > 0 and (h - max(o, c)) / rng >= 0.6 and (h - l) >= (o + c) / 2.0 * 0.005:
            upper_tails += 1
    if upper_tails >= 3:
        score -= 10
        fails.append("긴 윗꼬리 %d회 반복" % upper_tails)
    heavy_down = 0
    for i in range(1, 11):
        if i + 1 >= len(bars):
            break
        b, prev = bars[i], bars[i + 1]
        if b.get("v") and v20 and b["v"] >= v20 * 1.8 and b.get("c") and prev.get("c") and b["c"] < prev["c"] * 0.97:
            heavy_down += 1
    if heavy_down >= 1:
        score -= 8
        fails.append("고점 대량거래 후 급락")
    if shrink is not None and shrink > 1.4 and rebound:
        fails.append("반등 거래량 부족 아님(거래량 급증)")
    score = int(_clamp(round(score), 0, 100))

    # 라벨: 1차 / 2차 눌림목, 돌파 후 눌림
    recent_high = max(desc[1:6]) if len(desc) > 6 else None
    prior_high = max(desc[6:MAX_BARS]) if len(desc) > 7 else None
    breakout = bool(recent_high and prior_high and recent_high > prior_high)
    if score >= 75 and cur["clusters"] >= 2 and -3 <= (d20 or 0) <= 3:
        label, badge = "2차 눌림목", "2차 눌림"
    elif score >= 70 and -3 <= (d20 or 0) <= 3:
        label, badge = "1차 눌림목", "1차 눌림"
    elif score >= 60 and breakout:
        label, badge = "돌파 후 미니 눌림", "A-1 눌림"
    elif score >= 55:
        label, badge = "눌림목 후보", "후보"
    else:
        label, badge = "눌림목 아님", "–"

    stage = ("눌림 완성" if score >= 70 else "눌림 진행" if score >= 55 else
             "추세 훼손" if fails else "관찰")
    line_bits = []
    if d20 is not None:
        line_bits.append("20일선 %+.1f%%" % d20)
    if dd60 is not None:
        line_bits.append("전고점 %+.1f%%" % dd60)
    if shrink is not None:
        line_bits.append("거래량 %.2f배" % shrink)
    if rr is not None:
        line_bits.append("손익비 %.2f배" % min(rr, 9.99))
    out.update({
        "ok": True, "score": score, "label": label, "badge": badge, "stage": stage,
        "bars": len(desc),
        "ma20": _r(ma20, 1), "ma60": _r(ma60, 1),
        "d20": _r(d20, 1), "d60": _r(d60, 1),
        "ma20_slope": _r(s20, 2), "ma60_slope": _r(s60, 2),
        "dd60": _r(dd60, 1), "dd52": _r(dd52, 1),
        "rs60": _r(rs60, 1), "rs60_rel": _r(rs60_rel, 1),
        "vol_shrink": _r(shrink, 2), "rr": _r(rr_disp, 2), "rebound": rebound,
        "touch_clusters": cur["clusters"], "breakout": breakout,
        "target": int(round(target)) if target else None,
        "stop": int(round(stop_ref)) if stop_ref else None,
        "checks": checks, "fails": fails,
        "line": " · ".join(line_bits),
        "basis": ("R-179 v4 20일선 눌림목(주도주 추세·20일선 근접·거래량 수축·손익비 1.5배). "
                  "일봉 60봉 한도라 MA120·MA200은 판정에서 제외했습니다."),
    })
    return out


# ------------------------------------------------------------------ 3단계 판정 · S/A/B 신호 등급
def verdict(score, parts, pull, cyc, risks, supply_days=0, bars=0):
    """np1-three-stage-stock-analysis의 결론 3단계(매수/보유/매도)를
    대시보드 정량 신호로 적응한 판정. tenbagger의 S/A/B는 '신호 등급'으로 쓴다.

    · 매수  = 눌림목 신호가 살아 있고 5축 점수·수급이 함께 받쳐줄 때
    · 보유  = 추세는 유지되지만 진입 자리가 아니거나 신호가 엇갈릴 때
    · 매도  = 추세 훼손(60일선 이탈·낙폭 심화·실패 신호)일 때 (보유 중이면 비중 축소)
    """
    score = score or 0
    ps = (pull or {}).get("score") or 0
    hard = []
    if pull and pull.get("fails"):
        hard += pull["fails"]
    d20 = (pull or {}).get("d20")
    dd = (pull or {}).get("dd60")
    if d20 is not None and d20 < -8:
        hard.append("20일선 -8% 이탈")
    deep = bool(dd is not None and dd <= -25)
    grade = "–"
    bad = bool(pull.get("fails")) or deep or (d20 is not None and d20 < -8)
    if bars and bars >= MIN_BARS and not bad:
        if ps >= 78 and score >= 62 and supply_days >= 2:
            grade = "S"
        elif ps >= 68 and score >= 55:
            grade = "A"
        elif ps >= 50 or (score >= 55 and ps >= 40):
            grade = "B"
    if ps >= 65 and score >= 50 and not hard and not deep:
        stage = "매수"
    elif score >= 42 and (d20 is None or d20 > -8) and not deep:
        stage = "보유"
    else:
        stage = "매도"
    # 자리(눌림목)는 좋은데 5축 점수가 낮아 '비추천'으로 굴러가면 오해가 크다:
    # 추세·자리가 살아 있으면 '보유(확인 후 접근)'로 둔다.
    if stage == "매도" and ps >= 70 and not hard and not deep and (d20 is None or d20 > -8):
        stage = "보유"
        note_fix = "눌림목 자리는 좋지만 5축 점수가 낮아 확인 후 분할 접근"
    else:
        note_fix = None
    if stage == "매도" and grade in ("S", "A"):
        grade = "B"
    tone = {"매수": "buy", "보유": "hold", "매도": "sell"}[stage]
    note = note_fix or {"매수": "눌림 자리에서 분할 접근 구간",
                        "보유": "추세 유지 · 신규 추격보다 조정 대기",
                        "매도": "추세 훼손 · 보유 중이면 비중 축소, 미보유면 회피"}[stage]
    why = []
    if pull and pull.get("ok"):
        why.append("R-179 %s %d점" % (pull.get("label"), ps))
    why.append("5축 %d점" % score)
    if supply_days >= 2:
        why.append("동반매집 %d일" % supply_days)
    if hard:
        why.append("경고 " + hard[0])
    return {"stage": stage, "tone": tone, "grade": grade, "note": note,
            "why": " · ".join(why[:3]), "warnings": hard[:2]}


# ------------------------------------------------------------------ 매크로 4국면
PHASES = {
    1: {"name": "1국면 · 하락 추세", "short": "하락 추세", "tone": "방어",
        "guide": "지수 60일선 아래 · 반등이 20일선을 회복하지 못한 구간입니다. 신규 진입은 줄이고 현금 비중을 지키며 수급이 먼저 돌아서는 종목만 관찰하세요."},
    2: {"name": "2국면 · 공포·선반영(바닥 경계)", "short": "공포·바닥권", "tone": "중립(분할 매수)",
        "guide": "낙폭 -20% 이하에 공포 지표가 극단입니다. 악재가 남아 있어도 관성적 하락 예측은 멈추고, 분할 매수와 바닥 다지기 여부를 확인하는 구간입니다."},
    3: {"name": "3국면 · 회복", "short": "회복", "tone": "공격",
        "guide": "60일선을 회복하고 저점 대비 반등이 이어지는 구간입니다. 주도 업종·수급 동반 종목의 눌림을 매수 자리로 쓰세요."},
    4: {"name": "4국면 · 과열(고점 경계)", "short": "과열", "tone": "방어(비중 축소)",
        "guide": "고점 -5% 이내에서 60일 수익률이 과열권입니다. 추격 매수보다 비중 축소와 손절선 관리, 신규 종목은 눌림 확인 후 접근하세요."},
}


def market_phase(closes_desc, vix=None, up_ratio=None):
    """np1-macro-forecast §3 2단 출력 ①국면 ②1개월 급변동 경보.
    국면은 60일 고점 대비 낙폭, 60일선 이격, 60일 수익률, 공포지수, 20일 실현변동성,
    상승종목 비율로 정한다. (1개월 실현변동성 1년 백분위는 1년 시계열이 없어 제외)"""
    out = {"ok": False, "phase": None, "alert": "확인 불가", "evidence": []}
    if not closes_desc or len(closes_desc) < 30:
        return out
    px = closes_desc[0]
    hi = max(closes_desc[:60])
    dd = (px / hi - 1.0) * 100.0 if hi else None
    m60 = ma(closes_desc, 60)
    d60 = (px / m60 - 1.0) * 100.0 if m60 else None
    r60 = ret_pct(closes_desc, min(59, len(closes_desc) - 1))
    r20 = ret_pct(closes_desc, min(20, len(closes_desc) - 1))
    r5 = ret_pct(closes_desc, min(5, len(closes_desc) - 1))
    vol = ann_vol(closes_desc, 20)
    low_after = min(closes_desc[:60])
    bounce = (px / low_after - 1.0) * 100.0 if low_after else None
    recovered20 = bool(len(closes_desc) > 20 and px > (_mean(closes_desc[:20]) or 0))

    fear = bool(dd is not None and dd <= -20 and (
        (vix is not None and vix >= 30) or (vol is not None and vol >= 25) or
        (up_ratio is not None and up_ratio <= 0.20)))
    overheat = bool(dd is not None and dd >= -5 and (
        (r60 is not None and r60 >= 15) or
        (d60 is not None and d60 >= 8 and r60 is not None and r60 >= 5)))
    if fear:
        phase = 2
    elif overheat:
        phase = 4
    elif d60 is not None and d60 < 0 and not (bounce is not None and bounce >= 15 and recovered20):
        phase = 1
    else:
        phase = 3

    sigma_m = (vol / math.sqrt(12)) if vol is not None else None
    trig = []
    if sigma_m is not None and sigma_m >= 5:
        trig.append("1개월 1σ %.1f%%" % sigma_m)
    if vix is not None and vix >= 25:
        trig.append("VIX %.1f" % vix)
    if r5 is not None and abs(r5) >= 5:
        trig.append("5거래일 %+.1f%%" % r5)
    if dd is not None and dd <= -15:
        trig.append("60일 낙폭 %+.0f%%" % dd)
    alert = ("급변동 위험(±5% 이상)" if trig else "정상 변동")
    p = PHASES[phase]
    ev = [
        {"k": "60일 고점 대비", "v": ("%+.1f%%" % dd) if dd is not None else "확인 불가"},
        {"k": "60일선 이격", "v": ("%+.1f%%" % d60) if d60 is not None else "확인 불가"},
        {"k": "60일 수익률", "v": ("%+.1f%%" % r60) if r60 is not None else "확인 불가"},
        {"k": "20일 실현변동성(연율)", "v": ("%.1f%%" % vol) if vol is not None else "확인 불가"},
        {"k": "VIX", "v": ("%.1f" % vix) if vix is not None else "확인 불가"},
        {"k": "상승종목 비율", "v": ("%.0f%%" % (up_ratio * 100)) if up_ratio is not None else "확인 불가"},
    ]
    out.update({
        "ok": True, "phase": phase, "name": p["name"], "short": p["short"],
        "tone": p["tone"], "guide": p["guide"], "alert": alert, "triggers": trig,
        "dd60": _r(dd, 1), "d60": _r(d60, 1), "ret60": _r(r60, 1), "ret20": _r(r20, 1),
        "ret5": _r(r5, 1), "vol20_ann": _r(vol, 1), "sigma_m": _r(sigma_m, 1),
        "bounce": _r(bounce, 1), "recovered20": recovered20,
        "evidence": ev,
        "basis": ("np1-macro-forecast 국면 규칙: 60일 고점 대비 낙폭·60일선 이격·60일 수익률·"
                  "공포지수(VIX)·20일 실현변동성·상승종목 비율. 1년 백분위·VKOSPI는 시계열 미확보로 제외."),
    })
    return out


# ------------------------------------------------------------------ 수급 다이버전스
def divergence_label(f, o, p):
    """np1-macro-forecast §4 주체별 수급 다이버전스 라벨."""
    if f is None or o is None or p is None:
        return {"label": "확인 불가", "tone": "none"}
    smart = f + o
    if smart > 0 and p < 0:
        return {"label": "외국인·기관 선취매(바닥)", "tone": "buy"}
    if smart < 0 and p > 0:
        return {"label": "개인 추격·고점 FOMO 경계", "tone": "sell"}
    if smart > 0 and p > 0:
        return {"label": "동반 유입", "tone": "buy"}
    if smart < 0 and p < 0:
        return {"label": "동반 이탈", "tone": "sell"}
    return {"label": "혼조", "tone": "none"}


def flow_divergence(rows, days=20):
    """rows: 종목별 20일 수급 [{d, f, o, p}] (f·o·p는 거래대금 원 단위 권장).
    합산해 20거래일 누적 외국인+기관 vs 개인을 만든다."""
    if not rows:
        return None
    by_date = {}
    for row in rows:
        for r in row or []:
            d = r.get("d")
            if not d:
                continue
            e = by_date.setdefault(d, {"f": 0.0, "o": 0.0, "p": 0.0})
            e["f"] += r.get("f") or 0.0
            e["o"] += r.get("o") or 0.0
            e["p"] += r.get("p") or 0.0
    dates = sorted(by_date.keys(), reverse=True)[:days]
    if not dates:
        return None
    f = sum(by_date[d]["f"] for d in dates)
    o = sum(by_date[d]["o"] for d in dates)
    p = sum(by_date[d]["p"] for d in dates)
    lab = divergence_label(f, o, p)
    # 5일(단기) 방향 — 20일과 반대면 전환 신호로 표시
    d5 = dates[:5]
    f5 = sum(by_date[d]["f"] for d in d5)
    o5 = sum(by_date[d]["o"] for d in d5)
    turn = None
    if len(d5) >= 3:
        if (f + o) < 0 and (f5 + o5) > 0:
            turn = "최근 5일 외국인·기관 순매수 전환"
        elif (f + o) > 0 and (f5 + o5) < 0:
            turn = "최근 5일 외국인·기관 순매도 전환"
    return {"days": len(dates), "f": f, "o": o, "p": p, "smart": f + o,
            "label": lab["label"], "tone": lab["tone"], "turn": turn,
            "f5": f5, "o5": o5,
            "basis": "시총 상위 20종목 %d거래일 누적 순매수 거래대금(원) — 시장 전체 수급의 대체 지표" % len(dates)}


def _pick_many(industries, words, reason, out, k=1):
    """업종 이름 목록에서 최대 k개를 골라 out에 담는다(중복 이름 제스)."""
    have = {h["name"] for h in out}
    n = 0
    for ind in industries or []:
        if n >= k:
            return
        nm = ind.get("name") or ""
        if nm in have:
            continue
        if any(w in nm for w in words):
            out.append({"name": nm, "ratio": ind.get("ratio"), "reason": reason})
            have.add(nm)
            n += 1


def sector_hints(globals_map, industries, phase):
    """np1-macro-forecast 투자 행동 브리지 ②: 매크로 수혜 유망 섹터 2~3개.
    미국 10년물·달러지수·유가·원화 방향에 맞춘 규칙 기반 참고값."""
    def g(sym, key="ratio"):
        return (globals_map.get(sym) or {}).get(key)

    def pick(words, reason, out, k=1):
        _pick_many(industries, words, reason, out, k)

    hits = []
    tnx_bp = g("^TNX", "bp")
    if tnx_bp is not None and tnx_bp >= 3:
        pick(["은행", "증권", "생명보험", "손해보험", "기타금융"],
             "미 10년물 상승(%+.0fbp) → 금리 수혜·성장주 부담" % tnx_bp, hits)
    elif tnx_bp is not None and tnx_bp <= -3:
        pick(["소프트웨어", "IT서비스", "반도체와반도체장비", "게임엔터테인먼트", "생물공학"],
             "미 10년물 하락(%+.0fbp) → 성장주 할인율 완화" % tnx_bp, hits)
    dxy = g("DX-Y.NYB")
    krw = g("KRW=X")
    if dxy is not None and dxy >= 0.3:
        pick(["식품", "음료", "담배", "무선통신서비스", "전기유틸리티", "가스유틸리티", "제약"],
             "달러 강세(DXY %+.2f%%) → 내수·방어 선호" % dxy, hits)
    if krw is not None and krw >= 0.5:
        pick(["반도체와반도체장비", "자동차", "조선", "기계", "전자장비와기기"],
             "원/달러 %+.1f%%(원화 약세) → 수출 대형주 수혜" % krw, hits)
    elif krw is not None and krw <= -0.5:
        pick(["화장품", "백화점과일반상점", "호텔,레스토랑,레저", "항공사", "인터넷과카탈로그소매"],
             "원/달러 %+.1f%%(원화 강세) → 내수·소비 수혜" % krw, hits)
    wti = g("CL=F")
    if wti is not None and wti >= 1.5:
        pick(["석유와가스", "화학", "에너지장비및서비스"], "WTI %+.1f%% → 정유·에너지 마진 개선" % wti, hits)
    if phase in (1, 4):
        pick(["식품", "음료", "무선통신서비스", "전기유틸리티", "가스유틸리티", "제약", "담배"],
             "국면 %d(방어) → 저변동 방어 업종" % phase, hits, 2)
    elif phase in (2, 3):
        pick(["반도체와반도체장비", "전기장비", "소프트웨어", "디스플레이패널", "전자장비와기기"],
             "국면 %d(회복·바닥) → 주도 성장 업종" % phase, hits, 2)
    seen, out = set(), []
    for h in hits:
        if h["name"] in seen:
            continue
        seen.add(h["name"])
        out.append(h)
    return out[:3]


# ------------------------------------------------------------------ 사후 채점(T+1·T+5·T+20)
def horizon_returns(pairs_desc, base_date, base_price, bench_desc=None, horizons=HORIZONS):
    """기준일 종가 → T+n 종가 수익률. 미도래 지평은 pending으로 남긴다.
    pairs_desc: [(YYYY-MM-DD, 종가)] 최신순, bench_desc: 지수 동일형식."""
    out = {}
    if not pairs_desc or not base_date or not base_price:
        return {h: {"pending": True, "left": h, "reason": "시세 없음"} for h in horizons}
    idx = None
    for i, (d, _) in enumerate(pairs_desc):
        if d == base_date:
            idx = i
            break
    if idx is None:
        # 기준일 봉이 없으면 기준일 다음 거래일 봉을 기준 위치로 본다
        for i, (d, _) in enumerate(pairs_desc):
            if d < base_date:
                idx = i
                break
    if idx is None:
        return {h: {"pending": True, "left": h, "reason": "기준일 봉 없음"} for h in horizons}

    def bench_at(day):
        if not bench_desc:
            return None
        for d, px in bench_desc:
            if d == day:
                return px
        return None

    b_base = bench_at(base_date)
    for h in horizons:
        j = idx - h
        if j < 0:
            out[h] = {"pending": True, "left": h - idx, "reason": "대기"}
            continue
        day, px = pairs_desc[j]
        if not px:
            out[h] = {"pending": True, "left": 0, "reason": "종가 없음"}
            continue
        ret = (px / base_price - 1.0) * 100.0
        row = {"pending": False, "date": day, "price": px, "ret": round(ret, 2)}
        b = bench_at(day)
        if b_base and b:
            row["bench"] = round((b / b_base - 1.0) * 100.0, 2)
            row["excess"] = round(ret - row["bench"], 2)
        out[h] = row
    return out


def horizon_stats(rows, h):
    """rows: [{horizons:{1:{...},5:{...},20:{...}}}] → 지평별 적중률·평균·초과수익."""
    rets, exc = [], []
    n = 0
    for r in rows:
        cell = ((r.get("horizons") or {}).get(str(h)) or (r.get("horizons") or {}).get(h) or {})
        if cell.get("pending") or cell.get("ret") is None:
            continue
        n += 1
        rets.append(cell["ret"])
        if cell.get("excess") is not None:
            exc.append(cell["excess"])
    return {
        "n": n,
        "avg": round(_mean(rets), 2) if rets else None,
        "win": round(sum(1 for x in rets if x > 0) / len(rets) * 100, 1) if rets else None,
        "avg_excess": round(_mean(exc), 2) if exc else None,
        "excess_win": round(sum(1 for x in exc if x > 0) / len(exc) * 100, 1) if exc else None,
    }


def score_band_stats(rows, band_fn):
    """점수 구간별 사후 성적(자기 진화 성적표). band_fn(score) → 구간 라벨."""
    buckets = {}
    for r in rows:
        cell = (r.get("horizons") or {}).get("5") or {}
        if cell.get("pending") or cell.get("ret") is None:
            continue
        key = band_fn(r.get("score"))
        b = buckets.setdefault(key, [])
        b.append(cell["ret"])
    out = []
    for key in sorted(buckets.keys()):
        xs = buckets[key]
        out.append({"band": key, "n": len(xs),
                    "avg": round(_mean(xs), 2) if xs else None,
                    "win": round(sum(1 for x in xs if x > 0) / len(xs) * 100, 1) if xs else None})
    return out


# ------------------------------------------------------------------ KRX 호가·1R 포지션 사이징
def krx_tick_size(price):
    """KRX 유가증권·코스닥 공통 호가단위(2023년 개편 기준)."""
    if not price or price <= 0:
        return 1
    p = float(price)
    if p < 2000:
        return 1
    if p < 5000:
        return 5
    if p < 20000:
        return 10
    if p < 50000:
        return 50
    if p < 200000:
        return 100
    if p < 500000:
        return 500
    return 1000


def round_krx_tick(price):
    """가격을 가장 가까운 KRX 호가단위로 반올림한다."""
    if not price or price <= 0:
        return None
    t = krx_tick_size(price)
    return int(round(price / t) * t)


def position_plan(price, stop=None, target=None, budget=10000000, risk_pct=1.0):
    """claude-trading-skills Position Sizing + KRX 호가단위 기준 1R 매수 계획.

    · 1회 허용 손실(1R) = 총 투자금 × risk_pct(%)
    · 주당 리스크 = 진입가 - 손절가 (손절가 미지정 시 -5% 기본값)
    · 추천 수량 = min(floor(1R / 주당 리스크), floor(총 투자금 / 진입가))
    """
    if not price or price <= 0:
        return None
    entry = round_krx_tick(price)
    if not entry:
        return None
    stop_mode = "R-179 지지선"
    if not stop or stop >= entry or stop <= 0:
        stop = round_krx_tick(entry * 0.95)
        stop_mode = "기본 -5%"
    else:
        stop = round_krx_tick(stop)
        if stop >= entry:
            stop = max(1, entry - krx_tick_size(entry))
    target_mode = "전고점(60일)"
    if not target or target <= entry:
        target = round_krx_tick(entry * 1.15)
        target_mode = "기본 +15%"
    else:
        target = round_krx_tick(target)

    risk_per_share = entry - stop
    if risk_per_share <= 0:
        return None
    max_loss = budget * (risk_pct / 100.0)
    raw_qty = int(max_loss // risk_per_share)
    cap_qty = int(budget // entry)
    qty = max(0, min(raw_qty, cap_qty))
    amount = qty * entry
    actual_loss = qty * risk_per_share
    rr = (target - entry) / float(risk_per_share) if target > entry else None
    return {
        "entry": entry,
        "stop": stop,
        "stop_mode": stop_mode,
        "target": target,
        "target_mode": target_mode,
        "tick": krx_tick_size(entry),
        "budget": int(budget),
        "risk_pct": float(risk_pct),
        "max_loss": int(round(max_loss)),
        "risk_per_share": int(risk_per_share),
        "stop_pct": round((stop / float(entry) - 1.0) * 100.0, 2),
        "target_pct": round((target / float(entry) - 1.0) * 100.0, 2),
        "qty": qty,
        "split1": (qty + 1) // 2 if qty > 1 else qty,
        "split2": qty - ((qty + 1) // 2) if qty > 1 else 0,
        "amount": int(amount),
        "actual_loss": int(actual_loss),
        "rr": round(min(rr, 9.99), 2) if rr is not None else None,
    }


# ------------------------------------------------------------------ VCP 변동성 수축 · 돌파 (claude-trading-skills + day-trader-skill)
def vcp_breakout_signal(bars, price=None):
    """변동성 수축 패턴(VCP) 및 20일 고점 돌파 직전/진행 신호.

    기준(60봉 일봉 한도, 당일 부분 거래량 왜곡 방지를 위해 직전 봉 기준 수축 판정):
      1) 추세 배경: 종가 > MA60 및 MA20 > MA60(또는 MA20 우상향)
      2) 변동성 수축(Tightness): 최근 10봉 평균 일중 변동폭 ÷ 직전 20봉 평균 변동폭 < 0.85
      3) 횡보 타이트함: 직전 5봉 고저 폭 ≤ 8%
      4) 저항 근접·돌파: 20일 고점 대비 -5% ~ +4% 구간
      5) 거래량 건조/돌파: 조정 중 거래량 감소(≤0.85배) 또는 20일 고점 돌파 + 거래량 ≥1.3배
    """
    out = {"ok": False, "score": 0, "stage": "데이터 부족", "badge": "–",
           "tightness": None, "range5_pct": None, "near_high20": None,
           "high20": None, "line": "일봉 데이터가 부족합니다.", "checks": []}
    desc = series_of(bars)
    if len(desc) < 32:
        return out
    px = price or desc[0]
    ma20, ma60 = ma(desc, 20), ma(desc, 60)
    s20 = ma_slope(desc, 20)
    vols = vols_of(bars)

    def rng_pct(b):
        c = b.get("c")
        h = b.get("h")
        l = b.get("l")
        if not c or h is None or l is None or h < l:
            return None
        return (h - l) / float(c) * 100.0

    r_recent = _mean([rng_pct(b) for b in bars[1:11]])
    r_prior = _mean([rng_pct(b) for b in bars[11:31]])
    tightness = (r_recent / r_prior) if (r_recent is not None and r_prior and r_prior > 0) else None

    hi5 = max([b.get("h") or b.get("c") for b in bars[1:6]])
    lo5 = min([b.get("l") or b.get("c") for b in bars[1:6]])
    range5_pct = ((hi5 - lo5) / float(lo5) * 100.0) if (hi5 and lo5 and lo5 > 0) else None

    high20 = max(desc[1:21])
    near_high20 = ((px / float(high20) - 1.0) * 100.0) if high20 else None

    v5, v20 = _mean(vols[1:6]), _mean(vols[1:21])
    v_dry = (v5 / v20) if (v5 is not None and v20 and v20 > 0) else None
    v_today_ratio = (vols[0] / v20) if (vols and v20 and v20 > 0) else None
    breakout_now = bool(near_high20 is not None and 0.0 <= near_high20 <= 6.0 and
                        ((v_today_ratio is not None and v_today_ratio >= 1.2) or
                         (len(desc) > 1 and px > high20)))

    checks = []

    def add(k, ok, v=""):
        checks.append({"k": k, "ok": bool(ok), "v": v})

    # 1) 중기 상승 추세 (25점)
    up_trend = bool((ma60 and px > ma60) and ((ma20 and ma20 >= ma60) or (s20 is not None and s20 > 0)))
    sc = 25 if up_trend else (10 if (ma20 and px > ma20) else 0)
    add("상승 추세(MA60 위)", up_trend, ("%+.1f%%" % ((px / ma60 - 1) * 100)) if ma60 else "확인 불가")

    # 2) 변동성 수축 (25점)
    sc_t = 0
    if tightness is not None:
        if tightness <= 0.72:
            sc_t = 25
        elif tightness <= 0.85:
            sc_t = 18
        elif tightness <= 0.98:
            sc_t = 8
    sc += sc_t
    add("변동성 수축(10일/20일)", tightness is not None and tightness <= 0.85,
        ("%.2f배" % tightness) if tightness is not None else "확인 불가")

    # 3) 단기 횡보 밀집 (15점)
    sc_r = 0
    if range5_pct is not None:
        if range5_pct <= 5.5:
            sc_r = 15
        elif range5_pct <= 8.5:
            sc_r = 10
        elif range5_pct <= 11.5:
            sc_r = 4
    sc += sc_r
    add("5봉 변동폭 밀집(≤8.5%)", range5_pct is not None and range5_pct <= 8.5,
        ("%.1f%%" % range5_pct) if range5_pct is not None else "확인 불가")

    # 4) 20일 고점 근접·돌파 (20점)
    sc_h = 0
    if near_high20 is not None:
        if -4.0 <= near_high20 <= 4.0:
            sc_h = 20
        elif -8.0 <= near_high20 < -4.0:
            sc_h = 10
    sc += sc_h
    add("20일 고점 근접·돌파(-4~+4%)", near_high20 is not None and -4.0 <= near_high20 <= 4.0,
        ("%+.1f%%" % near_high20) if near_high20 is not None else "확인 불가")

    # 5) 거래량 건조 또는 돌파 동반 (15점)
    sc_v = 0
    if breakout_now and v_today_ratio is not None and v_today_ratio >= 1.2:
        sc_v = 15
    elif v_dry is not None and v_dry <= 0.80:
        sc_v = 15
    elif v_dry is not None and v_dry <= 0.95:
        sc_v = 8
    sc += sc_v
    add("거래량 건조(≤0.85배) 또는 돌파", bool(sc_v >= 15 or (v_dry is not None and v_dry <= 0.85)),
        ("5일/20일 %.2f배" % v_dry) if v_dry is not None else "확인 불가")

    sc = int(_clamp(round(sc), 0, 100))
    if sc >= 70 and breakout_now:
        stage, badge = "돌파 진행", "돌파"
    elif sc >= 70:
        stage, badge = "VCP 돌파 직전", "VCP 임박"
    elif sc >= 55:
        stage, badge = "변동성 수축", "수축"
    else:
        stage, badge = "관찰", "–"

    bits = []
    if tightness is not None:
        bits.append("수축 %.2f배" % tightness)
    if range5_pct is not None:
        bits.append("5일폭 %.1f%%" % range5_pct)
    if near_high20 is not None:
        bits.append("20일고점 %+.1f%%" % near_high20)
    out.update({
        "ok": True, "score": sc, "stage": stage, "badge": badge,
        "tightness": _r(tightness, 2), "range5_pct": _r(range5_pct, 1),
        "near_high20": _r(near_high20, 1), "high20": int(round(high20)) if high20 else None,
        "vol_dry": _r(v_dry, 2), "breakout_now": breakout_now,
        "line": " · ".join(bits), "checks": checks,
    })
    return out


# ------------------------------------------------------------------ 시장 폭 심화 · 분배일 · FTD (claude-trading-skills)
def _index_dist_ftd(series, label, market_open=False):
    """지수 일봉 시계열(최신순 [{d, c, v}])에서 분배일(25일)과 FTD(바닥 확인)를 계산."""
    out = {"label": label, "ok": False, "dist_days": None, "dist_status": "확인 불가",
           "dist_dates": [], "ftd_status": "확인 불가", "ftd_date": None, "ftd_ret": None,
           "bars": len(series or [])}
    if not series or len(series) < 26:
        return out
    rows = list(series)
    # 장중 거래량 미완성 봉(직전 봉 거래량의 65% 미만) 제외해 허위 판정 방지
    if market_open and len(rows) >= 2:
        v0, v1 = rows[0].get("v"), rows[1].get("v")
        if v0 is not None and v1 and v0 < v1 * 0.65:
            rows = rows[1:]
    if len(rows) < 26:
        return out

    has_vol = all(rows[i].get("v") is not None and rows[i].get("v") > 0 for i in range(26))
    if has_vol:
        dist_dates = []
        for i in range(25):
            c0, c1 = rows[i].get("c"), rows[i + 1].get("c")
            v0, v1 = rows[i].get("v"), rows[i + 1].get("v")
            if not (c0 and c1 and v0 and v1):
                continue
            ret = (c0 / float(c1) - 1.0) * 100.0
            if ret <= -0.2 and v0 > v1:
                dist_dates.append({"d": rows[i].get("d"), "ret": round(ret, 2)})
        dc = len(dist_dates)
        if dc >= 5:
            dstat = "천장 경보 (비중 축소)"
        elif dc >= 3:
            dstat = "주의 (분배 누적)"
        else:
            dstat = "정상"
        out["dist_days"] = dc
        out["dist_status"] = dstat
        out["dist_dates"] = dist_dates[:6]
    else:
        out["dist_status"] = "지수 거래량 미수집"

    # FTD: 최근 20거래일 저점(Day 1) 이후 4~15거래일째에 +1.5%↑ + 거래량 증가
    win = rows[:22]
    low_idx = min(range(len(win)), key=lambda i: win[i].get("c") or 1e18)
    ftd_hit = None
    if has_vol and low_idx >= 3:
        for i in range(low_idx - 3, -1, -1):
            if i + 1 >= len(rows):
                continue
            day_num = low_idx - i + 1
            if day_num < 4 or day_num > 15:
                continue
            c0, c1 = rows[i].get("c"), rows[i + 1].get("c")
            v0, v1 = rows[i].get("v"), rows[i + 1].get("v")
            if c0 and c1 and v0 and v1:
                r = (c0 / float(c1) - 1.0) * 100.0
                if r >= 1.5 and v0 > v1:
                    ftd_hit = {"d": rows[i].get("d"), "ret": round(r, 2), "day": day_num}
                    break
    if ftd_hit:
        out["ftd_status"] = "FTD 확인 (D+%d, %+.2f%%)" % (ftd_hit["day"], ftd_hit["ret"])
        out["ftd_date"] = ftd_hit["d"]
        out["ftd_ret"] = ftd_hit["ret"]
    elif not has_vol:
        out["ftd_status"] = "거래량 미수집"
    elif 1 <= low_idx <= 3:
        out["ftd_status"] = "반등 시도 중 (저점 후 %d일)" % low_idx
    elif low_idx == 0:
        out["ftd_status"] = "신저점 탐색 구간"
    else:
        out["ftd_status"] = "추세 진행 · 미발생"
    out["ok"] = True
    return out


def breadth_signals(stock_bars_list, idx_series, industries=None, market_open=False):
    """유니버스 내부 시장 폭(MA20·MA60 상회 비율, 20일 신고/신저) + 코스피·코스닥 분배일·FTD."""
    n_ma20 = n_ma60 = n_hi20 = n_lo20 = 0
    tot20 = tot60 = tot_hl = 0
    for bars in stock_bars_list or []:
        desc = series_of(bars)
        if not desc:
            continue
        px = desc[0]
        if len(desc) >= 20:
            tot20 += 1
            m20 = ma(desc, 20)
            if m20 and px > m20:
                n_ma20 += 1
            tot_hl += 1
            hi20 = max(desc[:20])
            lo20 = min(desc[:20])
            if hi20 and px >= hi20 * 0.98:
                n_hi20 += 1
            if lo20 and px <= lo20 * 1.02:
                n_lo20 += 1
        if len(desc) >= 60:
            tot60 += 1
            m60 = ma(desc, 60)
            if m60 and px > m60:
                n_ma60 += 1

    ma20_pct = round(n_ma20 / float(tot20) * 100.0, 1) if tot20 else None
    ma60_pct = round(n_ma60 / float(tot60) * 100.0, 1) if tot60 else None
    hi20_pct = round(n_hi20 / float(tot_hl) * 100.0, 1) if tot_hl else None
    lo20_pct = round(n_lo20 / float(tot_hl) * 100.0, 1) if tot_hl else None

    if ma20_pct is None:
        health = "확인 불가"
    elif ma20_pct >= 65:
        health = "강세 확산 (과열 주의)"
    elif ma20_pct >= 45:
        health = "건전한 상승"
    elif ma20_pct >= 25:
        health = "약세 · 선별장"
    else:
        health = "극약세 · 과매도 경계"

    kospi_df = _index_dist_ftd((idx_series or {}).get("KOSPI"), "코스피", market_open=market_open)
    kosdaq_df = _index_dist_ftd((idx_series or {}).get("KOSDAQ"), "코스닥", market_open=market_open)

    return {
        "sample": tot20,
        "sample60": tot60,
        "ma20_above_pct": ma20_pct,
        "ma60_above_pct": ma60_pct,
        "near_high20_pct": hi20_pct,
        "near_low20_pct": lo20_pct,
        "health": health,
        "kospi": kospi_df,
        "kosdaq": kosdaq_df,
        "basis": ("claude-trading-skills(시장 폭·FTD·분배일) 기준을 KRX 유니버스(%d종목 60일 봉)와 "
                  "코스피·코스닥 25일 거래량 시계열에 적용했습니다." % tot20),
    }
