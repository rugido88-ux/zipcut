# 집컷 (ZipCut) · 관악 TOP 3

관악구 매물 브리핑 웹앱 — 단일 파일(`index.html`) 정적 페이지.

- 라이브: https://rugido88-ux.github.io/zipcut/
- 구조: HTML/CSS/JS 한 파일, 외부 의존성 없음. GitHub Pages(`main` / 루트)로 배포.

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

스크립트가 `index.html`의 `LISTINGS_DATA_V`(캐시 버스팅 값)도 같이 갱신합니다.
새 컬럼을 앱까지 보내려면 `scripts/export_listings.py`의 `SAFE_COLUMNS`에 이름을 추가하세요 —
허용 목록에 없는 컬럼은 조용히 빠지고 경고만 남습니다.

## 미니앱

피클 미니앱 `aed8ecfc-1b27-46db-9530-c41a522f1efc`는 이 폴더의 `index.html`을 그대로 올린 것입니다.
페이지를 고친 뒤 `mini-app update`로 같은 파일을 배포하면 됩니다.
