"use strict";

const app = document.getElementById("app");
const state = {
  config: null, birth: null, birthRequest: null, screen: "intro", index: 0, answers: {}, final: null,
  birthForm: {calendar: "solar", year: "", month: "", day: "", leapMonth: false, time: "", unknown: false},
};
const swatches = {wood: "#4f8674", fire: "#bb6952", earth: "#be993f", metal: "#999eaa", water: "#3d5165"};
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, ch =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]));
const $ = selector => app.querySelector(selector);
let pending = false;
const resultStorageKey = "village.completed-house.v2";

function rememberResult(result) {
  // Store only the completed choices and the opaque result ID, never birth data.
  try { sessionStorage.setItem(resultStorageKey, JSON.stringify(result)); } catch {}
}

function restoreResult() {
  try {
    const result = JSON.parse(sessionStorage.getItem(resultStorageKey) || "null");
    const labels = state.config.elementRules.labels;
    if (!result || result.type !== "house_completed"
        || typeof result.sessionId !== "string" || !/^[A-Za-z0-9_-]{8,128}$/.test(result.sessionId)
        || !Object.hasOwn(labels, result.villageId) || !Object.hasOwn(labels, result.characterElement)
        || !Object.hasOwn(labels, result.houseElement)) return;
    const hobby = questions().find(({question}) => question.id === "Q6").question;
    if (!hobby.options.some(option => option.value === result.hobby_group)) return;
    state.final = result;
    state.screen = "result";
  } catch {}
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {cache:"no-store"} : {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body),
    });
  } catch {
    throw new Error("서버에 연결할 수 없어요. 같은 Wi-Fi에 연결되어 있는지 확인하고 다시 시도해 주세요.");
  }
  let data;
  try { data = await response.json(); } catch { throw new Error("서버 응답을 읽지 못했어요. 잠시 후 다시 시도해 주세요."); }
  if (!response.ok) {
    const error = new Error(data.error || "요청을 처리하지 못했어요. 다시 시도해 주세요.");
    error.resetSession = Boolean(body?.sessionId) && (response.status === 404 || response.status === 409);
    throw error;
  }
  return data;
}

function showError(text) {
  const message = $("#error");
  if (message) { message.textContent = text; message.focus(); }
}

async function submit(action) {
  if (pending) return;
  pending = true;
  const buttons = [...app.querySelectorAll("button")];
  const form = app.querySelector("form");
  if (form) form.inert = true;
  buttons.forEach(button => { button.disabled = true; });
  try { await action(); }
  catch (error) {
    if (form) form.inert = false;
    showError(error.message);
    if (error.resetSession) {
      const again = document.createElement("button");
      again.type = "button";
      again.className = "secondary";
      again.textContent = "출생 정보부터 다시 확인";
      again.onclick = () => { state.birth = null; state.birthRequest = null; go("birth"); };
      $("#error").append(document.createElement("br"), again);
    }
  }
  finally { pending = false; if (form) form.inert = false; buttons.forEach(button => { button.disabled = false; }); }
}

const errorRegion = '<p id="error" class="field-error" role="alert" tabindex="-1"></p>';
const arrow = '<span class="arrow" aria-hidden="true"></span>';
function actions(nextLabel, backLabel="이전") {
  return errorRegion + '<div class="actions"><button type="button" class="text-btn" id="back">'
    + escapeHtml(backLabel) + '</button><button class="primary" type="submit" id="next">'
    + escapeHtml(nextLabel) + arrow + '</button></div>';
}
function elementName(key) {
  return state.config.elementRules.labels[key];
}
function questions() {
  return state.config.categories.flatMap(category =>
    category.questions.filter(question => question.type !== "birth").map(question => ({category, question})));
}

let previewQueue = null;
let nextPreview = null;
function updatePreview(all, index, includeAnswer) {
  const form = $("#answer-form");
  nextPreview = {
    form,
    payload: {
      sessionId: state.birth.sessionId,
      questionId: all[index].question.id,
      includeAnswer,
      answers: Object.fromEntries(all.slice(0, index + Number(includeAnswer))
        .map(({question}) => [question.id, state.answers[question.id]])),
    },
  };
  if (previewQueue) return;
  previewQueue = (async () => {
    // A pending selection must finish before a newer preview or rollback is sent.
    while (nextPreview) {
      const {payload, form: source} = nextPreview;
      nextPreview = null;
      try {
        await api("/api/preview", payload);
      } catch (error) {
        if (source?.isConnected && !pending) showError(error.message);
      }
    }
    previewQueue = null;
  })();
}

