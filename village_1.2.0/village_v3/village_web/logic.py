"""개편안 다섯 문항의 누적 응답을 검증하고 Unity에 전달할 집 상태를 구성한다."""
if __package__:
    from .config import CONTENT, ELEMENT_RULES
else:
    from config import CONTENT, ELEMENT_RULES


QUESTIONS = [q for category in CONTENT["categories"] for q in category["questions"]]
QUESTION_IDS = [q["id"] for q in QUESTIONS]
LAST_QUESTION = QUESTION_IDS[-1]
CATEGORY_BY_QUESTION = {
    q["id"]: category["id"] for category in CONTENT["categories"] for q in category["questions"]
}


def identity_colors(identity):
    themes = ELEMENT_RULES["themes"]
    representative = themes[identity["characterElement"]]["color"]
    complement = themes[identity["complementElement"]]["color"]
    basis = CONTENT["recommendationBasis"]
    return {
        "representativeColor": representative,
        "complementColor": complement,
        "recommendationBasis": basis,
        "recommendedColor": representative if basis == "representative" else complement,
    }


def question_event(identity, question_id, answers):
    if question_id not in QUESTION_IDS:
        raise ValueError("등록되지 않은 문항이에요.")
    if not isinstance(answers, dict):
        raise ValueError("answers에는 문항별 답변을 넣어 주세요.")
    index = QUESTION_IDS.index(question_id)
    # Q1 is calculated by the server. For Q2–Q5 only answers up to this step are accepted.
    answered_questions = QUESTIONS[1:index + 1]
    allowed = {q["id"] for q in answered_questions}
    if set(answers) - allowed:
        raise ValueError("현재 단계에 해당하지 않는 답변이 포함되어 있어요.")

    data = {**identity, **identity_colors(identity)}
    data["villageDirection"] = ELEMENT_RULES["villageDirections"][data["villageId"]]
    selected = identity["characterElement"]
    for q in answered_questions:
        qid = q["id"]
        if qid not in answers:
            raise ValueError(f"{qid}의 답변이 필요해요.")
        options = (q["optionsByElement"][data["complementElement"]]
                   if q["type"] == "element_object" else q["options"])
        selected = answers[qid]
        if not isinstance(selected, str) or not any(option["value"] == selected for option in options):
            raise ValueError(f"{qid}에서 현재 표시된 보기 중 하나를 골라 주세요.")
        data[q["field"]] = selected

    if "base_color" in data:
        choice = data["base_color"]
        data["resolvedBaseColor"] = data["recommendedColor"] if choice == "recommended" else choice
    if "style" in data:
        data["resultKey"] = f"{data['houseElement']}_{data['style']}"
    scene = (f"Q1.{selected}" if index == 0 else f"{data['villageId']}.{question_id}.{selected}")
    return {
        "schemaVersion": CONTENT["schemaVersion"],
        "type": "question_answered", "questionId": question_id,
        "questionIndex": index + 1, "questionCount": len(QUESTIONS),
        "categoryId": CATEGORY_BY_QUESTION[question_id],
        "selectedValue": selected, "sceneKey": scene, **data,
    }


def final_event(identity, answers):
    last = question_event(identity, LAST_QUESTION, answers)
    village = identity["villageId"]
    return {
        **last, "type": "house_completed",
        "sceneKey": f"{village}.complete.village_entry", "mainSceneKey": f"{village}.complete.house",
    }
