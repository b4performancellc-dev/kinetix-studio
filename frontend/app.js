/* Kinetix Studio — Client Application Logic */

const state = {
  system: null,
  projects: [],
  projectId: null,
  elements: [],
  clips: [],
  timeline: [],
  activeClipId: null,
  mode: "t2v",
  boundElementIds: new Set(),
  startFramePath: "",
  endFramePath: "",
  camera: { preset: "dolly_in", pan: 0, tilt: 0, zoom: 0.35, roll: 0 },
  pollTimer: null,
  sequenceTimer: null,
};

const CAMERA_PRESETS = {
  dolly_in: { pan: 0, tilt: 0, zoom: 0.45, roll: 0 },
  dolly_out: { pan: 0, tilt: 0, zoom: -0.45, roll: 0 },
  pan_right: { pan: 0.65, tilt: 0, zoom: 0.1, roll: 0 },
  pan_left: { pan: -0.65, tilt: 0, zoom: 0.1, roll: 0 },
  crane_up: { pan: 0, tilt: 0.65, zoom: -0.15, roll: 0 },
  orbit: { pan: 0.5, tilt: 0.1, zoom: 0.25, roll: 0.15 },
  handheld: { pan: 0.2, tilt: -0.1, zoom: 0.15, roll: 0.25 },
  static: { pan: 0, tilt: 0, zoom: 0, roll: 0 },
};

const STARTER_PROMPTS = [
  {
    prompt: "Rain-soaked Neo-Tokyo alley at dusk, wet asphalt reflecting warm amber lanterns and holographic signs, lone silhouetted filmmaker walking toward camera, 35mm anamorphic lens, shallow depth of field",
    aspect: "16:9",
    preset: "dolly_in",
  },
  {
    prompt: "Lone traveler in a weathered cloak crossing vast golden desert dunes at sunset, wind-blown sand catching warm rim light, sweeping epic cinema composition, 2.39:1 anamorphic",
    aspect: "2.39:1",
    preset: "pan_right",
  },
  {
    prompt: "Misty emerald mountain ridge emerging through low silver clouds at dawn, shafts of golden morning light breaking across pine valleys, smooth aerial cinema motion",
    aspect: "16:9",
    preset: "crane_up",
  },
];

const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || msg;
    } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

