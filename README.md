# 집컷 (ZipCut) · 관악 TOP 3

관악구 매물 브리핑 웹앱 — 단일 파일(`index.html`) 정적 페이지.

- 라이브: https://rugido88-ux.github.io/zipcut/
- 구조: HTML/CSS/JS 한 파일, 외부 의존성 없음. GitHub Pages(`main` / 루트)로 배포.

## 빌드 (index.html은 산출물입니다)

`index.html`과 `assets/core.min.js`는 **빌드 산출물**입니다 — 주석이 모두 제거되고 CSS·JS가
압축·난독화된 배포본이라 직접 고쳐도 다음 빌드에서 덮어써집니다. 편집은 빌드 소스
(`zipcut-src/index.html`, `zipcut-src/assets/core.min.js`)에서 하고 빌드 스크립트로 다시 만듭니다.

```bash
node zipcut-src/build.mjs          # zipcut-src/ → 이 폴더(index.html · assets/core.min.js)
node zipcut-src/build.mjs --no-obfuscate   # 압축만 (디버깅용 비교)
```

- 전역 함수명(`onclick`이 부르는 이름)·DOM id·속성명은 난독화에서 제외됩니다.
- `LISTINGS_DATA_V`(캐시 버스팅)는 `data/listings.json`의 `generated_at`에서 자동으로 채워집니다.
- 배포본에는 `<meta name="zipcut-build">`가 붙어 어느 빌드인지 확인할 수 있습니다.

## 실거래 시세 대비 배지

`scripts/fetch_gwanak.py`가 같은 워크플로우(`sync-public-data.yml`)에서 국토교통부 전월세 실거래를
추가로 읽어(관악·동작·마포·영등포 × 최근 6개월 × 연립다세대) 매물별로 "동네 실거래 대비 -2,100만" 배지를 판정합니다.

| 파일 | 역할 |
| --- | --- |
| `data/market-benchmarks.json` | 앱이 `fetch`하는 판정 결과. `python3 scripts/export_benchmarks.py`로 아래 사본에서 떼어 냅니다. |
| `data/gwanak-sample.json`의 `market_benchmarks` | 워크플로우가 매일 커밋하는 원본 판정(같은 실행에서 생성). |
| `data/listings.js`의 `window.ZC_MARKET_BENCH_EMBED` | 피클 미니앱·오프라인 폴백용 스냅샷(`export_listings.py`가 함께 씀). |

판정 규칙 — 하나라도 어긋나면 배지를 붙이지 않습니다.

- 같은 법정동 · 같은 건물유형 · 같은 연식대(2018~ / 2013~2017 / ~2012) · **순수 전세**(반전세·해제 계약·반지하 제외)
- 전용면적이 가까운 실거래부터(±7% → 모자라면 ±12%·±15%), 표본 4건 이상 · 서로 다른 건물 2동 이상
- 중앙값 대비 **1,500만 원 이상 그리고 7% 이상** 저렴할 때만 배지
- 25% 넘게 싸면 배지 대신 `suspects`(확인 필요 — 시트 보증금/월세 입력 오류가 대부분)로 남김

오피스텔·아파트 전월세 API는 현재 인증키로 활용신청이 안 돼 있어(`403 SERVICE_KEY_IS_NOT_REGISTERED_ERROR`)
연립다세대만 판정됩니다. data.go.kr에서 두 API를 신청하면 다음 실행부터 자동으로 함께 읽습니다.

## 매물 데이터

앱은 구글 시트를 직접 읽지 않습니다. 시트 → 정적 JSON → 앱 순서로만 흐릅니다.

| 파일 | 역할 |
| --- | --- |
| `scripts/export_listings.py` | 시트 `1YZIcn…XyjRM` `'시트1'`을 읽어 아래 두 파일을 다시 씁니다. |
| `data/listings.json` | 앱이 `fetch`하는 데이터. `agent_phone` 등 연락처·내부 컬럼은 **허용 목록(SAFE_COLUMNS) 밖이라 포함되지 않습니다**. |
| `data/listings.js` | 같은 내용의 `window.ZC_LISTINGS_BOOT` 스냅샷. 네트워크가 막힌 피클 미니앱·오프라인 폴백용. |
| `data/gwanak-sample.json` | 관악구 공공 실거래 스냅샷(`.github/workflows/sync-public-data.yml`이 갱신). |

시트를 고친 뒤:

```bash
python3 scripts/export_listings.py      # gog(Google 연결 계정)로 읽고, 막히면 공개 gviz로 폴백
git add data/listings.json data/listings.js index.html
git commit -m "chore(data): 집컷 매물 JSON 동기화"
git push
```

스크립트가 `index.html`(과 있으면 편집용 원본)의 `LISTINGS_DATA_V`(캐시 버스팅 값)도 같이 갱신합니다.
페이지를 고쳤다면 `node zipcut-src/build.mjs`로 다시 빌드한 뒤 `index.html`·`assets/core.min.js`를 함께 커밋하세요.
새 컬럼을 앱까지 보내려면 `scripts/export_listings.py`의 `SAFE_COLUMNS`에 이름을 추가하세요 —
허용 목록에 없는 컬럼은 조용히 빠지고 경고만 남습니다.

## 미니앱

피클 미니앱 `aed8ecfc-1b27-46db-9530-c41a522f1efc`는 이 폴더의 `index.html`(빌드 산출물)을 그대로 올린 것입니다.
페이지를 빌드한 뒤 `mini-app update`로 같은 파일을 배포하면 됩니다.
