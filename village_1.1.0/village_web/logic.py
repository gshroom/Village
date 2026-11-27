"""카테고리별 누적 응답을 검증해 Unity가 사용할 선택 태그를 만든다."""
if __package__:
    from .config import CONTENT
else:
    from config import CONTENT


CATEGORIES = CONTENT["categories"]


def checked_text(value, limit, question_id):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{question_id}에 내용을 입력해 주세요.")
    if len(value) > limit:
        raise ValueError(f"{question_id}는 {limit}자까지 입력할 수 있어요.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{question_id} 입력 문자를 확인해 주세요.") from None
    return value


def add_answer(data, question, answer, *, partial_text=False):
    qid, field, kind = question["id"], question["field"], question["type"]
    if kind == "text":
        data[field] = checked_text(answer, question["maxLength"], qid)
        return

    if kind == "village_site":
        options = question["optionsByVillage"][data["villageId"]]
    elif kind == "hobby_activity":
        options = question["optionsByHobby"][data["hobby_group"]]
    else:
        options = question["options"]

    value = answer.get("value") if isinstance(answer, dict) else answer
    selected = next((option for option in options if option["value"] == value), None)
    if selected is None:
        raise ValueError(f"{qid}에서 현재 표시된 보기 중 하나를 골라 주세요.")
    if "textLabel" in selected:
        if not isinstance(answer, dict) or set(answer) != {"value", "text"}:
            raise ValueError(f"{qid}에서 {selected['textLabel']}을 입력해 주세요.")
        text = answer["text"]
        if not (partial_text and isinstance(text, str) and not text.strip()):
            data[question["textField"]] = checked_text(text, CONTENT["customTextLimit"], qid)
    elif isinstance(answer, dict):
        raise ValueError(f"{qid}에는 선택한 보기 값만 보내 주세요.")

    data[field] = value
    if kind == "hobby_activity":
        data[question["featureField"]] = selected["feature"]


def house_data(identity, answers, categories, *, preview_question=None, include_answer=True):
    data = dict(identity)
    questions = [q for cat in categories for q in cat["questions"] if q["type"] != "birth"]
    if preview_question is not None:
        for index, question in enumerate(questions):
            if question["id"] == preview_question:
                questions = questions[:index + int(include_answer)]
                break
        else:
            raise ValueError("등록되지 않은 문항이에요.")
    if set(answers).difference(q["id"] for q in questions):
        raise ValueError("이 단계에 포함되지 않는 응답이 있어요.")
    for question in questions:
        qid = question["id"]
        if qid not in answers:
            raise ValueError(f"{qid}의 답변이 필요해요.")
        add_answer(data, question, answers[qid], partial_text=(qid == preview_question))
    if "style" in data:
        data["resultKey"] = f"{data['houseElement']}_{data['style']}"
    return data


def category_event(identity, category_id, answers):
    for index, category in enumerate(CATEGORIES, 1):
        if category["id"] == category_id:
            return {
                "type": "category_completed", "categoryId": category_id,
                "categoryIndex": index, "categoryCount": len(CATEGORIES),
                **house_data(identity, answers, CATEGORIES[:index]),
            }
    raise ValueError("등록되지 않은 카테고리예요.")


def final_event(identity, answers):
    return {"type": "house_completed", **house_data(identity, answers, CATEGORIES)}


def question_preview(identity, question_id, answers, include_answer=True):
    return {
        "type": "question_answered", "questionId": question_id,
        **house_data(identity, answers, CATEGORIES, preview_question=question_id, include_answer=include_answer),
    }