function toast(message, isError = false) {
  const el = document.createElement("div");
  el.className = `toast${isError ? " error" : ""}`;
  el.textContent = message;
  $("toast-root").appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

function formatTimecode(seconds) {
  const s = Math.max(0, Number(seconds) || 0);
  const mins = Math.floor(s / 60);
  const secs = Math.floor(s % 60);
  const frames = Math.floor((s % 1) * 24);
  return `00:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}:${String(frames).padStart(2, "0")}`;
}

/* ---------------- Initialization ---------------- */

async function init() {
  bindUI();
  try {
    state.system = await api("/api/system");
    renderHardwareStatus();
    renderEngineOptions();

    state.projects = await api("/api/projects");
    renderProjectsSelect();
    if (state.projects.length > 0) {
      await selectProject(state.projects[0].id);
    }
  } catch (err) {
    toast(`Failed to connect to local studio backend: ${err.message}`, true);
  }
}

function renderHardwareStatus() {
  const sys = state.system;
  if (!sys) return;
  const parts = [];
  if (sys.is_apple_silicon) {
    parts.push(`Apple Silicon${sys.ram_gb ? ` (${sys.ram_gb}GB)` : ""}`);
  } else {
    parts.push(`${sys.os} (${sys.arch})`);
  }
  if (sys.mps_available && sys.diffusers_installed) {
    parts.push("MPS AI Ready");
  } else if (sys.comfyui_online) {
    parts.push("ComfyUI Connected");
  } else {
    parts.push("Preview Engine Active");
  }
  $("hw-status-text").textContent = parts.join(" • ");
}

function renderEngineOptions() {
  const sel = $("engine-select");
  sel.innerHTML = "";
  for (const eng of state.system.engines) {
    const opt = document.createElement("option");
    opt.value = eng.id;
    opt.dataset.modelId = eng.model_id;
    opt.textContent = `${eng.name}${eng.ready ? "" : " (Run Mac Setup)"}`;
    sel.appendChild(opt);
  }
  // Pick first ready AI engine or preview
  const preferred =
    state.system.engines.find((e) => e.ready && e.id !== "preview") ||
    state.system.engines[0];
  if (preferred) {
    sel.value = preferred.id;
  }
  updateEngineNote();
}

function updateEngineNote() {
  const id = $("engine-select").value;
  const eng = (state.system?.engines || []).find((e) => e.id === id);
  if (!eng) return;
  $("engine-note").textContent = `${eng.cost} — ${eng.vram_note}`;
}

function renderProjectsSelect() {
  const sel = $("project-select");
  sel.innerHTML = "";
  for (const p of state.projects) {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = p.name;
    sel.appendChild(opt);
  }
  if (state.projectId) sel.value = state.projectId;
}

async function selectProject(projectId) {
  state.projectId = projectId;
  $("project-select").value = projectId;
  state.boundElementIds.clear();
  state.activeClipId = null;
  await refreshProjectData();
}

async function refreshProjectData() {
  if (!state.projectId) return;
  const [elements, clips, timeline] = await Promise.all([
    api(`/api/projects/${state.projectId}/elements`),
    api(`/api/projects/${state.projectId}/clips`),
    api(`/api/projects/${state.projectId}/timeline`),
  ]);
  state.elements = elements;
  state.clips = clips;
  state.timeline = timeline;

  renderElements();
  renderClips();
  renderTimeline();

  if (!state.activeClipId && state.clips.length > 0) {
    const firstReady = state.clips.find((c) => c.status === "completed") || state.clips[0];
    loadClipIntoMonitor(firstReady);
  } else if (state.activeClipId) {
    const current = state.clips.find((c) => c.id === state.activeClipId);
    if (current) loadClipIntoMonitor(current);
  } else {
    clearMonitor();
  }
}

/* ---------------- Elements (@Consistency) ---------------- */

function renderElements() {
  $("elements-count").textContent = String(state.elements.length);

  // Prompt chips
  const chips = $("prompt-element-chips");
  chips.innerHTML = "";
  if (state.elements.length === 0) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "el-chip";
    btn.textContent = "+ Add @Element";
    btn.onclick = () => $("dialog-element").showModal();
    chips.appendChild(btn);
  } else {
    for (const el of state.elements) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = `el-chip${state.boundElementIds.has(el.id) ? " active" : ""}`;
      chip.textContent = `@${el.handle}`;
      chip.title = `${el.name} (${el.category}): ${el.description}`;
      chip.onclick = () => toggleBindElement(el);
      chips.appendChild(chip);
    }
  }

  // Right bin list
  const list = $("elements-list");
  list.innerHTML = "";
  for (const el of state.elements) {
    const card = document.createElement("div");
    card.className = "element-card";

    if (el.image_path) {
      const img = document.createElement("img");
      img.className = "element-avatar";
      img.src = `/media/${el.image_path}`;
      img.alt = el.name;
      card.appendChild(img);
    } else {
      const avatar = document.createElement("div");
      avatar.className = "element-avatar";
      avatar.textContent = el.name.slice(0, 2).toUpperCase();
      card.appendChild(avatar);
    }

    const meta = document.createElement("div");
    meta.className = "element-meta";
    meta.innerHTML = `
      <div class="element-handle">@${escapeHtml(el.handle)} • ${escapeHtml(el.category)}</div>
      <div class="element-name">${escapeHtml(el.name)}</div>
      <div class="element-desc">${escapeHtml(el.description)}</div>
    `;
    card.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "shot-btns";
    const useBtn = document.createElement("button");
    useBtn.className = "mini-btn";
    useBtn.textContent = "Bind";
    useBtn.onclick = () => toggleBindElement(el);
    const delBtn = document.createElement("button");
    delBtn.className = "mini-btn";
    delBtn.textContent = "×";
    delBtn.title = "Delete element";
    delBtn.onclick = async () => {
      await api(`/api/elements/${el.id}`, { method: "DELETE" });
      state.boundElementIds.delete(el.id);
      await refreshProjectData();
    };
    actions.append(useBtn, delBtn);
    card.appendChild(actions);

    list.appendChild(card);
  }
}

