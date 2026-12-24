# 지방청별 점수 검산

보관한 결과와 배포할 자료를 **지방청 이름으로 연결**한다. 행 번호가 바뀌어도 같은 이름에 같은 값이 연결되면 통과한다. 반대로 전북과 충북의 이름만 바꾸면 각 행의 가중합과 등급, 전국 건수는 여전히 맞지만 지방청별 대조에서 실패한다.

| 검증 단계 | 비교하는 대상 | 불일치 시 동작 |
|---|---|---|
| 정적 웹 빌드 | 2026-09-02 보관본, 배포용 점수, 검증 보고서, 2018년 기준 시도 코드와 이름 | 배포 파일 목록을 만들기 전에 빌드 중단 |
| 독립 검산 | 현재 Git 커밋, 배포 파일 목록과 각 파일의 크기·SHA-256, 지방청별 점수 | 종료 코드 1과 JSON 오류 출력 |
| 공개 웹 | 17개 시도 선택, 14개 지방청의 등급·공동 순위·가중 기여, 지역 보고서, 내려받은 CSV | Chrome 검사 실패 |
| 로컬 Streamlit | 저장소 기본 자료로 다시 계산한 결과, 지도 4개 지표, 순위·등급, 내려받은 CSV | Python 또는 Chrome 검사 실패 |
| 브라우저에서 점수 파일 수신 | 빌드에 기록한 점수 파일의 SHA-256과 실제 응답 바이트 | 점수·순위·결과 CSV 보류, 정상 응답 재시도 가능 |

## 기준과 재현 범위

[독립 검산 코드](../scripts/verify_regional_evidence.py)는 Python 표준 라이브러리만 사용한다. 계산 엔진과 내보내기 함수를 불러오지 않는다. 검토한 [보관본](../web/data/risk_snapshot.json)의 파일 해시를 고정하고 14개 지방청의 인력·감염병·물자 점수를 각각 40%·40%·20%로 합산한다. 이 보관본에서는 십진수로 소수 둘째 자리까지 반올림한 값이 모두 일치한다. 35점부터 주의, 60점부터 위험으로 판정한다. 동점은 자신보다 높은 점수의 개수에 1을 더해 순위를 매긴다.

- 경기·강원은 각 지방청을 따로 검증한다. 부산과 울산처럼 같은 지방청을 공유하는 시도는 관할 수치를 중복 합산하지 않는다.
- [오류 주입 검사](../tests/test_public_release_guard.py)는 임시 복사본에서 이름을 교환하는 91개 조합과 중복·누락·가중치 변경·출처 불일치·총점이 유지되는 구성값 변경을 확인한다. README의 요약표도 대조한다.
- 보관본 교체 시에는 기존 값과 달라진 지방청, 원자료와 계산 근거를 먼저 검토한 뒤 기준 해시와 문서, 대응 테스트를 함께 갱신한다. 실패한 빌드에서 새 기준을 자동 채택하지 않는다.
- 입력 파일별 과거 해시가 없어서 생성 당시 입력과의 동일성은 확인하지 못한다. 현재 기본 자료로 과거 출력이 재현되는지만 검사한다. 사용자 업로드, 시뮬레이션, 병역판정검사 조회 연도 변경에는 보관 점수와 같아야 한다는 조건을 적용하지 않는다.
- 응답 검사는 배포본 간 혼합과 전송 오류를 확인한다. 검증 정보와 파일이 동시에 교체된 경우의 진위, 실제 예측력, 자료 최신성, 정책 효과는 평가하지 않는다.

## 로컬 실행

저장소 루트에서 Git과 Python 3.11 이상을 사용한다. 첫 두 명령에는 별도 패키지가 필요 없다. 빌드 시 기존 `dist/`를 재생성한다. 두 번째 명령은 결과물을 읽기만 한다.

```sh
python3 scripts/build_public_statistics.py
python3 -m scripts.verify_regional_evidence
```

전체 회귀검사는 가상환경에서 Node.js 22와 Chrome을 사용한다. Chrome이 자동으로 잡히지 않으면 `TRIGUARD_CHROME`에 실행 파일을 지정하거나 `python3 -m playwright install chromium`을 실행한다.

```sh
python3 -m pip install -r requirements.txt playwright==1.62.0
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m scripts.validate_grades
node --test tests/*.cjs
python3 -m unittest discover -s tests/ui -v
python3 tests/browser/public_brief.py -v
python3 tests/browser/streamlit_map.py -v
```

[GitHub Actions](../.github/workflows/public-statistics.yml)의 `evidence-gate`는 공개 자료 검증, 점수 회귀검사, Streamlit 검사, Windows 실험 3개가 모두 성공해야 통과한다. 실패·취소·건너뛰기를 성공으로 처리하지 않는다. Python·웹·Streamlit 작업은 생성된 로그를 실패 시에도 최대 14일간 보관한다. 의존성 감사와 일반 업로드 보안 워크플로는 별도로 표시된다. 이 작업은 GitHub의 필수 검사 설정을 바꾸지 않는다. Vercel 빌드 자체에서 차단되는 범위는 첫 번째 행이다.
