"""모바일 화면, 오행 계산, Unity 이벤트가 함께 쓰는 팀 질문지."""
import json
from pathlib import Path


QUESTION_FILE = Path(__file__).resolve().parent.parent / "question_tags.json"
CONTENT = json.loads(QUESTION_FILE.read_text(encoding="utf-8"))
ELEMENT_RULES = CONTENT["elementRules"]
ACTIVITY_QUESTION = next(
    question for category in CONTENT["categories"] for question in category["questions"]
    if question["type"] == "hobby_activity"
)
# 팀에서 직접 입력 상한을 확정하면 question_tags.json의 maxLength를 설정한다.
CONTENT["customTextLimit"] = ACTIVITY_QUESTION["maxLength"] or max(ACTIVITY_QUESTION["proposedMaxLengthRange"])
