"use strict";

const app = document.getElementById("app");
const state = {
  config: null, birth: null, lastBirthInput: null, screen: "intro", index: 0, answers: {}, review: null,
  cameraReady: false, reviewView: "exterior",
  birthForm: {calendar: "solar", year: "", month: "", day: "", leapMonth: false, time: "", unknown: false},
};
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, ch =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]));
const $ = selector => app.querySelector(selector);
let pending = false;
let previewQueue = Promise.resolve();
const sessionStorageKey = "villageV3.activeSession";

function rememberedSession() {
  try { return sessionStorage.getItem(sessionStorageKey); } catch { return null; }
}

function rememberSession(sessionId) {
  try {
    if (sessionId) sessionStorage.setItem(sessionStorageKey, sessionId);
    else sessionStorage.removeItem(sessionStorageKey);
  } catch { /* The current flow still works when browser storage is unavailable. */ }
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
  finishCameraPress();
  pending = true;
  const buttons = [...app.querySelectorAll("button")].filter(button => !button.disabled);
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
      again.onclick = () => {
        rememberSession(null);
        state.birth = null;
        state.answers = {};
        state.review = null;
        state.cameraReady = false;
        go("birth");
      };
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
function colorLabel(code) {
  const theme = Object.values(state.config.elementRules.themes).find(item => item.color === code);
  return theme ? theme.colorLabel : code;
}
function questions() {
  return state.config.categories.flatMap(category =>
    category.questions.filter(question => question.type !== "birth").map(question => ({category, question})));
}
function go(screen) {
  finishCameraPress();
  state.screen = screen;
  render();
  const heading = app.querySelector("h1");
  if (heading) { heading.tabIndex = -1; heading.focus({preventScroll: true}); }
  window.scrollTo(0, 0);
}
function stages(activeCategoryId) {
  const stages = state.config.categories;
  const pos = stages.findIndex(stage => stage.id === activeCategoryId);
  return '<aside class="sidebar" aria-label="체험 단계"><p class="side-heading">오행 마을에서<br>짓는 나의 집</p><ol class="steps">'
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
  app.innerHTML = '<div class="intro"><div><h1>오행 마을에서<br>짓는 나의 집</h1>'
    + '<p class="intro-copy">나의 대표 오행과 보완 테마를 확인하고 집의 외관, 색, 분위기와 소품을 골라 보세요.</p>'
    + '<button type="button" class="primary" id="start">시작하기' + arrow + '</button></div>'
    + '<figure class="map-plate"><img src="/village-concept.jpg" width="1039" height="585" alt="호수와 숲으로 이어진 오행 마을 전경"></figure></div>';
  $("#start").onclick = () => go("birth");
}

function renderBirth() {
  const v=state.birthForm;
  const chosen = cal => cal === v.calendar ? " checked" : "";
  const datePart = (name,value,suffix,placeholder,len) => '<label><input type="text" inputmode="numeric" class="input" '
    + 'aria-label="' + suffix + '" name="' + name + '" maxlength="' + len + '" placeholder="' + placeholder
    + '" value="' + escapeHtml(value) + '" autocomplete="off"><span aria-hidden="true">' + suffix + '</span></label>';
  const body = '<form id="birth-form" novalidate><h1 class="question">언제 태어났나요?</h1>'
    + '<p class="note">생년월일과 태어난 시각으로 대표 오행과 보완 테마를 확인해요.</p><div class="fields">'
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
  app.innerHTML = frame(state.config.categories[0].id,"1 / 5",1/5,body);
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
      const birth = await api("/api/birth", state.birth ? {...request, sessionId: state.birth.sessionId} : request);
      if (state.lastBirthInput && Object.keys(request).some(key => request[key] !== state.lastBirthInput[key])) {
        delete state.answers.Q5;
        if (state.answers.Q3 === "recommended" && state.birth?.recommendedColor !== birth.recommendedColor) {
          delete state.answers.Q3;
        }
      }
      state.lastBirthInput = request;
      state.birth = birth;
      state.cameraReady = false;
      rememberSession(birth.sessionId);
      state.index=0;
      go("profile");
    });
  };
}

function rows(items) {
  return items.map(([label, value]) => '<div class="summary-row"><dt>' + escapeHtml(label) + '</dt><dd>'
    + escapeHtml(value) + '</dd></div>').join("");
}

