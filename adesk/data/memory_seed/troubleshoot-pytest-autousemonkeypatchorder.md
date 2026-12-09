---
name: Troubleshoot:Pytest:AutouseMonkeypatchOrder
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: monkeypatch만 받는 전역 autouse fixture는 tmp_path보다 먼저 생겨 teardown ERROR를 낼 수 있다. 원래 값을 저장하고 yield 뒤 직접 복원한다.
---

- 관찰: conftest에 `monkeypatch`만 받는 autouse fixture를 더하면 이름순으로 다른 autouse보다 먼저 설정돼 `monkeypatch`가 `tmp_path`보다 먼저 생긴다. 그러면 teardown에서 `tmp_path` 삭제(`tmp_path_retention_policy=failed`)가 테스트의 `os.scandir` 등 패치를 되돌리기 전에 돌아 teardown ERROR가 난다.
- 확인: `pytest --setup-plan -k <테스트>`로 SETUP·TEARDOWN 순서를 본다. 기본 보관 정책에서는 재현되지 않을 수 있으니 `-o tmp_path_retention_policy=failed`로 재현한다.
- 해결: 전역 autouse 가짜 fixture는 `monkeypatch` 대신 원래 값을 저장하고 `yield` 뒤 직접 복원한다.