function toggleBindElement(el) {
  const input = $("prompt-input");
  const token = `@${el.handle}`;
  if (state.boundElementIds.has(el.id)) {
    state.boundElementIds.delete(el.id);
  } else {
    state.boundElementIds.add(el.id);
    if (!input.value.includes(token)) {
      input.value = input.value.trim() ? `${input.value.trim()} ${token}` : `${token} `;
      input.focus();
    }
  }
  renderElements();
}

/* ---------------- Clips & Cinema Monitor ---------------- */

function renderClips() {
  $("clips-count").textContent = String(state.clips.length);
  const list = $("clips-list");
  list.innerHTML = "";
  if (state.clips.length === 0) {
    list.innerHTML = `<p class="helper-text">No clips generated yet. Write a prompt on the left and click Generate Shot.</p>`;
    return;
  }

  for (const clip of state.clips) {
    const card = document.createElement("div");
    card.className = `clip-card${clip.id === state.activeClipId ? " active" : ""}`;
    card.onclick = () => loadClipIntoMonitor(clip);

    const thumbWrap = document.createElement("div");
    thumbWrap.className = "clip-thumb-wrap";
    if (clip.thumbnail_path) {
      const img = document.createElement("img");
      img.className = "clip-thumb";
      img.src = `/media/${clip.thumbnail_path}`;
      img.alt = clip.title;
      thumbWrap.appendChild(img);
    } else {
      thumbWrap.innerHTML = `<span class="mono muted-text">${clip.status === "failed" ? "FAILED" : `${clip.progress}%`}</span>`;
    }
    const badge = document.createElement("span");
    badge.className = "clip-badge";
    badge.textContent = `${clip.duration}s • ${clip.aspect_ratio}`;
    thumbWrap.appendChild(badge);
    card.appendChild(thumbWrap);

    const info = document.createElement("div");
    info.className = "clip-info";
    const title = document.createElement("div");
    title.className = "clip-title";
    title.textContent = clip.title;
    info.appendChild(title);

    const row = document.createElement("div");
    row.className = "clip-actions";
    const st = document.createElement("span");
    st.className = `clip-status${clip.status === "failed" ? " failed" : ""}`;
    st.textContent = clip.status === "completed" ? clip.engine : (clip.status_message || clip.status);
    row.appendChild(st);

    const btns = document.createElement("div");
    btns.className = "shot-btns";
    if (clip.status === "completed") {
      const addBtn = document.createElement("button");
      addBtn.className = "mini-btn";
      addBtn.textContent = "+ Timeline";
      addBtn.onclick = async (e) => {
        e.stopPropagation();
        await addClipToTimeline(clip.id);
      };
      btns.appendChild(addBtn);
    }
    const delBtn = document.createElement("button");
    delBtn.className = "mini-btn";
    delBtn.textContent = "×";
    delBtn.title = "Delete clip";
    delBtn.onclick = async (e) => {
      e.stopPropagation();
      await api(`/api/clips/${clip.id}`, { method: "DELETE" });
      if (state.activeClipId === clip.id) state.activeClipId = null;
      await refreshProjectData();
    };
    btns.appendChild(delBtn);
    row.appendChild(btns);
    info.appendChild(row);
    card.appendChild(info);

    list.appendChild(card);
  }
}

function clearMonitor() {
  $("monitor-title").textContent = "No clip loaded";
  $("monitor-meta").textContent = "16:9 • 24 FPS";
  $("monitor-timecode").textContent = "00:00:00:00";
  $("stage-video").hidden = true;
  $("stage-webp").hidden = true;
  $("stage-progress").hidden = true;
  $("stage-empty").hidden = false;
  $("btn-add-to-timeline").disabled = true;
  $("btn-download-clip").classList.add("disabled-link");
}

