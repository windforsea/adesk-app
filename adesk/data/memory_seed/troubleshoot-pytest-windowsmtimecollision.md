---
name: Troubleshoot:Pytest:WindowsMtimeCollision
kind: Troubleshoot
count: 1
updated: 2026-12-09
summary: Windows에서 연달아 쓴 파일은 st_mtime_ns가 같게 남는다. 수정 시각으로 변경을 판단하는 테스트는 os.utime으로 수정 시각을 직접 옮긴다.
---

- 증상: 파일을 다시 쓴 뒤 「수정 시각이 바뀌었으니 다시 처리한다」를 확인하는 테스트가 가끔만 실패한다. 코드 변경 전에도 재현된다.
- 원인: Windows(NTFS)에서 같은 파일을 연달아 쓰면 `st_mtime_ns`가 같게 남는다. 두 번 연속 쓰기 50회 중 47회가 같은 값이었다. 수정 시각만으로 변경을 판단하는 코드는 아주 짧은 간격의 변경을 놓친다.
- 해결: 테스트에서 다시 쓴 뒤 `os.utime(path, ns=(before + 10**9, before + 10**9))`로 수정 시각을 직접 옮긴다. 실제 사용에서도 짧은 간격 변경이 생기면 크기나 내용 해시를 함께 비교한다.
- 확인: 수정 뒤 같은 테스트를 여러 번 반복해 모두 통과하는지 본다.
