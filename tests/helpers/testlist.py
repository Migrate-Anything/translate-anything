"""What a test plays of the agent that says what each source test file is (`tak tests rule`)."""

import json


def submit(ws, answer: dict) -> dict:
    from tak.testing.translated import sourcelist as SL
    p = ws.root / "test_list.json"
    p.write_text(json.dumps(answer))
    SL.submit_rule(ws, str(p))
    return SL.verify_rule(ws)
