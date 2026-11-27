"""카테고리별 누적 응답을 검증해 Unity가 사용할 선택 태그를 만든다."""
if __package__:
    from .config import CONTENT
else:
    from config import CONTENT


CATEGORIES = CONTENT["categories"]
QUESTIONS = {q["id"]: q for category in CATEGORIES for q in category["questions"]
             if q["type"] != "birth"}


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


def add_answer(data, question, answer, *, draft=False):
    qid, field, kind = question["id"], question["field"], question["type"]
    if kind == "text":
        data[field] = (draft_text(answer, question["maxLength"], qid) if draft
                       else checked_text(answer, question["maxLength"], qid))
        return

    if kind == "village_site":
        options = question["optionsByVillage"][data["villageId"]]
    elif kind == "hobby_activity":
        options = question["optionsByHobby"].get(data.get("hobby_group"), [])
    else:
        options = question["options"]

    value = answer.get("value") if isinstance(answer, dict) else answer
    selected = next((option for option in options if option["value"] == value), None)
    if selected is None:
        raise ValueError(f"{qid}에서 현재 표시된 보기 중 하나를 골라 주세요.")
    if "textLabel" in selected:
        if not isinstance(answer, dict) or set(answer) != {"value", "text"}:
            raise ValueError(f"{qid}에서 {selected['textLabel']}을 입력해 주세요.")
        validator = draft_text if draft else checked_text
        data[question["textField"]] = validator(answer["text"], CONTENT["customTextLimit"], qid)
    elif isinstance(answer, dict):
        raise ValueError(f"{qid}에는 선택한 보기 값만 보내 주세요.")

    data[field] = value
    if kind == "hobby_activity":
        data[question["featureField"]] = selected["feature"]


def draft_text(value, limit, question_id):
    return "" if value == "" else checked_text(value, limit, question_id)


def question_preview(identity, question_id, answers):
    if question_id != "Q1" and question_id not in QUESTIONS:
        raise ValueError("미리볼 문항을 확인해 주세요.")
    if set(answers).difference(QUESTIONS):
        raise ValueError("등록되지 않은 문항이 있어요.")

    data = dict(identity)

    if question_id != "Q1":
        for qid, question in QUESTIONS.items():
            if qid in answers:
                add_answer(data, question, answers[qid], draft=True)
            if qid == question_id:
                break

    if "style" in data:
        data["resultKey"] = f"{data['houseElement']}_{data['style']}"

    return {"type": "question_preview", "questionId": question_id, **data}


def house_data(identity, answers, categories):
    data = dict(identity)
    questions = [q for cat in categories for q in cat["questions"] if q["type"] != "birth"]
    if set(answers).difference(q["id"] for q in questions):
        raise ValueError("이 단계에 포함되지 않는 응답이 있어요.")
    for question in questions:
        qid = question["id"]
        if qid not in answers:
            raise ValueError(f"{qid}의 답변이 필요해요.")
        add_answer(data, question, answers[qid])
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