function loadClipIntoMonitor(clip) {
  state.activeClipId = clip.id;
  $("monitor-title").textContent = clip.title;
  $("monitor-meta").textContent = `${clip.aspect_ratio} • ${clip.resolution} • ${clip.duration}s • ${clip.engine}`;
  $("monitor-timecode").textContent = formatTimecode(clip.duration);

  const video = $("stage-video");
  const webp = $("stage-webp");
  const empty = $("stage-empty");
  const prog = $("stage-progress");

  empty.hidden = true;

  if (clip.status === "queued" || clip.status === "running") {
    video.hidden = true;
    webp.hidden = true;
    prog.hidden = false;
    $("progress-status").textContent = clip.status_message || "Generating…";
    $("progress-pct").textContent = `${clip.progress || 0}%`;
    $("progress-fill").style.width = `${clip.progress || 5}%`;
    $("btn-add-to-timeline").disabled = true;
    $("btn-download-clip").classList.add("disabled-link");
    return;
  }

  prog.hidden = true;

  if (clip.status === "failed") {
    video.hidden = true;
    webp.hidden = true;
    empty.hidden = false;
    toast(clip.error || "Clip generation failed", true);
    $("btn-add-to-timeline").disabled = true;
    return;
  }

  const mediaUrl = `/media/${clip.output_path}`;
  if (clip.output_type === "mp4") {
    webp.hidden = true;
    video.hidden = false;
    if (video.getAttribute("src") !== mediaUrl) {
      video.src = mediaUrl;
      video.play().catch(() => {});
    }
  } else {
    video.pause();
    video.hidden = true;
    webp.hidden = false;
    webp.src = mediaUrl;
  }

  $("btn-add-to-timeline").disabled = false;
  const dl = $("btn-download-clip");
  dl.href = mediaUrl;
  dl.download = `${clip.id}.${clip.output_type}`;
  dl.classList.remove("disabled-link");

  // Highlight active card
  document.querySelectorAll(".clip-card").forEach((c) => c.classList.remove("active"));
  renderClips();
}

/* ---------------- Multi-Shot Storyboard Timeline ---------------- */