function go(screen) {
  state.screen = screen;
  render();
  const heading = app.querySelector("h1");
  if (heading) { heading.tabIndex = -1; heading.focus({preventScroll: true}); }
  window.scrollTo(0, 0);
}
function stages(activeCategoryId) {
  const stages = state.config.categories;
  const pos = stages.findIndex(stage => stage.id === activeCategoryId);
  return '<aside class="sidebar" aria-label="체험 단계"><p class="side-heading">내가 살고<br>싶은 집</p><ol class="steps">'
    + stages.map((stage, i) => '<li class="' + (i === pos ? "active" : i < pos ? "done" : "") + '"'
      + (i === pos ? ' aria-current="step"' : "") + '><span class="dot" aria-hidden="true"></span>'
      + escapeHtml(stage.label) + '</li>').join("") + '</ol></aside>';
}
function frame(category, stepText, fraction, body) {
  const title = state.config.categories.find(cat => cat.id === category).label;
  return '<div class="workflow">' + stages(category) + '<section><div class="stage-header"><p class="kicker">'
    + escapeHtml(title) + '</p><span class="count">' + escapeHtml(stepText) + '</span></div>'
    + '<div class="track" aria-hidden="true"><span style="width:' + (fraction*100) + '%"></span></div>' + body + '</section></div>';
}

function renderIntro() {
  const key = Object.entries(state.config.elementRules.labels).map(([id,label]) =>
    '<span><i aria-hidden="true" style="--swatch:' + swatches[id] + '"></i>' + escapeHtml(label) + '</span>').join("");
  app.innerHTML = '<div class="intro"><div><p class="kicker">오행 마을 전시</p>'
    + '<h1>내가 살고 싶은 집,<br>우리가 만드는 마을</h1>'
    + '<p class="intro-copy">나의 오행 캐릭터를 만나고, 집터부터 실내까지 원하는 대로 골라 보세요. 완성한 집은 마을에 한 채씩 모여요.</p>'
    + '<button type="button" class="primary" id="start">집 짓기 시작' + arrow + '</button></div>'
    + '<figure class="map-plate"><img src="/village-concept.jpg" width="1454" height="818" alt="산과 강을 사이에 두고 다섯 오행 마을이 모인 풍경">'
    + '<figcaption class="caption">다섯 마을의 풍경<span class="element-key">' + key + '</span></figcaption></figure></div>';
  $("#start").onclick = () => go("birth");
}

