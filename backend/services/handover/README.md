# services/handover — 인수인계

포트 8104 · 업무 로직 `domains/hr` · 화면 서비스 id `handover`

> **화면에서 접었다.** 화면 메뉴는 없애고, 이 서비스는 `run_all.sh`가 띄우지 않고 켠 서비스에서도 뺀다.
> 코드·skill·계약·시험은 되살릴 수 있게 그대로 둔다.
> 접힌 동안에는 아래 skill(명부 `get_roster` 포함)이 꺼진 서비스로 처리된다.
> 되살리려면 `run_all.sh`의 `APPS`에 줄을 되돌리고 `FOLDED`에서 빼며, 지운 화면과 `services.ts` 항목,
> 화면의 보류 제외 목록(`FOLDED_HOLD_ACTIONS`)도 다시 손본다.

| skill | 등급 |
| --- | --- |
| `get_roster` | read |
| `start_handover` | A |
| `answer_handover_question` | A |
| `confirm_handover` | B |
| `list_handovers` | read |
| `list_open_questions` | read |

- 실행: `uv run --package ax-svc-handover uvicorn svc_handover.main:app --port 8104` (backend/ 에서, 목 모드 `AGENT_TEMPLATE_MOCK=1`)
- 다른 에이전트가 `hr`로 불러도 위 skill이면 이 서비스로 온다 (`route_target`).
- 이 폴더는 `scripts/split_services.py`가 만든다. 손으로 고치지 말고 대응표를 고친다.