function renderProfile() {
  const b = state.birth;
  const summary = rows([
    ["대표 오행", elementName(b.characterElement)], ["보완 테마", elementName(b.complementElement)],
    ["대표색", colorLabel(b.representativeColor)], ["보완색", colorLabel(b.complementColor)],
  ]);
  const body = '<form id="profile"><h1 class="question">나의 오행</h1><dl class="summary-list">'
    + summary + '</dl>'
    + (b.termDayTimeUnknown ? '<p class="birth-note">태어난 날에 절기가 바뀌어 한국 시각 정오를 기준으로 계산했어요.</p>' : '')
    + actions("집 외관 고르기", "출생 정보 수정") + '</form>';
  app.innerHTML = frame(state.config.categories[0].id, "1 / 5", 1/5, body);
  $("#back").onclick = () => go("birth");
  $("#profile").onsubmit = event => {event.preventDefault(); state.index = 0; go("question");};
}

function optionsFor(question) {
  return question.type === "element_object"
    ? question.optionsByElement[state.birth.complementElement] : question.options;
}

function sendInOrder(path, payload) {
  const request = previewQueue.then(() => api(path, payload));
  previewQueue = request.catch(() => {});
  return request;
}

function sendPreview(payload) {
  return sendInOrder("/api/preview", payload);
}

function sendCamera(action) {
  return sendInOrder("/api/camera", {sessionId: state.birth.sessionId, action});
}

const cameraKeys = [
  ["up", "↑", "위"], ["left", "←", "왼쪽"], ["reset", "초기화", "카메라 초기화"],
  ["right", "→", "오른쪽"], ["down", "↓", "아래"],
];
function cameraControls() {
  return '<div id="camera-controls" class="camera-controls" role="group" aria-label="카메라 방향"'
    + ' aria-describedby="camera-hint"' + (state.cameraReady ? "" : " hidden") + '><div class="camera-pad">'
    + cameraKeys.map(([action, text, label]) => '<button type="button" class="camera-key" data-camera-action="'
      + action + '" aria-label="' + label + '">' + text + '</button>').join("")
    + '</div><p id="camera-hint">화살표로 카메라를 움직일 수 있습니다</p></div>';
}

function bindCameraControls() {
  const controls = $("#camera-controls");
  for (const button of controls.querySelectorAll("[data-camera-action]")) {
    const action = button.dataset.cameraAction;
    if (action === "reset") {
      button.onclick = () => {
        finishCameraPress();
        controlCamera(action, controls);
      };
      continue;
    }
    button.onclick = event => {
      // Keyboard and assistive technology can activate the button without pointer events.
      if (!event || (event.detail === 0 && !event.pointerType)) controlCamera(action, controls);
    };
    button.onpointerdown = event => {
      if (event.button !== 0 || !event.isPrimary) return;
      if (beginCameraPress(action, controls, "pointer:" + event.pointerId)) {
        button.setPointerCapture(event.pointerId);
      }
    };
    button.onpointerup = event => finishCameraPress("pointer:" + event.pointerId, true);
    button.onpointercancel = button.onlostpointercapture = button.onpointerleave =
      event => finishCameraPress("pointer:" + event.pointerId);
    button.onpointermove = event => {
      const rect = button.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom)
        finishCameraPress("pointer:" + event.pointerId);
    };
    button.oncontextmenu = event => event.preventDefault();
  }
}

function controlCamera(action, controls) {
  if (pending || !state.cameraReady || controls.hidden) return;
  sendCamera(action).catch(error => {
    if (controls.isConnected && !pending) showError(error.message);
  });
}

let cameraPress = null;

function beginCameraPress(action, controls, id) {
  if (cameraPress || pending || !state.cameraReady || controls.hidden) return false;
  const press = {action, controls, id, sessionId: state.birth.sessionId, held:false, waiting:false};
  cameraPress = press;
  press.delay = setTimeout(() => {
    press.held = true;
    renewCameraPress(press);
    press.heartbeat = setInterval(() => renewCameraPress(press), 140);
  }, 170);
  return true;
}