function renderBirth() {
  const v=state.birthForm;
  const chosen = cal => cal === v.calendar ? " checked" : "";
  const datePart = (name,value,suffix,placeholder,len) => '<label><input type="text" inputmode="numeric" class="input" '
    + 'aria-label="' + suffix + '" name="' + name + '" maxlength="' + len + '" placeholder="' + placeholder
    + '" value="' + escapeHtml(value) + '" autocomplete="off"><span aria-hidden="true">' + suffix + '</span></label>';
  const body = '<form id="birth-form" novalidate><h1 class="question">언제 태어났나요?</h1>'
    + '<p class="note">생년월일과 태어난 시각으로 내 오행 캐릭터와 집을 지을 마을을 찾아요.</p><div class="fields">'
    + '<fieldset class="field"><legend class="field-label">달력</legend><div class="segment"><label><input type="radio" name="calendar" value="solar"'
    + chosen("solar") + '>양력</label><label><input type="radio" name="calendar" value="lunar"' + chosen("lunar") + '>음력</label></div>'
    + '<div id="leap-box"' + (v.calendar === "solar" ? " hidden" : "") + '><label class="check"><input name="leap" type="checkbox"'
    + (v.leapMonth ? " checked" : "") + '>윤달이에요</label></div></fieldset>'
    + '<fieldset class="field"><legend class="field-label">생년월일</legend><div class="date-parts">'
    + datePart("year",v.year,"년","1999",4) + datePart("month",v.month,"월","05",2) + datePart("day",v.day,"일","17",2) + '</div></fieldset>'
    + '<div class="field"><label for="birth-time" class="field-label">태어난 시각</label>'
    + '<input type="time" id="birth-time" name="time" class="input" style="max-width:250px" value="' + escapeHtml(v.time) + '"'
    + (v.unknown ? ' disabled' : "") + '><label class="check"><input name="unknown" type="checkbox"' + (v.unknown ? ' checked' : '') + '>태어난 시각을 몰라요</label></div></div>'
    + actions("내 오행 확인", "처음으로") + '</form>';
  app.innerHTML = frame("identity_site","Q1",0,body);
  const form = $("#birth-form");
  const f = form.elements;
  function saveBirth() {
    Object.assign(v, {calendar:f.calendar.value,year:f.year.value,month:f.month.value,day:f.day.value,
      leapMonth:f.leap.checked,time:f.time.value,unknown:f.unknown.checked});
  }
  form.addEventListener("input", () => {
    saveBirth();
    $("#leap-box").hidden = v.calendar === "solar";
    f.time.disabled = v.unknown;
  });
  $("#back").onclick = () => { saveBirth(); go("intro"); };
  form.onsubmit = event => {
    event.preventDefault();
    submit(async () => {
      saveBirth();
      if (!/^\d{4}$/.test(v.year) || !/^\d{1,2}$/.test(v.month) || !/^\d{1,2}$/.test(v.day))
        throw new Error("생년월일을 숫자로 입력해 주세요. 연도는 네 자리예요.");
      if (!v.unknown && !v.time) throw new Error("태어난 시각을 입력하거나 ‘태어난 시각을 몰라요’를 선택해 주세요.");
      const request = {calendar:v.calendar,date:v.year+"-"+v.month.padStart(2,"0")+"-"+v.day.padStart(2,"0"),
        leapMonth:v.calendar==="lunar" && v.leapMonth,time:v.unknown ? null : v.time};
      if (!state.birth || JSON.stringify(request) !== JSON.stringify(state.birthRequest)) {
        const birth = await api("/api/birth", state.birth ? {...request, sessionId: state.birth.sessionId} : request);
        if (state.birth?.villageId !== birth.villageId) delete state.answers.Q2;
        state.birth = birth;
        state.birthRequest = request;
      }
      state.index=0;
      go("profile");
    });
  };
}

function renderProfile() {
  const b = state.birth;
  const village = elementName(b.villageId);
  const direction = state.config.elementRules.villageDirections[b.villageId];
  const counts=Object.entries(state.config.elementRules.labels).map(([id,label]) => '<li style="--swatch:' + swatches[id] + '">'
    + escapeHtml(label) + '<strong>' + escapeHtml(b.counts[id]) + '</strong></li>').join("");
  const body='<form id="profile"><h1 class="question">나의 ' + escapeHtml(elementName(b.characterElement)) + ' 캐릭터는<br>'
    + escapeHtml(direction + " " + village) + ' 마을에 집을 지어요.</h1>'
    + '<ul class="profile-list" aria-label="생년월일시의 오행 개수">' + counts + '</ul>'
    + '<p>가장 많이 나온 오행이 내 캐릭터가 돼요. 같은 수가 나오면 목, 화, 토, 금, 수 순서에서 앞선 오행을 골라요. 집과 마을에는 캐릭터가 생하는 다음 오행을 적용해요.</p><p class="birth-note">'
    + (b.timeKnown ? '태어난 시각을 포함한 여덟 글자' : '태어난 시각을 제외한 여섯 글자') + '를 기준으로 계산했어요.</p>'
    + (b.termDayTimeUnknown ? '<p class="birth-note">태어난 날에 절기가 바뀌어요. 시각을 몰라 한국 시각 정오로 계산했으며, 실제 태어난 시각에 따라 오행이 달라질 수 있어요.</p>' : '')
    + actions("집터 고르기", "출생 정보 수정") + '</form>';
  app.innerHTML=frame("identity_site","오행 확인",1/(questions().length+1),body);
  $("#back").onclick=()=>go("birth");
  $("#profile").onsubmit=e=>{e.preventDefault();state.index=0;go("question");};
}

function valueOf(answer) {
  return typeof answer === "object" && answer !== null ? answer.value : answer;
}

function optionsFor(question, villageId = state.birth.villageId, hobby = state.answers.Q6) {
  if (question.type === "village_site") return question.optionsByVillage[villageId];
  if (question.type === "hobby_activity") return question.optionsByHobby[hobby];
  return question.options || [];
}

function lengthHint(limit) {
  return '<p class="input-hint" id="input-hint">최대 ' + limit
    + '자 <span id="length-count" aria-hidden="true"></span></p>';
}

