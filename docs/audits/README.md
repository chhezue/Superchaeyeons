# Audits — 감사·리팩터 기록

`refactor`(구조 감사)와 `retro`(하네스 회고)의 출력 위치. `{{감사 로그}}` 슬롯의 기본값.

[작업 흐름 감사와 구현 결과](harness/001-responsibility-workflow.md) · [반영 이력](harness/refactor-log.md)

| 파일 | 쓰는 스킬 |
|------|-----------|
| `{domain}/{NNN}-{kebab-topic}.md` | `refactor` — 감사 결과. 작업 단위 안에서 `001`부터 증가, 주제를 파일명에 (문제 해결 유형) |
| `{domain}/refactor-log.md` | `refactor` — 반영 이력 append |
| `harness-retro-codex.md` (Codex) | `retro` — 하네스 자체 개선 후보 |
