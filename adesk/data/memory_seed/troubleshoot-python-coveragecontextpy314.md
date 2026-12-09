---
name: Troubleshoot:Python:CoverageContextPy314
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: Python 3.14에서 pytest --cov-context=test는 문맥이 빠진다. COVERAGE_CORE=ctrace를 주고, sqlite3.connect를 바꿔치기하는 테스트는 커버리지 실행에서 뺀다.
---

- Python 3.14에서 `pytest --cov-context=test`를 쓰면 기본 core(sysmon)가 문맥을 지원하지 않아 테스트별 문맥이 빠진다(`no-sysmon-context` 경고). 환경 변수 `COVERAGE_CORE=ctrace`를 준다.
- coverage는 결과를 SQLite에 기록한다. `sqlite3.connect`를 바꿔치기하는 테스트는 coverage 기록을 깨뜨려 `INTERNALERROR`(rc=3)를 낸다. 커버리지 실행에서는 그 테스트를 `--deselect`하고 따로 돌린다.
- 추적 부하로 짧은 시간 제한 단언이 실패할 수 있다. 커버리지 실행의 시간 초과 실패는 단독 재실행으로 확인한다.
