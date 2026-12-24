# 집컷 (ZipCut) · 관악 TOP 3

관악구 매물 브리핑 웹앱 — 단일 파일(`index.html`) 정적 페이지.

- 라이브: https://zipcut.kr/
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
| `scripts/export_listings.py` | 시트 `1YZIcn…XyjRM` `'시트1'`을 읽어 아래 파일들을 다시 씁니다. |
| `scripts/sheet_adapters.py` | **시트 읽기 어댑터 경계**(플랫폼 의존 코드는 여기만): 피클 `gog` · 맥북 `google` Sheets API · 수동 `csv` · 비상용 `gviz`. |
| `data/listings.json` | 앱이 `fetch`하는 데이터. `agent_phone` 등 연락처·내부 컬럼은 **허용 목록(SAFE_COLUMNS) 밖이라 포함되지 않습니다**. |
| `data/listings.js` | 같은 내용의 `window.ZC_LISTINGS_BOOT` 스냅샷. 네트워크가 막힌 피클 미니앱·오프라인 폴백용. |
| `data/listings/index.json` | (분리 구조) 목록 렌더링용 경량 인덱스 — 긴 설명(gongsi·parking) 제외, 구별 청크 파일 목록·요약 포함. |
| `data/regions/{lawd_cd}.json` | (분리 구조) 구별 상세 청크(전체 필드). 파일명은 `config/regions.json` 의 `lawd_cd`(관악 11620·동작 11590·마포 11440·영등포 11560·용산 11170 …), 미분류는 `_unclassified.json`. |
| `config/regions.json` | 지역·권역 단일 설정 사본. 편집 원본은 `zipcut-src/config/regions.json` 이고 빌드가 이 경로로 복사합니다. |
| `data/gwanak-sample.json` | 관악구 공공 실거래 스냅샷(`.github/workflows/sync-public-data.yml`이 갱신). |
| `data/notices.json` | 청년·공공·국민임대 공고 피드(`schema: zipcut.notices.v1`) — 민간 매물(`listings`)과 완전히 분리된 별도 스키마. 아래 「청년·공공임대 공고 피드」 참고. |

### 청년·공공임대 공고 피드 (`data/notices.json`)

민간 전월세 매물(`listings`)과 섞지 않는 별도 JSON 피드입니다. 앱(`zipcut-src/src/js/ui/15-notices.js`)은 `집 찾기` 탭의 `청년·공공임대 공고` 화면에서만 이 파일을 읽습니다(권역 `lawd_cd`·유형 `category` 필터, 접수 기간으로 상태를 화면에서 다시 계산).

- 필드: `id` · `title` · `category`(`청년안심주택` | `공공지원민간임대` | `국민·행복임대` | `무순위·청약`) · `gu` · `lawd_cd`(regions.json 의 구 코드와 연결, 모르면 빈 문자열) · `deposit_text` · `rent_text` · `target_summary` · `apply_start` · `apply_end`(ISO 8601, KST) · `status`(`open` | `upcoming` | `closed`) · `url` · `source`
- 갱신: `scheduled-actions/🏠-공공지원-민간임대-공고-모니터링` 아침 점검이 `notes.md`에 실제로 확인한 공고만 구조화해 반영합니다(기록 없는 공고·추정 금액 금지).
- 빌드(`build.mjs`)는 이 파일을 건드리지 않습니다. `data/notices.json`만 따로 커밋하면 배포본에 바로 반영됩니다.

### 내보내기 옵션

```bash
python3 scripts/export_listings.py                        # 기본 --layout legacy (기존과 100% 같은 구조 — 정기 브리핑과 호환)
python3 scripts/export_listings.py --layout both          # legacy + 분리 구조(index.json·regions/*.json) 함께 생성
python3 scripts/export_listings.py --layout split         # 분리 구조 + listings.js(오프라인 폴백)만
python3 scripts/export_listings.py --dry-run --layout both   # 파일 안 쓰고 지역별 통계·중복 점검만
python3 scripts/export_listings.py --strict-dedup         # dedup_key 중복 의심이 있으면 실패(exit 1)
```

- 기본이 `legacy` 인 이유: 매일 도는 아침 브리핑이 `git add data/listings.json data/listings.js index.html` 로만 커밋하기 때문입니다. `both` 를 기본으로 바꾸려면 그 작업의 `git add` 에 `data/listings/index.json data/regions` 를 함께 넣으세요.
- 각 listing 에 표준 파생 필드 `gu`(구) · `dong`(법정동) · `source`(`sheet:시트1`) · `dedup_key`(`aid:<article_id>` 또는 `sig:<해시>`) · `region_chips`(권역 칩 키)가 추가됩니다. 기존 컬럼·순서·개수는 그대로라 현재 앱과 100% 호환됩니다.
- `--dry-run` 은 지역별 건수(활성·계약완료·비활성·동별)와 중복 의심(`dedup_key` 겹침)을 출력합니다.
- 프론트엔드 로더는 `data/listings/index.json`(schema `zipcut.listings.index.v1`) → 구별 청크 → 없으면 기존 `data/listings.json` → 오프라인 `data/listings.js` 순으로 읽습니다.

### 개인 맥북 이식

- 모든 경로는 이 스크립트 위치 기준 상대경로(또는 `ZIPCUT_REPO_DIR`·`ZIPCUT_SRC_DIR`·`ZIPCUT_REGIONS_CONFIG`·`ZIPCUT_QA_PATH`·`ZIPCUT_PRIVATE_PATTERNS_FILE`·`ZIPCUT_GOG_ACCOUNT` 환경변수)로 풀립니다. 피클 전용 절대경로는 없습니다.
- 개인정보 정제 패턴: 공개 저장소 소스에는 실제 개인정보 토큰(개인 거점·이름·연락처·핸들) 원문을 두지 않습니다. 그 패턴은 비공개 저장소 `zipcut-src/config/private_patterns.json` 에 있고, exporter 가 `ZIPCUT_PRIVATE_PATTERNS_FILE` → 형제 폴더 `../zipcut-src/config/private_patterns.json` 순으로 읽습니다. 패턴 파일이 없으면 경고를 남기고 일반 구조 패턴만 적용하며, `export_listings.py` 는 exit 1 로 중단합니다.
- `gog` 어댑터 계정은 소스에 하드코딩하지 않습니다 — `ZIPCUT_GOG_ACCOUNT` 또는 `--gog-account` 로 지정하며, 둘 다 비어 있으면 안내와 함께 실패합니다.
- 시트 읽기는 `--source auto|gog|google|csv|gviz`. 피클에서는 지금처럼 `gog`(연결 계정) → `gviz` 순으로 시도합니다. 맥북에서는
  1. `pip install google-auth google-api-python-client` 후 `GOOGLE_APPLICATION_CREDENTIALS` 를 서비스 계정 JSON 으로 지정하고 시트를 그 계정에 편집자로 공유 → `--source google`, 또는
  2. 시트를 CSV 로 내려받아 `--source csv --csv-path ~/Downloads/시트1.csv` (표준 라이브러리만, 가장 빠른 길)
  자세한 절차는 `scripts/sheet_adapters.py` 머리 주석에 있습니다.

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
