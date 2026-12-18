# 오늘의 교보문고 베스트셀러 자동 업데이트

GitHub Actions가 매일 오전 9시 10분(KST)에 교보문고 베스트셀러 8개 분야(각 30권)를 수집해 `index.html`을 자동으로 다시 빌드하고 GitHub Pages로 배포합니다.

## 구성 파일
- `update_bestseller.py`: Playwright로 교보문고 주간·월간·연간 베스트셀러를 수집하고 `index.html`을 생성하는 스크립트
- `template.html`: 디자인·검색·필터·찜하기 기능이 담긴 HTML 템플릿
- `.github/workflows/update.yml`: 매일 자동 실행 및 커밋/푸시 워크플로우
- `requirements.txt`: 필요한 파이썬 패키지 (`playwright`, `requests`)

## 사용 방법 (3단계)
1. GitHub에 새 저장소(Repository)를 만들고 이 폴더의 파일들을 모두 올립니다.
2. 저장소 **Settings → Pages**에서 Source를 `Deploy from a branch` (`main` 브랜치 / `/(root)`)로 켭니다.
3. **Actions** 탭에서 `Update Kyobobook Bestseller` 워크플로우를 한 번 수동 실행(`Run workflow`)하면 즉시 `index.html`이 생성되어 배포됩니다.

## (선택) AI 줄거리·한줄평 자동 작성 켜기
- 저장소 **Settings → Secrets and variables → Actions**에 `ANTHROPIC_API_KEY`를 추가하면, 새 책이 순위에 진입할 때마다 Claude Haiku가 첫 줄 훅·소개·한줄평을 자동으로 작성해 `cache.json`에 저장합니다.
- 키를 넣지 않아도 교보문고 기본 소개글로 정상 동작합니다.