function renderTimeline() {
  const track = $("timeline-track");
  const totalSec = state.timeline.reduce((acc, s) => acc + (Number(s.trim_duration) || 5), 0);
  $("timeline-summary").textContent = `${state.timeline.length} shot${state.timeline.length === 1 ? "" : "s"} • ${totalSec.toFixed(1)}s`;

  track.innerHTML = "";
  if (state.timeline.length === 0) {
    track.innerHTML = `<div class="timeline-empty">Generate a clip and click <strong>+ Add to Timeline</strong> to assemble your multi-shot film.</div>`;
    return;
  }

  state.timeline.forEach((shot, idx) => {
    const card = document.createElement("div");
    card.className = "shot-card";
    card.dataset.shotId = shot.id;
    card.draggable = true;
    card.addEventListener("dragstart", (e) => {
      card.classList.add("dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", String(idx));
    });
    card.addEventListener("dragend", () => {
      card.classList.remove("dragging");
      document.querySelectorAll(".shot-card").forEach((c) => c.classList.remove("drag-over"));
    });
    card.addEventListener("dragover", (e) => {
      e.preventDefault();
      card.classList.add("drag-over");
    });
    card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
    card.addEventListener("drop", (e) => {
      e.preventDefault();
      card.classList.remove("drag-over");
      const fromIdx = Number(e.dataTransfer.getData("text/plain"));
      if (!Number.isNaN(fromIdx) && fromIdx !== idx) {
        moveShot(fromIdx, idx);
      }
    });

    const top = document.createElement("div");
    top.className = "shot-top";
    const thumb = document.createElement("img");
    thumb.className = "shot-thumb";
    thumb.src = shot.thumbnail_path ? `/media/${shot.thumbnail_path}` : "";
    thumb.alt = shot.title;
    thumb.onclick = () => {
      const clip = state.clips.find((c) => c.id === shot.clip_id);
      if (clip) loadClipIntoMonitor(clip);
    };

    const meta = document.createElement("div");
    meta.className = "shot-meta";
    meta.innerHTML = `
      <div class="shot-num">SHOT ${String(idx + 1).padStart(2, "0")} • ${shot.trim_duration}s</div>
      <div class="shot-title">${escapeHtml(shot.title)}</div>
    `;
    top.append(thumb, meta);
    card.appendChild(top);

    const bottom = document.createElement("div");
    bottom.className = "shot-bottom";

    const trans = document.createElement("select");
    trans.className = "shot-select";
    trans.title = "Transition to next shot";
    for (const [val, label] of [["cut", "Cut"], ["crossfade", "Crossfade"], ["fade_black", "Fade Black"]]) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      if (shot.transition === val) opt.selected = true;
      trans.appendChild(opt);
    }
    trans.onchange = async () => {
      await api(`/api/timeline/${shot.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ transition: trans.value }),
      });
    };

    const btns = document.createElement("div");
    btns.className = "shot-btns";

    const leftBtn = document.createElement("button");
    leftBtn.className = "mini-btn";
    leftBtn.textContent = "←";
    leftBtn.disabled = idx === 0;
    leftBtn.onclick = () => moveShot(idx, idx - 1);

    const rightBtn = document.createElement("button");
    rightBtn.className = "mini-btn";
    rightBtn.textContent = "→";
    rightBtn.disabled = idx === state.timeline.length - 1;
    rightBtn.onclick = () => moveShot(idx, idx + 1);

    const delBtn = document.createElement("button");
    delBtn.className = "mini-btn";
    delBtn.textContent = "×";
    delBtn.onclick = async () => {
      await api(`/api/timeline/${shot.id}`, { method: "DELETE" });
      await refreshProjectData();
    };

    btns.append(leftBtn, rightBtn, delBtn);
    bottom.append(trans, btns);
    card.appendChild(bottom);

    track.appendChild(card);
  });
}

async function addClipToTimeline(clipId) {
  await api(`/api/projects/${state.projectId}/timeline`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ clip_id: clipId, transition: "cut" }),
  });
  await refreshProjectData();
  toast("Added shot to storyboard timeline");
}

async function moveShot(fromIdx, toIdx) {
  const ids = state.timeline.map((s) => s.id);
  const [moved] = ids.splice(fromIdx, 1);
  ids.splice(toIdx, 0, moved);
  await api(`/api/projects/${state.projectId}/timeline/reorder`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ shot_ids: ids }),
  });
  await refreshProjectData();
}

function playSequence() {
  if (state.timeline.length === 0) {
    toast("Add at least one shot to the timeline first", true);
    return;
  }
  clearTimeout(state.sequenceTimer);
  const badge = $("sequence-indicator");
  badge.hidden = false;

  let idx = 0;
  const playNext = () => {
    document.querySelectorAll(".shot-card").forEach((c) => c.classList.remove("playing"));
    if (idx >= state.timeline.length) {
      badge.hidden = true;
      return;
    }
    const shot = state.timeline[idx];
    const card = document.querySelector(`.shot-card[data-shot-id="${shot.id}"]`);
    if (card) card.classList.add("playing");
    const clip = state.clips.find((c) => c.id === shot.clip_id);
    if (clip) loadClipIntoMonitor(clip);

    const ms = Math.max(1500, (Number(shot.trim_duration) || 3) * 1000);
    idx += 1;
    state.sequenceTimer = setTimeout(playNext, ms);
  };
  playNext();
}

async function handleExportFilm() {
  if (state.timeline.length === 0) {
    toast("Add shots to the storyboard timeline before exporting", true);
    return;
  }
  const dlg = $("dialog-export");
  const body = $("export-result-body");
  const link = $("export-download-link");
  body.innerHTML = `<p>Stitching ${state.timeline.length} storyboard shots locally ($0)…</p>`;
  link.hidden = true;
  dlg.showModal();

  try {
    const res = await api(`/api/projects/${state.projectId}/export`, { method: "POST" });
    body.innerHTML = `
      <p>Your multi-shot reel is ready (<strong>${res.format.toUpperCase()}</strong>).</p>
      <p class="muted-text mono">${escapeHtml(res.export_path)}</p>
    `;
    link.href = res.url;
    link.download = `kinetix_film.${res.format}`;
    link.hidden = false;
  } catch (err) {
    body.innerHTML = `<p style="color: var(--danger)">${escapeHtml(err.message)}</p>`;
  }
}

/* ---------------- Generation Flow ---------------- */

async function handleGenerate() {
  const prompt = $("prompt-input").value.trim();
  if (!prompt) {
    toast("Enter a prompt to generate a shot", true);
    $("prompt-input").focus();
    return;
  }

  const engSelect = $("engine-select");
  const selectedOpt = engSelect.options[engSelect.selectedIndex];
  const payload = {
    mode: state.mode,
    prompt,
    negative_prompt: $("negative-prompt").value.trim(),
    engine: engSelect.value,
    model_id: selectedOpt?.dataset.modelId || "preview-cinema",
    aspect_ratio: $("aspect-select").value,
    resolution: $("resolution-select").value,
    duration: Number($("duration-select").value),
    fps: 24,
    seed: Number($("seed-input").value) || 42,
    camera: { ...state.camera },
    element_ids: Array.from(state.boundElementIds),
    start_frame_path: state.startFramePath,
    end_frame_path: state.endFramePath,
  };

  $("btn-generate").disabled = true;
  try {
    const clip = await api(`/api/projects/${state.projectId}/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.activeClipId = clip.id;
    await refreshProjectData();
    pollClip(clip.id);
  } catch (err) {
    toast(err.message, true);
  } finally {
    $("btn-generate").disabled = false;
  }
}

function pollClip(clipId) {
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const clip = await api(`/api/clips/${clipId}`);
      if (state.activeClipId === clipId) {
        loadClipIntoMonitor(clip);
      }
      if (clip.status === "completed" || clip.status === "failed") {
        clearInterval(state.pollTimer);
        await refreshProjectData();
        if (clip.status === "completed") {
          toast("Shot ready in cinema monitor");
        }
      }
    } catch (_) {
      clearInterval(state.pollTimer);
    }
  }, 550);
}