function renewCameraPress(press) {
  if (cameraPress !== press || press.waiting) return;
  press.waiting = true;
  sendInOrder("/api/camera", {sessionId: press.sessionId, action:"hold", direction:press.action})
    .catch(error => {
      if (cameraPress !== press) return;
      finishCameraPress();
      if (press.controls.isConnected && !pending) showError(error.message);
    }).finally(() => { press.waiting = false; });
}

function finishCameraPress(id, tap = false) {
  const press = cameraPress;
  if (!press || (id !== undefined && press.id !== id)) return;
  cameraPress = null;
  clearTimeout(press.delay);
  clearInterval(press.heartbeat);
  if (press.held) {
    sendInOrder("/api/camera", {sessionId:press.sessionId, action:"stop"}).catch(() => {});
  } else if (tap) {
    controlCamera(press.action, press.controls);
  }
}

const arrowKeys = new Map([["ArrowUp", "up"], ["ArrowDown", "down"], ["ArrowLeft", "left"], ["ArrowRight", "right"]]);
document.addEventListener("keydown", event => {
  const direction = arrowKeys.get(event.key);
  const controls = $("#camera-controls");
  if (!direction || !controls || controls.hidden || pending || event.altKey || event.ctrlKey || event.metaKey ||
      event.target.closest?.("input, textarea, select, [contenteditable]")) return;
  event.preventDefault();
  if (!event.repeat) beginCameraPress(direction, controls, event.key);
});
document.addEventListener("keyup", event => {
  if (cameraPress?.id === event.key) {
    event.preventDefault();
    finishCameraPress(event.key, true);
  }
});
document.addEventListener("visibilitychange", () => { if (document.hidden) finishCameraPress(); });
window.addEventListener("blur", () => finishCameraPress());
window.addEventListener("pagehide", () => finishCameraPress());

function renderQuestion() {
  const all = questions();
  const index = state.index;
  const {category, question} = all[index];
  const options = optionsFor(question);
  const title = question.label.replace("[상징색]", colorLabel(state.birth.recommendedColor));
  const last = state.index === all.length - 1;
  const controls = '<div class="choice-list" role="radiogroup" aria-labelledby="question-title">' + options.map(option =>
    '<label class="choice"><input type="radio" name="answer" value="' + escapeHtml(option.value) + '"'
    + (state.answers[question.id] === option.value ? ' checked' : '') + '><span class="radio-dot" aria-hidden="true"></span>'
    + '<span><span class="choice-label">' + escapeHtml(option.label) + '</span>'
    + (option.description ? '<span class="choice-description">' + escapeHtml(option.description) + '</span>' : '')
    + '</span></label>').join("") + '</div>';
  const step = state.index + 2, total = all.length + 1;
  app.innerHTML = frame(category.id, step + " / " + total, step / total,
    '<form id="answer-form" novalidate><h1 id="question-title" class="question">' + escapeHtml(title) + '</h1>'
    + (question.type === "element_object" ? '<p class="note">나의 보완 테마 · ' + escapeHtml(elementName(state.birth.complementElement)) + '</p>' : '')
    + controls + cameraControls() + actions(last ? "내 집 완성하기" : "다음") + '</form>');
  bindCameraControls();
  const form = $("#answer-form");
  const sessionId = state.birth.sessionId;
  const currentAnswers = () => Object.fromEntries(all.slice(0, index + 1)
    .map(({question: item}) => [item.id, state.answers[item.id]]));
  let lastPreview;
  form.addEventListener("click", event => {
    if (event.detail > 0 && event.target.closest(".choice"))
      queueMicrotask(() => {
        if (form.contains(document.activeElement) && document.activeElement.matches("input[type=radio]"))
          document.activeElement.blur();
      });
  });
  form.onchange = () => {
    const value = form.elements.answer.value;
    if (pending || !value) return;
    finishCameraPress();
    state.answers[question.id] = value;
    $("#error").textContent = "";
    const request = sendPreview({sessionId, questionId: question.id, answers: currentAnswers()});
    lastPreview = request;
    request.then(view => {
      if (!form.isConnected || lastPreview !== request) return;
      state.cameraReady = Boolean(view.roof);
      $("#camera-controls").hidden = !state.cameraReady;
    }).catch(error => {
      if (form.isConnected && !pending && lastPreview === request) {
        $("#error").textContent = "미리보기를 반영하지 못했어요. " + error.message;
      }
    });
  };
  $("#back").onclick = () => {
    submit(async () => {
      const previousQuestion = index === 0 ? "Q1" : all[index - 1].question.id;
      const restored = await sendPreview({sessionId, questionId: previousQuestion, restore: true});
      state.cameraReady = Boolean(restored.roof);
      for (const {question: discarded} of all.slice(index)) delete state.answers[discarded.id];
      if (index === 0) go("profile");
      else { state.index = index - 1; go("question"); }
    });
  };
  form.onsubmit = event => {
    event.preventDefault();
    submit(async () => {
      const value = form.elements.answer.value;
      if (!value) throw new Error("보기 하나를 골라 주세요.");
      state.answers[question.id] = value;
      const answers = currentAnswers();
      await previewQueue;
      const progress = await api("/api/progress", {sessionId, questionId: question.id, answers});
      state.cameraReady = Boolean(progress.roof);
      if (last) {
        await sendCamera("show_review");
        state.reviewView = "exterior";
        state.review = progress;
        go("result");
      } else {
        if (question.id === "Q3") await sendCamera("enter_interior");
        state.index++;
        go("question");
      }
    });
  };
}

