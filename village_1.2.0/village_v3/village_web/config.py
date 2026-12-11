"""모바일 화면·오행 계산·Unity 이벤트에 공통으로 사용하는 전시 설정."""
import json
from pathlib import Path


QUESTION_FILE = Path(__file__).resolve().parent.parent / "question_tags.json"
CONTENT = json.loads(QUESTION_FILE.read_text(encoding="utf-8"))
ELEMENT_RULES = CONTENT["elementRules"]
if CONTENT["recommendationBasis"] not in ("representative", "complement"):
    raise ValueError("recommendationBasis는 representative 또는 complement여야 합니다.")