/* ---------------- Keyframe Uploads ---------------- */

async function uploadKeyframeFile(file, slot) {
  const fd = new FormData();
  fd.append("file", file);
  try {
    const res = await api(`/api/projects/${state.projectId}/uploads`, {
      method: "POST",
      body: fd,
    });
    if (slot === "start") {
      state.startFramePath = res.path;
      $("start-frame-preview").src = res.url;
      $("start-frame-preview").hidden = false;
      $("start-frame-placeholder").hidden = true;
      $("clear-start-frame").hidden = false;
    } else {
      state.endFramePath = res.path;
      $("end-frame-preview").src = res.url;
      $("end-frame-preview").hidden = false;
      $("end-frame-placeholder").hidden = true;
      $("clear-end-frame").hidden = false;
    }
    toast(`Uploaded ${slot} keyframe`);
  } catch (err) {
    toast(`Upload failed: ${err.message}`, true);
  }
}

/* ---------------- UI Event Wiring ---------------- */

function bindUI() {
  // Project switcher
  $("project-select").onchange = (e) => selectProject(e.target.value);
  $("btn-new-project").onclick = () => $("dialog-project").showModal();
  $("form-project").onsubmit = async (e) => {
    e.preventDefault();
    const name = $("proj-name").value.trim();
    if (!name) return;
    const created = await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description: $("proj-desc").value.trim() }),
    });
    $("proj-name").value = "";
    $("proj-desc").value = "";
    $("dialog-project").close();
    state.projects = await api("/api/projects");
    renderProjectsSelect();
    await selectProject(created.id);
    toast(`Created project "${created.name}"`);
  };

  // Mode tabs
  document.querySelectorAll(".mode-tab").forEach((tab) => {
    tab.onclick = () => {
      document.querySelectorAll(".mode-tab").forEach((t) => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");
      state.mode = tab.dataset.mode;
    };
  });

  // Right bin tabs
  document.querySelectorAll(".bin-tab").forEach((tab) => {
    tab.onclick = () => {
      document.querySelectorAll(".bin-tab").forEach((t) => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");
      const bin = tab.dataset.bin;
      $("bin-clips").hidden = bin !== "clips";
      $("bin-elements").hidden = bin !== "elements";
    };
  });

  // Starter cards & inspire button
  const applyStarter = (idx) => {
    const s = STARTER_PROMPTS[idx % STARTER_PROMPTS.length];
    $("prompt-input").value = s.prompt;
    $("aspect-select").value = s.aspect;
    applyCameraPreset(s.preset);
  };
  document.querySelectorAll(".starter-card").forEach((btn) => {
    btn.onclick = () => applyStarter(Number(btn.dataset.starter));
  });
  let starterCursor = 0;
  $("btn-sample-prompt").onclick = () => {
    applyStarter(starterCursor++);
  };

  // Seed randomizer
  $("btn-random-seed").onclick = () => {
    $("seed-input").value = String(Math.floor(Math.random() * 999999));
  };

  // Keyframe dropzones
  const setupZone = (zoneId, inputId, clearId, slot) => {
    const zone = $(zoneId);
    const input = $(inputId);
    zone.onclick = (e) => {
      if (e.target.id === clearId) return;
      input.click();
    };
    input.onchange = () => {
      if (input.files?.[0]) uploadKeyframeFile(input.files[0], slot);
    };
    $(clearId).onclick = (e) => {
      e.stopPropagation();
      if (slot === "start") {
        state.startFramePath = "";
        $("start-frame-preview").hidden = true;
        $("start-frame-placeholder").hidden = false;
        $("clear-start-frame").hidden = true;
      } else {
        state.endFramePath = "";
        $("end-frame-preview").hidden = true;
        $("end-frame-placeholder").hidden = false;
        $("clear-end-frame").hidden = true;
      }
      input.value = "";
    };
  };
  setupZone("start-frame-zone", "start-frame-file", "clear-start-frame", "start");
  setupZone("end-frame-zone", "end-frame-file", "clear-end-frame", "end");

  // Camera presets & sliders
  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.onclick = () => applyCameraPreset(btn.dataset.preset);
  });
  $("btn-reset-camera").onclick = () => applyCameraPreset("static");

  for (const axis of ["pan", "tilt", "zoom", "roll"]) {
    $(`cam-${axis}`).oninput = (e) => {
      const val = Number(e.target.value);
      state.camera[axis] = val;
      state.camera.preset = "custom";
      $(`cam-${axis}-val`).textContent = val.toFixed(2);
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      updateCameraReticle();
    };
  }

  // Cmd/Ctrl + Enter generates immediately from prompt box
  $("prompt-input").addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      handleGenerate();
    }
  });

  updateCameraReticle();

  $("engine-select").onchange = updateEngineNote;
  $("btn-generate").onclick = handleGenerate;

  // Stage actions
  $("btn-add-to-timeline").onclick = () => {
    if (state.activeClipId) addClipToTimeline(state.activeClipId);
  };
  $("btn-play-sequence").onclick = playSequence;
  $("btn-timeline-play").onclick = playSequence;
  $("btn-export-reel").onclick = handleExportFilm;
  $("btn-timeline-export").onclick = handleExportFilm;

  // Elements modal
  $("btn-new-element").onclick = () => $("dialog-element").showModal();
  $("form-element").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData();
    fd.append("name", $("el-name").value.trim());
    fd.append("category", $("el-category").value);
    fd.append("description", $("el-desc").value.trim());
    const file = $("el-image").files?.[0];
    if (file) fd.append("image", file);
    await api(`/api/projects/${state.projectId}/elements`, {
      method: "POST",
      body: fd,
    });
    $("form-element").reset();
    $("dialog-element").close();
    await refreshProjectData();
    toast("Saved reusable @Element");
  };

  // Setup modal
  $("btn-open-setup").onclick = () => $("dialog-setup").showModal();

  // Light-dismiss for all native <dialog> modals
  document.querySelectorAll("dialog.modal").forEach((dlg) => {
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg) dlg.close();
    });
  });
  document.querySelectorAll("[data-close-dialog]").forEach((btn) => {
    btn.onclick = () => btn.closest("dialog")?.close();
  });
}

