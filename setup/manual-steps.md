# 마지막 2단계 (사람이 직접 해야 하는 설정)

Pickle의 GitHub 연결에는 `workflows` · `pages` 권한이 없어 아래 두 가지만 저장소 소유자가 직접 설정해야 합니다. (사이트 파일과 데이터는 이미 이 저장소에 푸시되어 있습니다.)

## 1) GitHub Pages 켜기 — 사이트가 열리게

1. https://github.com/Bae-Chris/sangseung-dashboard/settings/pages 접속
2. **Build and deployment → Source** 를 `Deploy from a branch` 로 선택
3. **Branch** 를 `main`, 폴더를 `/(root)` 로 선택 → **Save**
4. 1~2분 뒤 https://bae-chris.github.io/sangseung-dashboard/ 접속

## 2) 자동 갱신 워크플로우 추가 — 데이터가 저절로 새로워지게

1. 붙여넣을 원문 열기: https://github.com/Bae-Chris/sangseung-dashboard/blob/main/setup/update-data.yml.txt → 오른쪽 위 **Raw** → 전체 복사
2. https://github.com/Bae-Chris/sangseung-dashboard/new/main/.github/workflows 접속
3. 파일 이름을 `update-data.yml` 로 입력 (경로가 `.github/workflows/update-data.yml` 이 됩니다)
4. 복사한 내용을 붙여넣고 **Commit changes**
5. https://github.com/Bae-Chris/sangseung-dashboard/actions 에서 워크플로우를 한 번 **Run workflow** 로 실행 (평일 08:30·08:50 / 09:00~15:30 30분 / 16:00·18:00 KST 자동 실행)

워크플로우가 한 번이라도 성공하면 `data/` 가 자동으로 갱신됩니다. 워크플로우를 넣지 않아도 사이트는 지금 데이터로 정상 동작합니다(수동 갱신만 안 됨).
