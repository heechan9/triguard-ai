# Vercel 공개 통계와 Streamlit 분석 앱

## 대표 접속 경로

- [Vercel 공개 통계](https://triguard-ai.vercel.app/)에서 지역·연도별 자료를 조회하고 공유합니다. [CSV 품질 검토](https://triguard-ai.vercel.app/quality)는 브라우저 안에서 처리합니다.
- [기존 Streamlit 앱](https://3bz6wtqeudmpu6rpfwpzql.streamlit.app/)은 휴면 상태일 수 있으며 연결된 저장소와 버전은 확인되지 않았습니다. 권역 점수 재계산, 전체화면 지도와 점검 명단은 [최신 main을 내 PC에서 실행](STREAMLIT_REVIEW.md#내-pc에서-실행)해 확인할 수 있습니다.

## Vercel 빌드와 확인 범위

[`vercel.json`](../vercel.json)은 [공개 통계 빌드 스크립트](../scripts/build_public_statistics.py)를 실행해 `public-statistics/`의 파일과 검증된 데이터로 `dist/`를 구성합니다. Streamlit의 `app.py`는 이 배포에서 실행되지 않습니다. 두 화면의 [기능 비교](FEATURE_PARITY_STATUS.md)를 참고하세요.

2026년 12월 24일 확인 당시 Vercel에서 대표 주소에 연결된 운영 배포는 [main의 e0969cf](https://github.com/heechan9/triguard-ai/commit/e0969cf7d07d6bc04de7f755f4c6b789f23b621d)로 표시됐고 상태는 `READY`였습니다. 이 기록은 Vercel의 배포 정보에 한정됩니다. 보안 헤더 적용 여부와 Streamlit의 배포 버전은 별도로 확인해야 합니다.

## 과거 배포 기록 (2026-09-20)

### 공개 응답 재확인

2026-09-20 공개 URL의 HTTP 응답과 저장소 커밋 `3b45ef8`을 읽기 전용으로
비교했다. `/`, `/app.js`, `/styles.css`는 모두 HTTP 200이지만 저장소 파일과
바이트 내용이 다르다. 공개 HTML에는 `riskMap` 영역이 없다. 이는 지도 복구
완료나 브라우저 클릭 검증을 의미하지 않는다.

홈 응답에서 `X-Content-Type-Options`와 `Referrer-Policy` 헤더가 관측되지
않았다. 저장소의 `vercel.json`에는 두 헤더가 설정돼 있으므로 저장소 설정과
운영 적용 상태를 구분해야 한다. 이번 확인에서는 재배포나 설정 변경을 하지 않았다.

| 공개 응답 | SHA-256 |
|---|---|
| `/` | `a83a4542de5da24c381662228eaca2f70337cdcf9b1ca6e3afb570f6773882a4` |
| `/app.js` | `f7f77af40e6ba75e25ba1864cd099c23f5af0a25828652546e62b07704bee03c` |
| `/styles.css` | `50bee3330b1f0c6a4d9a9b258d1cec0ccd7d8f2db8c6de8248105856585f3acf` |

`data/`의 병무청 CSV 파일은 존재한다. 파일의 존재만 확인했으며 개별 원본
다운로드 URL·공식 기준일·현재 화면과의 데이터 연결은 검증하지 않았다.
README의 포털 수준 출처 안내는 개별 데이터셋의 출처 검증을 대신하지 않는다.

### 이전 관리화면 확인 기록

Vercel 프로젝트 `triguard-ai`의 production 배포는 `dpl_D7rgtq1yHpBrLsoTh6DbywaqrUWq`이며, 대표 alias는 `triguard-ai.vercel.app`입니다. 대표 URL에서 HTML 화면이 열리는 것을 확인했습니다. 전체 기능·데이터 로딩 검증 완료를 뜻하지 않습니다.

당시 대표 화면은 저장소의 UI와 달랐습니다. 배포 목록에서 GitHub 보안 PR #17·#18에 대응하는 신규 배포를 확인하지 못했습니다.

## 보관 연구 점수 갱신

공개데이터 파일이나 계산 규칙이 바뀌면 저장소 루트에서 다음 명령을 실행한다.

```bash
PYTHONPATH=. python scripts/export_web_data.py
```

생성된 `web/data/risk_snapshot.json`을 검토하고 함께 커밋한다. Vercel 빌드에서는 [연구 점수 검증기](../scripts/export_research_scores.py)가 저장된 값을 확인하고 `dist/data/research_scores.json`으로 내보낸다. `web/`의 이전 화면은 배포 대상에서 제외된다.

## 배포

Vercel에서 저장소를 가져오면 루트의 `vercel.json`이 빌드 및 출력 디렉터리를 설정한다. Pull Request에는 Preview 배포를 사용하고, 화면과 결과 스냅샷을 확인한 뒤 운영 배포로 승격한다.

## 해석 범위

- 지역별 점수는 담당자의 원자료 검토 순서를 제안한다.
- 정적 데모는 실시간 탐지 또는 미래 사건 예측을 수행하지 않는다.
- 통합점수만으로 자동 조치하거나 자원을 배분하지 않는다.
- 결과 갱신 시 생성 시각, 경고 목록과 구성요소 점수를 함께 확인한다.
- 지도는 원본 `korea_provinces.json`에서 생성한 경량 웹 스냅샷을 사용하며 외부 지도 API나 API 키를 사용하지 않는다.
- 경기·강원처럼 관할 지방청이 두 곳인 경우 두 지방청의 기록을 따로 표시한다.

공개 통계와 Streamlit은 [같은 시도 경계 파일](../public-statistics/data/korea_provinces.json)을 사용한다. `scripts/export_web_geojson.py`의 출력은 이전 `web/` 화면용이다.