function updateCameraReticle() {
  const grp = $("reticle-end-group");
  const vec = $("reticle-vector");
  const dot = $("reticle-dot-end");
  if (!grp || !vec || !dot) return;
  const dx = state.camera.pan * 26;
  const dy = -state.camera.tilt * 14;
  const scale = Math.max(0.68, Math.min(1.28, 1 - state.camera.zoom * 0.28));
  const rot = state.camera.roll * 14;
  const cx = 110 + dx;
  const cy = 37 + dy;
  grp.setAttribute(
    "transform",
    `translate(${cx} ${cy}) rotate(${rot}) scale(${scale}) translate(-110 -37)`
  );
  vec.setAttribute("x2", String(cx));
  vec.setAttribute("y2", String(cy));
  dot.setAttribute("cx", String(cx));
  dot.setAttribute("cy", String(cy));
}

function applyCameraPreset(presetName) {
  const vals = CAMERA_PRESETS[presetName] || CAMERA_PRESETS.static;
  state.camera = { preset: presetName, ...vals };
  for (const axis of ["pan", "tilt", "zoom", "roll"]) {
    $(`cam-${axis}`).value = String(vals[axis]);
    $(`cam-${axis}-val`).textContent = Number(vals[axis]).toFixed(2);
  }
  document.querySelectorAll(".preset-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.preset === presetName);
  });
  updateCameraReticle();
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

document.addEventListener("DOMContentLoaded", init);