function customField(options, selected, answer) {
  if (!options.some(option => option.textLabel)) return "";
  const visible = Boolean(selected?.textLabel);
  const text = visible && typeof answer === "object" ? answer.text : "";
  return '<div id="custom-field" class="free-field"' + (visible ? "" : " hidden") + '>'
    + '<label for="custom-input" id="custom-label" class="field-label">'
    + escapeHtml(selected?.textLabel) + '</label><input type="text" id="custom-input" class="input"'
    + ' aria-describedby="input-hint" value="' + escapeHtml(text) + '">'
    + lengthHint(state.config.customTextLimit) + '</div>';
}

function renderQuestion() {
  const all = questions();
  const {category, question} = all[state.index];
  const saved = state.answers[question.id];
  const value = valueOf(saved);
  const isText = question.type === "text";
  const options = optionsFor(question);
  const chosen = options.find(option => option.value === value);
  let controls;
  if (isText) {
    controls = '<textarea id="answer-text" aria-labelledby="question-title" aria-describedby="input-hint"'
      + ' class="input" rows="4" placeholder="자유롭게 적어 주세요.">' + escapeHtml(saved) + '</textarea>'
      + lengthHint(question.maxLength);
  } else {
    controls = '<div class="choice-list" role="radiogroup" aria-labelledby="question-title">' + options.map(option =>
      '<label class="choice"><input type="radio" name="answer" value="' + escapeHtml(option.value) + '"'
      + (option.value === value ? ' checked' : '') + '><span class="radio-dot" aria-hidden="true"></span>'
      + '<span><span class="choice-label">' + escapeHtml(option.label) + '</span>'
      + (option.description ? '<span class="choice-description">' + escapeHtml(option.description) + '</span>' : '')
      + '</span></label>').join("") + '</div>' + customField(options, chosen, saved);
  }
  let help = question.help;
  if (question.type === "village_site") {
    const village = state.birth.villageId;
    help = state.config.elementRules.villageDirections[village] + " " + elementName(village) + " 마을의 집터예요.";
  }
  const last = state.index === all.length - 1;
  const fraction = (state.index + 2) / (all.length + 1);
  app.innerHTML = frame(category.id, question.id, fraction,
    '<form id="answer-form" novalidate><h1 id="question-title" class="question">' + escapeHtml(question.label) + '</h1>'
    + (help ? '<p class="note">' + escapeHtml(help) + '</p>' : '')
    + controls + actions(last ? "내 집 완성하기" : "다음") + '</form>');

  const form = $("#answer-form");
  const inputText = isText ? $("#answer-text") : $("#custom-input");
  const limit = isText ? question.maxLength : state.config.customTextLimit;
  function refreshCount() {
    if (!inputText) return;
    const count = [...inputText.value].length;
    const hint = $("#input-hint");
    $("#length-count").textContent = "(" + count + "/" + limit + ")";
    hint.classList.toggle("over-limit", count > limit);
    inputText.setAttribute("aria-invalid", String(count > limit));
  }
  function save() {
    if (isText) {
      state.answers[question.id] = inputText.value;
    } else {
      const radio = form.querySelector('input[name="answer"]:checked');
      if (!radio) return;
      const option = options.find(option => option.value === radio.value);
      const changed = valueOf(state.answers[question.id]) !== option.value;
      if (changed && question.id === "Q6") delete state.answers["Q6-1"];
      if (inputText) {
        if (changed) inputText.value = "";
        $("#custom-field").hidden = !option.textLabel;
        $("#custom-label").textContent = option.textLabel || "";
      }
      state.answers[question.id] = option.textLabel ? {value: option.value, text: inputText.value} : option.value;
    }
    refreshCount();
  }
  refreshCount();
  updatePreview(all, state.index, false);
  form.addEventListener("input", () => {
    save();
    const answer = state.answers[question.id];
    const text = isText ? answer : typeof answer === "object" ? answer.text : null;
    const includeAnswer = Boolean(answer) && (text === null
      || ([...text].length <= limit && (!isText || Boolean(text.trim()))));
    updatePreview(all, state.index, includeAnswer);
  });
  $("#back").onclick = () => {
    const previousIndex = Math.max(0, state.index - 1);
    for (const {question: item} of all.slice(previousIndex)) {
      delete state.answers[item.id];
    }
    if (state.index === 0) {
      go("profile");
      updatePreview(all, 0, false);
      return;
    }
    state.index = previousIndex;
    go("question");
  };
  form.onsubmit = event => {
    event.preventDefault();
    submit(async () => {
      save();
      const answer = state.answers[question.id];
      if (!answer) throw new Error(isText ? "이 집에서 보내고 싶은 순간을 적어 주세요." : "보기 하나를 골라 주세요.");
      const enteredText = isText ? answer : typeof answer === "object" ? answer.text : null;
      if (enteredText !== null) {
        if (!enteredText.trim()) throw new Error("빈칸에 내용을 입력해 주세요.");
        if ([...enteredText].length > limit) throw new Error(limit + "자까지 입력할 수 있어요.");
      }
      const next = all[state.index + 1];
      const answers = Object.fromEntries(all.slice(0, state.index + 1)
        .map(({question: item}) => [item.id, state.answers[item.id]]));
      const sessionId = state.birth.sessionId;
      if (!next || next.category.id !== category.id) {
        await previewQueue;
        await api("/api/progress", {sessionId, categoryId: category.id, answers});
        if (!next) {
          state.final = await api("/api/complete", {sessionId, answers});
          rememberResult(state.final);
          go("result");
          return;
        }
      }
      state.index++;
      go("question");
    });
  };
}

