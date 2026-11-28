# services/org — 조직 변동

포트 8124 · 업무 로직 `domains/hr` · 화면 서비스 id `org`

| skill | 등급 |
| --- | --- |
| `team_headcount` | read |
| `record_org_change` | A |
| `decide_org_change` | A |
| `confirm_team_budget` | A |
| `list_org_changes` | read |
| `set_org_roster_complete` | A |
| `record_leave` | A |
| `cancel_leave` | A |
| `get_presence` | read |
| `find_org_change_basis` | read |
| `parse_org_change_text` | read |
| `describe_org_change` | read |
| `evaluate_agents` | read |
| `judge_step_timings` | read |
| `request_agent_diagnosis` | A |

> 화면 메뉴는 둘이다: 조직 변동(`/org`)과 에이전트 평가(`/agent-eval`, 서버는 따로 없고 이 서비스가 받는다).
> 휴가 skill 3개는 전용 화면이 없다. 인사 AI 직접 대화(`/api/hr/chat`)도 이 서버가 받는다.
> 규칙과 알려진 한계는 `domains/hr/README.md`.

- 실행: `uv run --package ax-svc-org uvicorn svc_org.main:app --port 8124`
  (backend/ 에서, 목 모드 `AGENT_TEMPLATE_MOCK=1`)
- 다른 에이전트가 `hr`로 불러도 위 skill이면 이 서비스로 온다 (`route_target`).
- 이 폴더는 `scripts/split_services.py`가 만든다. 손으로 고치지 말고 대응표를 고친다.
