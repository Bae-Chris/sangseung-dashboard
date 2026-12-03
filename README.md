# 상승 데쉬보드 (Sangseung Dashboard)

한국 증시의 **사전적 투자 신호**를 한 화면에서 보는 정적 웹 대시보드입니다.
PC·모바일 브라우저에서 바로 열 수 있고, 데이터는 GitHub Actions가 주기적으로 갱신합니다.

- 웹: https://bae-chris.github.io/sangseung-dashboard/
- 수집 원천: 네이버 금융 공개 시세·수급·업종·리서치 API, Yahoo Finance(글로벌 선행 지표, 실패 시 네이버 지수/환율로 대체)
- 표시 데이터: 코스피·코스닥 지수, 투자자별 수급, 글로벌 선행 12지표, 매수추천(알파 스코어), 수급 선행, 증권사 리포트 목표가, 업종 순환매, 선행 온도

## 구조

```
index.html                 화면 (정적 HTML/CSS/JS 한 파일)
scripts/build_data.py      네이버·Yahoo 수집 + 5축 사전적 스코어링 + JSON 생성
data/live.json             전체 스냅샷 (지수·수급·글로벌·추천·수급선행·리포트·업종·선행온도)
data/universe.json         검색용 경량 종목 인덱스 (코스피·코스닥 시총 상위 + 추천/수급/리포트 종목)
data/stocks/{code}.json    종목 상세 (60일 차트·5축 분해·밸류·수급·이동평균·리포트·공시)
data/manifest.json         빌드 메타 (생성 시각, 상세 JSON 보유 종목 코드)
.github/workflows/update-data.yml  자동 갱신 워크플로우
```

## 동작 방식

1. `build_data.py`가 네이버 금융 모바일 JSON API로 시세·수급·업종·리서치를, Yahoo Finance로 글로벌 선행 지표를 수집합니다.
   Yahoo가 응답하지 않으면 네이버 해외지수/환율 경로로 자동 대체합니다.
2. 수집 결과에 원본 앱과 동일한 5축 가중(수급 25 · 리포트 20 · 기술적 25 · 업종 15 · 밸류 15) 사전적 스코어링을 적용합니다.
3. `data/` 아래 JSON을 다시 쓰고, 변경이 있으면 워크플로우가 커밋·푸시합니다. GitHub Pages가 그대로 서빙합니다.
4. 브라우저는 `data/live.json`을 읽어 렌더링하고, 종목 카드를 누르면 `data/stocks/{code}.json`을 읽어 상세 시트를 엽니다.
   사전 생성 대상이 아닌 종목은 시세 요약과 함께 네이버 증권 링크로 연결됩니다.

## 갱신 주기 (KST, 평일)

| 시각 | 내용 |
| --- | --- |
| 08:30, 08:50 | 장 시작 전 프리뷰 |
| 09:00 ~ 15:30 | 30분 간격 (정규장) |
| 16:00, 18:00 | 장 마감 후 정리 |

GitHub Actions의 cron은 지연될 수 있습니다. 수동 갱신은 저장소 **Actions → 데이터 자동 갱신 → Run workflow**에서 실행합니다.

## 로컬 실행

```bash
pip install requests
python3 scripts/build_data.py     # data/ 아래 JSON 생성 (약 10초)
python3 -m http.server 8000       # 저장소 루트에서 실행 후 http://localhost:8000/
```

## 저장소 설정(최초 1회)

GitHub Pages 활성화와 자동 갱신 워크플로우 추가는 저장소 소유자가 직접 해야 합니다: [`setup/manual-steps.md`](setup/manual-steps.md)

## 참고

- 공개 시장 데이터만 사용합니다. 개인정보·계좌·비공개 키는 포함하지 않습니다.
- 모든 수치는 참고용 정량 신호이며 매수 권유가 아닙니다. 투자 판단과 책임은 이용자에게 있습니다.

## 개발용 검증 (선택)

```bash
pip install dukpy            # ES5 엔진 (선택 사항)
python3 scripts/test_render.py   # data/*.json 으로 6개 탭·상세 시트 렌더러를 오프라인 검증
```