function renderResult() {
  const result = state.final;
  const byId = Object.fromEntries(questions().map(({question}) => [question.id, question]));
  function optionLabel(id) {
    const q = byId[id];
    const options = optionsFor(q, result.villageId, result.hobby_group);
    return options.find(option => option.value === result[q.field])?.label || "";
  }
  function rows(items, className) {
    return items.map(([label, value]) =>
      '<div' + (className ? ' class="' + className + '"' : '') + '><dt>' + escapeHtml(label) + '</dt><dd>'
      + escapeHtml(value) + '</dd></div>').join("");
  }
  const banner = [
    ["내 캐릭터", elementName(result.characterElement)],
    ["입주할 마을", elementName(result.villageId) + " 마을"],
    ["집 분위기", optionLabel("Q8")],
  ];
  const details = [
    ["집터", optionLabel("Q2")], ["층 구성", optionLabel("Q3")], ["지붕", optionLabel("Q4")],
    ["마당", optionLabel("Q5")], ["취미", optionLabel("Q6")],
    ["취미 활동", result.hobby_text || optionLabel("Q6-1")], ["넉넉하게 쓸 공간", optionLabel("Q7")],
    ["실내 재료", optionLabel("Q9")],
  ];
  app.innerHTML = '<article class="result"><p class="kicker">나의 집</p><h1 class="result-title">집을 완성했어요</h1>'
    + '<dl class="result-banner">' + rows(banner) + '</dl>'
    + '<div id="house-media"></div>'
    + '<h2>내가 고른 집의 특징</h2><dl class="summary-list">' + rows(details, "summary-row") + '</dl>'
    + '<h2>이 집에서 보내고 싶은 순간</h2><p class="wish">' + escapeHtml(result.scene_text) + '</p>'
    + '<div class="actions"><button class="secondary" type="button" id="again">처음부터 다시 하기</button></div></article>';
  if (window.VillageMedia) {
    window.VillageMedia.mount($("#house-media"), result.sessionId,
      elementName(result.villageId) + " 마을에 지은 나의 집");
  }
  $("#again").onclick = () => {
    window.VillageMedia?.forget(result.sessionId);
    try { sessionStorage.removeItem(resultStorageKey); } catch {}
    state.birth = null;
    state.birthRequest = null;
    state.final = null;
    state.answers = {};
    state.index = 0;
    state.birthForm = {calendar:"solar",year:"",month:"",day:"",leapMonth:false,time:"",unknown:false};
    go("intro");
  };
}
function render() {
  window.VillageMedia?.unmount();
  ({intro:renderIntro,birth:renderBirth,profile:renderProfile,question:renderQuestion,result:renderResult})[state.screen]();
}
async function load() {
  app.setAttribute("aria-busy","true");
  try {
    state.config=await api("/api/config");
    restoreResult();
    render();
  } catch(error) {
    app.innerHTML='<p class="error-box" role="alert">'+escapeHtml(error.message)+'</p><button id="retry" class="secondary">다시 불러오기</button>';
    $("#retry").onclick=load;
  } finally { app.setAttribute("aria-busy","false"); }
}
load();