function renderResult() {
  const result = state.review;
  const summary = questions().map(({question}) => {
    const option = optionsFor(question).find(item => item.value === result[question.field]);
    const label = {roof:"집 외관", base_color:"집의 기본색", style:"실내 분위기", element_object:"보완 소품"}[question.field];
    const value = question.field === "base_color" && option.value === "recommended"
      ? colorLabel(result.resolvedBaseColor) + " (추천색)" : option.label;
    return [label, value];
  });
  app.innerHTML = '<article class="result"><h1 class="result-title">집을 완성했어요</h1>'
    + '<dl class="summary-list">' + rows(summary) + '</dl>'
    + '<div class="camera-views" role="group" aria-label="완성된 집 보기">'
    + [["exterior", "집 외관 보기"], ["interior", "집 내부 보기"]].map(([view, label]) =>
      '<button class="secondary" type="button" data-camera-view="' + view + '" aria-pressed="'
      + (state.reviewView === view) + '">' + label + '</button>').join("") + '</div>'
    + cameraControls()
    + errorRegion
    + '<div class="actions result-actions"><button class="text-btn" type="button" id="back">이전</button>'
    + '<button class="secondary" type="button" id="again">처음부터 다시 하기</button>'
    + '<button class="primary" type="button" id="place-house" disabled>마을에 집 배치하기</button></div></article>';
  bindCameraControls();
  const viewButtons = [...app.querySelectorAll("[data-camera-view]")];
  for (const button of viewButtons) button.onclick = () => submit(async () => {
    const view = button.dataset.cameraView;
    await sendCamera(view);
    state.reviewView = view;
    for (const choice of viewButtons)
      choice.setAttribute("aria-pressed", String(choice.dataset.cameraView === view));
  });
  $("#back").onclick = () => submit(async () => {
    await sendCamera("resume");
    state.review = null;
    state.index = questions().length - 1;
    go("question");
  });
  $("#again").onclick = () => submit(async () => {
    await previewQueue;
    await api("/api/reset", {sessionId: state.birth.sessionId});
    rememberSession(null);
    state.birth = null;
    state.lastBirthInput = null;
    state.review = null;
    state.cameraReady = false;
    state.answers = {};
    state.index = 0;
    state.birthForm = {calendar:"solar",year:"",month:"",day:"",leapMonth:false,time:"",unknown:false};
    go("intro");
  });
}
function render() {
  ({intro:renderIntro,birth:renderBirth,profile:renderProfile,question:renderQuestion,result:renderResult})[state.screen]();
}
async function load() {
  app.setAttribute("aria-busy","true");
  try {
    state.config=await api("/api/config");
    const sessionId = rememberedSession();
    if (sessionId) {
      await api("/api/reset", {sessionId});
      rememberSession(null);
    }
    render();
  } catch(error) {
    app.innerHTML='<p class="error-box" role="alert">'+escapeHtml(error.message)+'</p><button id="retry" class="secondary">다시 불러오기</button>';
    $("#retry").onclick=load;
  } finally { app.setAttribute("aria-busy","false"); }
}
load();
