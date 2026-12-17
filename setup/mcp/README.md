# 증권사 공식 MCP 연동 가이드 (상승 데쉬보드 브리지)

`상승 데쉬보드`는 GitHub Pages 정적 웹이므로 계좌 키·실주문 기능을 브라우저에 넣지 않습니다.
대신 로컬 AI 에이전트(Antigravity · Claude · Codex)에 아래 **1순위 증권사 MCP**를 연결한 뒤, 대시보드의 **「AI 주문검토 복사 (MCP Dry-Run)」** 버튼으로 후보 종목과 1R 매수 계획을 넘겨 검증할 수 있습니다.

## 1. 지원 MCP 목록

| 브로커 | 공식 저장소 | 주요 용도 | 안전 기본값 |
|---|---|---|---|
| 키움증권 | `github.com/Kiwoom-Securities/Kiwoom-REST-API` | 영웅문 조건검색식·시세·차트·모의주문 | `KIWOOM_ENV=mock`, `KIWOOM_ALLOW_ORDER=false` |
| 한국투자증권 | `github.com/koreainvestment/open-trading-api` | 국내·해외 시세·수급·잔고·모의주문 | `KIS_ENV=vps` (모의투자) |
| Alpaca (미국장) | `github.com/alpacahq/alpaca-mcp-server` | 미국 병행 종목 페이퍼 트레이딩 | `ALPACA_PAPER_TRADE=true` |

## 2. 설정 방법

1. 사용하시는 증권사 Open API 포털에서 **모의투자용 App Key / Secret Key**를 먼저 발급받습니다.
2. 이 폴더의 [`claude_desktop_config.example.json`](claude_desktop_config.example.json)을 참고해 사용 중인 MCP 설정 파일에 필요한 서버만 등록합니다. (실제 키는 절대 GitHub 저장소에 커밋하지 마세요.)
3. `상승 데쉬보드`에서 종목 상세 시트 → **「AI 주문검토 복사 (MCP Dry-Run)」** 또는 **업종·시장 탭 → 「오늘의 추천 MCP 모의검증 프롬프트 복사」**를 클릭한 뒤 AI 에이전트에 붙여넣어 실행합니다.

## 3. 안전 원칙 (`AI Proposes, Code Disposes`)

- 모든 프롬프트 기본값은 `"mode": "paper"`, `"confirm": false`입니다.
- 실주문 전에는 반드시 ① 모의투자 30일 이상 검증 ② 1R 손절·포지션 상한 확인 ③ 사람(배대표님)의 최종 승인을 거칩니다.
