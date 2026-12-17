---
name: kr-market-breadth-ftd
description: "상승 데쉬보드(sangseung-dashboard)의 시장 폭(MA20·MA60 상회 비율), FTD(Follow-Through Day) 바닥 확인, 분배일(Distribution Day) 천장 경보를 해석하고 매크로 4국면과 결합해 비중을 결정할 때 사용."
---

# KR Market Breadth, FTD & Distribution Day Skill

`tradermonty/claude-trading-skills`의 시장 폭·바닥(FTD)·천장(분배일) 원리를 한국 증시(코스피·코스닥)와 `상승 데쉬보드` 정적 데이터(`data/live.json` → `hermes.breadth_ftd`)에 맞춰 적용하는 스킬입니다.

## 핵심 지표 해석 기준

1. **유니버스 내부 시장 폭 (`ma20_above_pct`, `ma60_above_pct`)**
   - `65% 이상`: 강세 확산(단기 추격 자제, 눌림 대기)
   - `45% ~ 64%`: 건전한 상승장(주도주 눌림목·VCP 돌파 공략)
   - `25% ~ 44%`: 약세·선별장(수급 동반 상위 종목만 소량 접근)
   - `25% 미만`: 극약세·과매도 경계(현금 비중 확대, FTD 확인 대기)

2. **분배일 천장 경보 (`dist_days`, 최근 25거래일)**
   - 정의: 지수가 전일 대비 `-0.2% 이하` 하락하면서 거래량이 전일보다 증가한 날
   - `0 ~ 2일`: 정상
   - `3 ~ 4일`: 주의 (기관·외국인 차익실현 누적)
   - `5일 이상`: **천장 경보** (신규 매수 중단 및 비중 축소 권고)

3. **FTD 바닥 반등 확인 (`ftd_status`)**
   - 정의: 최근 20거래일 저점(Day 1) 형성 후 `4~15거래일`째에 지수가 `+1.5% 이상` 상승하며 전일 대비 거래량이 증가한 날
   - `FTD 확인`이 뜨기 전의 반등은 데드캣 바운스 가능성이 있으므로 1차 정찰병 수준으로만 대응합니다.

## 데이터 확인 위치
- 대시보드 UI: **시장국면 탭** 및 **업종·시장 탭** → `시장 폭 · 바닥(FTD) · 천장(분배일)` 카드
- JSON 경로: `data/live.json` 내 `hermes.breadth_ftd` (`scripts/hermes.py`의 `breadth_signals()`)
