"use strict";

// Result media is independent of the questionnaire: failures never reset answers.
window.VillageMedia = (() => {
  let active = null;
  const requestStorageKey = sid => "village.media-requests.v1." + sid;
  const busy = job => job && ["queued", "running"].includes(job.status);
  const complete = job => job?.status === "completed" ? job : null;

  function requestId() {
    if (window.crypto?.randomUUID) return window.crypto.randomUUID();
    // crypto.getRandomValues also works on the exhibition's local HTTP network.
    if (window.crypto?.getRandomValues) {
      return Array.from(window.crypto.getRandomValues(new Uint8Array(18)),
        value => value.toString(16).padStart(2, "0")).join("");
    }
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2)
      + "-" + Math.random().toString(36).slice(2);
  }

  function storedRequests(sid) {
    try {
      const data = JSON.parse(sessionStorage.getItem(requestStorageKey(sid)) || "{}");
      return Object.fromEntries(["image", "video"].filter(kind =>
        typeof data[kind] === "string" && /^[A-Za-z0-9_-]{8,128}$/.test(data[kind]))
        .map(kind => [kind, data[kind]]));
    } catch { return {}; }
  }

  function mount(container, sid, imageDescription) {
    unmount();
    if (!container) return;
    const ui = {
      container, sid, alive: true, config: null, media: {}, requests: storedRequests(sid),
      timer: null, controllers: new Set(), sending: null, checking: false,
      pollFailures: 0, error: "", savedImageId: null, savedVideoId: null,
      saveImageIntent: false, imageDownloadNote: "",
      saveVideoSource: null, downloadNote: "",
    };
    active = ui;
    const find = selector => container.querySelector(selector);
    container.innerHTML = `
      <section class="media-studio" aria-labelledby="media-title">
        <div class="media-heading">
          <span class="media-step" aria-hidden="true">01</span>
          <div><h2 id="media-title">상상한 집을 눈앞에</h2>
          <p class="media-description">참고 이미지의 구성과 화풍을 따라, 내가 고른 집의 외관·평면도·실내를 한 장에 담아요.</p></div>
          <span class="media-badge" id="media-provider-label">AI 이미지</span>
        </div>
        <figure class="media-preview" id="media-preview">
          <div class="media-placeholder" id="media-placeholder">
            <svg viewBox="0 0 180 130" width="150" height="108" aria-hidden="true" focusable="false">
              <path d="M27 109h127M46 105V60l43-32 43 32v45M37 64l52-40 52 40M80 106V81h19v25M57 66h15v15H57zM107 66h15v15h-15z" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
              <path d="M146 106V84m0 7c-15-4-12-17-12-17 10 1 13 7 12 17m0-4c12-2 14-14 14-14-10-1-15 5-14 14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
              <circle cx="130" cy="29" r="9" fill="currentColor" opacity=".16"/>
            </svg>
            <p>내가 고른 집이 여기에 나타나요</p>
            <span>사진 저장을 눌러 나만의 집을 만나 보세요.</span>
          </div>
          <img id="media-image" hidden alt="" width="1536" height="1024">
          <figcaption id="media-image-caption" class="media-image-caption" hidden>나의 선택을 담은 집 외관·평면도·실내 이미지</figcaption>
        </figure>
        <div class="media-job-status" id="media-image-status" role="status" aria-live="polite" aria-atomic="true"></div>
        <p id="media-image-error" class="media-error" role="alert" hidden></p>
        <div class="media-buttons">
          <button type="button" class="primary" id="media-create-image" disabled>사진 저장</button>
          <a class="primary media-download" id="media-save-image" hidden download>사진 저장 <span>PNG</span></a>
        </div>
        <p class="media-small" id="media-photo-guide">사진 저장을 누르면 선택한 조건으로 집의 외관·평면도·실내를 그리고 PNG로 저장해요.</p>
        <p class="media-small">이미지를 처음 만들 때 연결한 계정의 API 사용료가 발생할 수 있어요. 완성된 사진을 다시 저장할 때는 AI를 호출하지 않아요.</p>
        <p class="media-small" id="media-image-limit" hidden></p>
        <div class="media-video-section">
          <div class="media-heading">
            <span class="media-step" aria-hidden="true">02</span>
            <div><h3>동영상으로 간직하기</h3>
            <p class="media-description">고정된 구도 안에서 나뭇잎 등 주변 풍경이 자연스럽게 움직이는 8초 MP4 영상으로 저장해요.</p></div>
          </div>
          <video id="media-video" class="media-video" controls playsinline preload="metadata" hidden aria-label="완성된 집의 8초 영상"></video>
          <div class="media-job-status" id="media-video-status" role="status" aria-live="polite" aria-atomic="true"></div>
          <p id="media-video-error" class="media-error" role="alert" hidden></p>
          <div class="media-buttons">
            <button type="button" class="primary" id="media-create-video" disabled>영상 저장</button>
            <a class="primary media-download" id="media-save-video" hidden download><span id="media-save-video-label" class="media-download-label">영상 저장</span><span>MP4</span></a>
          </div>
          <p class="media-small">영상 생성에는 이미지와 별도의 API 사용료가 발생하며 몇 분이 걸릴 수 있어요. 완성된 영상을 다시 저장할 때는 추가로 생성하지 않아요.</p>
        </div>
        <p id="media-connection-error" class="media-error" role="alert" hidden></p>
        <details class="media-help" id="media-help">
          <summary>AI 연결 및 저장 안내</summary>
          <p id="media-config-note">AI 연결 상태를 확인하고 있어요.</p>
          <p>처음 실행한다면 서버 PC에서 <strong id="media-setup-command">setup_gemini.cmd</strong>를 열어 설정한 다음 아래 버튼으로 연결 상태를 다시 확인해 주세요. API 키는 서버 PC에서만 입력해요.</p>
          <p>선택한 집 정보와 마지막에 적은 문장이 AI 이미지 생성에, 완성된 집 사진이 AI 영상 생성에 사용돼요. 생성 시간은 요청량에 따라 달라질 수 있어요.</p>
          <p>만든 파일은 서버 PC의 <strong>outputs</strong> 폴더에도 보관돼요. 휴대폰에서는 저장 버튼을 누른 뒤 브라우저의 다운로드 목록을 확인해 주세요.</p>
          <button type="button" class="text-btn media-refresh" id="media-refresh">연결 상태 확인</button>
        </details>
      </section>`;
    find("#media-image").alt = imageDescription + "의 집 외관·평면도·실내 이미지";

    function rememberRequests() {
      try { sessionStorage.setItem(requestStorageKey(sid), JSON.stringify(ui.requests)); } catch {}
    }

    function assetURL(value) {
      if (typeof value !== "string") return null;
      try {
        const url = new URL(value, window.location.href);
        const prefix = "/api/media/file/" + sid + "/";
        if (url.origin !== window.location.origin || !url.pathname.startsWith(prefix)
            || !/^[A-Za-z0-9_-]+\.(png|mp4)$/.test(url.pathname.slice(prefix.length))) return null;
        return url.pathname + url.search;
      } catch { return null; }
    }

    function text(selector, value) {
      const node = find(selector);
      const next = String(value || "");
      if (node.textContent !== next) node.textContent = next;
    }

    function setError(selector, message) {
      const node = find(selector);
      text(selector, message);
      node.hidden = !message;
    }

    function link(selector, job) {
      const node = find(selector);
      const href = assetURL(job?.downloadUrl);
      node.hidden = !href;
      if (href) {
        node.href = href;
        node.download = href.split("?")[0].split("/").pop();
      } else node.removeAttribute("href");
    }

    function paint() {
      if (!ui.alive) return;
      const media = ui.media;
      const image = complete(media.savedImage) || complete(media.image);
      const videoCandidate = complete(media.savedVideo) || complete(media.video);
      const video = videoCandidate && image && (!videoCandidate.sourceImageId || videoCandidate.sourceImageId === image.id)
        ? videoCandidate : null;
      const makingImage = busy(media.image) || ui.sending === "image";
      const makingVideo = busy(media.video) || ui.sending === "video";
      const imageURL = assetURL(image?.url);
      const videoURL = assetURL(video?.url);
      const imageDownloadURL = assetURL(image?.downloadUrl);
      const videoDownloadURL = assetURL(video?.downloadUrl);
      const imageElement = find("#media-image");
      imageElement.hidden = !imageURL;
      find("#media-placeholder").hidden = Boolean(imageURL);
      find("#media-image-caption").hidden = !imageURL;
      if (imageURL && ui.savedImageId !== image.id) {
        ui.saveVideoSource = null;
        ui.downloadNote = "";
        imageElement.src = imageURL;
        ui.savedImageId = image.id;
      }
      find("#media-preview").classList.toggle("is-generating", Boolean(makingImage));
      find("#media-preview").setAttribute("aria-busy", String(Boolean(makingImage)));
      const videoElement = find("#media-video");
      videoElement.hidden = !videoURL;
      if (videoURL && ui.savedVideoId !== video.id) {
        videoElement.src = videoURL;
        ui.savedVideoId = video.id;
      } else if (!videoURL && ui.savedVideoId !== null) {
        videoElement.pause();
        videoElement.removeAttribute("src");
        videoElement.load();
        ui.savedVideoId = null;
      }
      link("#media-save-image", image);
      link("#media-save-video", video);
      if (ui.sending !== "image" && media.image?.status === "failed") ui.saveImageIntent = false;
      if (ui.sending !== "video" && media.video?.status === "failed") ui.saveVideoSource = null;
      // Only an explicit save action in this mounted view may auto-download.
      // Refreshing or restoring an existing result only exposes the save link.
      if (imageDownloadURL && ui.saveImageIntent && !makingImage && complete(media.image)?.id === image.id) {
        ui.saveImageIntent = false;
        ui.imageDownloadNote = "사진이 완성됐어요. 다운로드가 시작되지 않았다면 ‘사진 저장’을 다시 눌러 주세요.";
        try { find("#media-save-image").click(); }
        catch { /* The completed link remains available for a direct user click. */ }
      }
      if (videoDownloadURL && ui.saveVideoSource === image?.id) {
        ui.saveVideoSource = null;
        ui.downloadNote = "영상이 완성됐어요. 다운로드가 시작되지 않았다면 ‘영상 저장’을 다시 눌러 주세요.";
        try { find("#media-save-video").click(); }
        catch { /* The completed link remains available for a direct user click. */ }
      }
      text("#media-save-video-label", "영상 저장");

      const imageButton = find("#media-create-image");
      const videoButton = find("#media-create-video");
      const remaining = Number.isInteger(media.imageRemaining) ? media.imageRemaining : null;
      const limitReached = remaining === 0 && !ui.requests.image;
      imageButton.disabled = !ui.config?.imageReady || limitReached || Boolean(makingImage || ui.sending || ui.checking);
      imageButton.hidden = Boolean(imageDownloadURL);
      videoButton.disabled = !ui.config?.videoReady || !imageURL
        || Boolean(makingImage || makingVideo || ui.sending || ui.checking);
      videoButton.hidden = Boolean(videoDownloadURL);
      imageButton.textContent = makingImage ? "사진 저장 준비 중…" : "사진 저장";
      videoButton.textContent = makingVideo ? "영상 저장 준비 중…" : "영상 저장";
      find("#media-photo-guide").hidden = Boolean(imageURL);

      let imageStatus = media.image?.message || "";
      if (ui.sending === "image") imageStatus = "집의 외관·평면도·실내를 한 장으로 만들고, 완성되면 PNG로 다운로드해요.";
      else if (image && ui.imageDownloadNote) imageStatus = ui.imageDownloadNote;
      else if (ui.requests.image && !makingImage && !imageDownloadURL) imageStatus = "이전 요청이 접수됐을 수 있어요. ‘사진 저장’을 다시 누르면 같은 요청의 상태를 확인해요.";
      else if (ui.config && !ui.config.imageReady && !makingImage && !imageURL) imageStatus = ui.config.imageMessage || "AI 연결 설정이 필요해요. 아래 안내를 확인해 주세요.";
      else if (!media.image && ui.config?.imageReady && !imageURL) imageStatus = "준비됐어요. 사진 저장을 눌러 주세요.";
      else if (!ui.config) imageStatus = "AI 연결 상태를 확인하고 있어요.";
      text("#media-image-status", imageStatus);
      text("#media-image-limit", remaining === null ? "" : remaining === 0
        ? "이 집의 이미지 생성 횟수를 모두 사용했어요. 만든 이미지와 영상은 계속 저장할 수 있어요."
        : "이 집의 남은 이미지 생성: " + remaining + "회");
      find("#media-image-limit").hidden = remaining === null || Boolean(imageURL);
      find("#media-image-status").classList.toggle("is-busy", Boolean(makingImage));
      let videoStatus = media.video?.message || "";
      if (ui.sending === "video") videoStatus = "주변 풍경에 작은 움직임을 더한 AI 영상을 만들고 있어요. 몇 분이 걸릴 수 있어요.";
      else if (ui.requests.video && !makingVideo && !videoDownloadURL) videoStatus = "‘영상 저장’을 다시 누르면 같은 요청의 상태를 확인해요.";
      else if (video && ui.downloadNote) videoStatus = ui.downloadNote;
      else if (ui.config && !ui.config.videoReady && !videoDownloadURL) videoStatus = ui.config.videoMessage || "서버 PC에서 Gemini 연결과 영상 저장 도구를 확인해 주세요.";
      else if (!image && !videoStatus) videoStatus = "사진 저장으로 집 이미지를 만든 뒤 영상을 저장할 수 있어요.";
      text("#media-video-status", videoStatus);
      find("#media-video-status").classList.toggle("is-busy", Boolean(makingVideo));
      setError("#media-image-error", media.image?.status === "failed" ? media.image.error || media.image.message : "");
      setError("#media-video-error", media.video?.status === "failed" ? media.video.error || media.video.message : "");
      setError("#media-connection-error", ui.error);
      const notes = ui.config ? [ui.config.imageMessage, ui.config.videoMessage].filter(Boolean).join(" ")
        : "연결 상태를 아직 확인하지 못했어요.";
      text("#media-config-note", notes);
      text("#media-setup-command", ui.config?.setupCommand === "setup_ai.cmd" ? "setup_ai.cmd" : "setup_gemini.cmd");
      text("#media-provider-label", ui.config?.imageProviderLabel || "AI 이미지");
      const refresh = find("#media-refresh");
      refresh.disabled = ui.checking || Boolean(ui.sending);
      refresh.textContent = ui.checking ? "상태 확인 중…" : ui.error ? "상태 다시 확인" : "연결 상태 확인";
    }

    async function api(path, body) {
      const controller = new AbortController();
      ui.controllers.add(controller);
      const timeout = window.setTimeout(() => controller.abort(), 20000);
      try {
        let response;
        try {
          response = await fetch(path, {
            cache: "no-store", signal: controller.signal,
            ...(body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}),
          });
        } catch {
          throw new Error("서버 연결이 잠시 끊겼어요. 같은 Wi-Fi와 서버 실행 상태를 확인한 뒤 상태를 다시 확인해 주세요.");
        }
        let data;
        try { data = await response.json(); }
        catch { throw new Error("서버 응답을 읽지 못했어요. 상태를 다시 확인해 주세요."); }
        if (!response.ok) {
          const error = new Error(data.error || "요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.");
          error.definitive = response.status < 500;
          throw error;
        }
        return data;
      } finally {
        window.clearTimeout(timeout);
        ui.controllers.delete(controller);
      }
    }

    function schedule(delay = 1500) {
      window.clearTimeout(ui.timer);
      if (ui.alive && (busy(ui.media.image) || busy(ui.media.video)) && ui.pollFailures < 3) {
        ui.timer = window.setTimeout(() => refresh(false), delay);
      }
    }

    async function refresh(checkConfiguration = true) {
      if (!ui.alive || ui.checking || ui.sending) return;
      window.clearTimeout(ui.timer);
      ui.checking = true;
      paint();
      try {
        const jobs = [api("/api/media?sessionId=" + encodeURIComponent(sid))];
        if (checkConfiguration || !ui.config) jobs.push(api("/api/media/config"));
        const results = await Promise.allSettled(jobs);
        if (!ui.alive) return;
        if (results[0].status === "fulfilled") ui.media = results[0].value;
        if (results[1]?.status === "fulfilled") ui.config = results[1].value;
        const failed = results.find(result => result.status === "rejected");
        if (failed) throw failed.reason;
        ui.error = "";
        ui.pollFailures = 0;
        if (checkConfiguration && ui.config && !ui.config.imageReady) find("#media-help").open = true;
      } catch (error) {
        if (!ui.alive) return;
        ui.saveImageIntent = false;
        ui.pollFailures += 1;
        ui.error = error.message;
        if (ui.pollFailures >= 3) ui.error += " 자동 확인을 잠시 멈췄어요. ‘상태 다시 확인’을 눌러 이어갈 수 있어요.";
      } finally {
        ui.checking = false;
        if (ui.alive) {
          paint();
          schedule(ui.pollFailures ? Math.min(1500 * 2 ** ui.pollFailures, 6000) : 1500);
        }
      }
    }

    async function generate(kind) {
      if (!ui.alive || ui.sending || ui.checking) return;
      // Ambiguous network failures reuse the same ID, including after refresh.
      // Never silently issue a second paid image request.
      const id = ui.requests[kind] || requestId();
      ui.requests[kind] = id;
      rememberRequests();
      ui.sending = kind;
      ui.error = "";
      if (kind === "image") {
        ui.saveVideoSource = null;
        ui.downloadNote = "";
      }
      window.clearTimeout(ui.timer);
      paint();
      try {
        const result = await api("/api/media/" + kind, {sessionId: sid, requestId: id});
        if (!ui.alive) return;
        ui.media = result;
        delete ui.requests[kind];
        rememberRequests();
        ui.pollFailures = 0;
      } catch (error) {
        if (!ui.alive) return;
        // Keep the request identity for an explicit retry, but do not download
        // later merely because a failed save attempt is subsequently restored.
        if (kind === "image") ui.saveImageIntent = false;
        if (error.definitive) {
          delete ui.requests[kind];
          rememberRequests();
          if (kind === "video") ui.saveVideoSource = null;
        }
        ui.error = error.message;
      } finally {
        ui.sending = null;
        if (ui.alive) { paint(); schedule(); }
      }
    }

    find("#media-create-image").onclick = () => {
      if (!ui.alive || ui.sending || ui.checking || find("#media-create-image").disabled) return;
      ui.saveImageIntent = true;
      ui.imageDownloadNote = "";
      return generate("image");
    };
    find("#media-create-video").onclick = () => {
      if (!ui.alive || ui.sending || ui.checking || find("#media-create-video").disabled) return;
      const image = complete(ui.media.savedImage) || complete(ui.media.image);
      ui.saveVideoSource = image?.id || null;
      ui.downloadNote = "";
      return generate("video");
    };
    find("#media-refresh").onclick = () => { ui.pollFailures = 0; refresh(true); };
    refresh(true);
  }

  function unmount() {
    if (!active) return;
    active.alive = false;
    active.saveImageIntent = false;
    active.saveVideoSource = null;
    window.clearTimeout(active.timer);
    active.controllers.forEach(controller => controller.abort());
    const video = active.container.querySelector("video");
    if (video) video.pause();
    active = null;
  }

  function forget(sid) {
    unmount();
    try { sessionStorage.removeItem(requestStorageKey(sid)); } catch {}
  }

  return {mount, unmount, forget};
})();
