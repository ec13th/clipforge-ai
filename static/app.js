// ═══════════════════════════════════════════════════════════════════════════════
// ClipForge AI — Frontend Controller
// ═══════════════════════════════════════════════════════════════════════════════

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

// ─── DOM Cache ─────────────────────────────────────────────────────────────
const dom = {
    hero: $("#hero"),
    upload: $("#upload-section"),
    processing: $("#processing-section"),
    results: $("#results-section"),
    error: $("#error-section"),
    youtubeUrl: $("#youtube-url"),
    videoFile: $("#video-file"),
    dropzone: $("#dropzone"),
    filename: $("#filename-display"),
    btnGenerate: $("#btn-generate"),
    progressBar: $("#progress-bar"),
    progressText: $("#progress-text"),
    processingMsg: $("#processing-message"),
    clipsGrid: $("#clips-grid"),
    errorMsg: $("#error-message"),
    settingsToggle: $("#settings-toggle"),
    settingsBody: $("#settings-body"),
    headerStats: $("#header-stats"),
    toastContainer: null,
};

let currentJobId = null;
let pollInterval = null;
let currentTab = "youtube";

// ─── Toast Notification System ─────────────────────────────────────────────
function initToasts() {
    const container = document.createElement("div");
    container.id = "toast-container";
    container.style.cssText = `
        position: fixed; top: 80px; right: 20px; z-index: 9999;
        display: flex; flex-direction: column; gap: 8px; pointer-events: none;
    `;
    document.body.appendChild(container);
    dom.toastContainer = container;
}

function toast(message, type = "info", duration = 3500) {
    const colors = {
        info: { bg: "rgba(108,92,231,0.15)", border: "rgba(108,92,231,0.4)", color: "#a29bfe" },
        success: { bg: "rgba(0,184,148,0.15)", border: "rgba(0,184,148,0.4)", color: "#00b894" },
        error: { bg: "rgba(239,68,68,0.15)", border: "rgba(239,68,68,0.4)", color: "#ef4444" },
        warning: { bg: "rgba(253,203,110,0.15)", border: "rgba(253,203,110,0.4)", color: "#fdcb6e" },
    };
    const c = colors[type] || colors.info;
    const el = document.createElement("div");
    el.style.cssText = `
        padding: 12px 18px; border-radius: 10px; font-size: 0.85rem; font-weight: 500;
        background: ${c.bg}; border: 1px solid ${c.border}; color: ${c.color};
        backdrop-filter: blur(12px); pointer-events: auto; opacity: 0;
        transform: translateX(20px); transition: all 0.3s ease;
        font-family: 'Inter', sans-serif; max-width: 340px;
    `;
    el.textContent = message;
    dom.toastContainer.appendChild(el);
    requestAnimationFrame(() => { el.style.opacity = "1"; el.style.transform = "translateX(0)"; });
    setTimeout(() => {
        el.style.opacity = "0"; el.style.transform = "translateX(20px)";
        setTimeout(() => el.remove(), 300);
    }, duration);
}

// ─── Init ──────────────────────────────────────────────────────────────────
initToasts();

// Health check
fetch("/api/health").then(r => r.json()).then(data => {
    if (!data.groq) toast("Groq API key not set! Add it to .env", "warning", 6000);
    if (!data.ffmpeg) toast("FFmpeg not found! Video processing may fail.", "warning", 6000);
}).catch(() => {});

// ─── Settings ──────────────────────────────────────────────────────────────
const sliders = {
    "num-clips": { el: $("#num-clips"), display: $("#num-clips-val"), suffix: "" },
    "min-duration": { el: $("#min-duration"), display: $("#min-duration-val"), suffix: "s" },
    "max-duration": { el: $("#max-duration"), display: $("#max-duration-val"), suffix: "s" },
};

Object.values(sliders).forEach(({ el, display, suffix }) => {
    el.addEventListener("input", () => { display.textContent = el.value + suffix; });
});

dom.settingsToggle.addEventListener("click", () => {
    dom.settingsBody.classList.toggle("hidden");
    dom.settingsToggle.classList.toggle("open");
});

// ─── Tabs ──────────────────────────────────────────────────────────────────
$$(".tab").forEach(btn => {
    btn.addEventListener("click", () => {
        currentTab = btn.dataset.tab;
        $$(".tab").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        $$(".tab-content").forEach(c => c.classList.remove("active"));
        $(`#content-${currentTab}`).classList.add("active");
        checkCanGenerate();
    });
});

// ─── Input / Upload ────────────────────────────────────────────────────────
dom.youtubeUrl.addEventListener("input", checkCanGenerate);

function checkCanGenerate() {
    dom.btnGenerate.disabled = currentTab === "youtube"
        ? !dom.youtubeUrl.value.trim()
        : !dom.videoFile.files.length;
}

dom.dropzone.addEventListener("click", () => dom.videoFile.click());
dom.dropzone.addEventListener("dragover", e => { e.preventDefault(); dom.dropzone.classList.add("dragover"); });
dom.dropzone.addEventListener("dragleave", () => dom.dropzone.classList.remove("dragover"));
dom.dropzone.addEventListener("drop", e => {
    e.preventDefault();
    dom.dropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) {
        dom.videoFile.files = e.dataTransfer.files;
        handleFileSelect();
    }
});
dom.videoFile.addEventListener("change", handleFileSelect);

function handleFileSelect() {
    if (dom.videoFile.files.length) {
        const f = dom.videoFile.files[0];
        dom.filename.textContent = `${f.name} (${fmtSize(f.size)})`;
        dom.btnGenerate.disabled = false;
        toast(`File selected: ${f.name}`, "success");
    }
}

function fmtSize(b) {
    if (b < 1024) return b + " B";
    if (b < 1048576) return (b / 1024).toFixed(1) + " KB";
    if (b < 1073741824) return (b / 1048576).toFixed(1) + " MB";
    return (b / 1073741824).toFixed(2) + " GB";
}

// ─── Generate ──────────────────────────────────────────────────────────────
dom.btnGenerate.addEventListener("click", () => {
    const fd = new FormData();
    fd.append("num_clips", sliders["num-clips"].el.value);
    fd.append("min_duration", sliders["min-duration"].el.value);
    fd.append("max_duration", sliders["max-duration"].el.value);
    fd.append("crop_vertical", $("#crop-vertical").checked);
    fd.append("captions", $("#captions").checked);

    if (currentTab === "youtube") {
        const url = dom.youtubeUrl.value.trim();
        if (!url) return;
        fd.append("youtube_url", url);
    } else {
        if (!dom.videoFile.files.length) return;
        fd.append("video_file", dom.videoFile.files[0]);
    }

    // Disable button with loading state
    dom.btnGenerate.disabled = true;
    dom.btnGenerate.innerHTML = `<div class="spinner" style="width:18px;height:18px;border-width:2px;"></div> Processing...`;

    startProcessing(fd);
});

// Keyboard shortcut: Enter to generate
dom.youtubeUrl.addEventListener("keydown", e => {
    if (e.key === "Enter" && !dom.btnGenerate.disabled) dom.btnGenerate.click();
});

// ─── Processing ────────────────────────────────────────────────────────────
async function startProcessing(fd) {
    showSection("processing");
    updateProgress(0, "Sending to server...");
    resetSteps();

    try {
        const r = await fetch("/api/process", { method: "POST", body: fd });
        const data = await r.json();
        if (data.error) { showError(data.error); return; }
        currentJobId = data.job_id;
        toast("Processing started!", "info");
        startPolling();
    } catch {
        showError("Failed to connect to server.");
    }
}

function startPolling() {
    let errorCount = 0;
    pollInterval = setInterval(async () => {
        try {
            const r = await fetch(`/api/status/${currentJobId}`);
            if (r.status === 404) {
                // Job not found (server restarted?), reset gracefully
                errorCount++;
                if (errorCount >= 3) {
                    stopPolling();
                    resetUI();
                    toast("Server was restarted. Please try again.", "warning");
                }
                return;
            }
            errorCount = 0;
            const d = await r.json();
            if (d.error && !d.status) { stopPolling(); showError(d.error); return; }

            updateProgress(d.progress || 0, d.message || "");
            updateSteps(d.status);

            if (d.video_duration) {
                dom.headerStats.classList.remove("hidden");
                $("#stat-duration-text").textContent = fmtDuration(d.video_duration);
            }
            if (d.word_count) {
                dom.headerStats.classList.remove("hidden");
                $("#stat-words-text").textContent = d.word_count.toLocaleString() + " words";
            }

            if (d.status === "done") { stopPolling(); showResults(d); toast("Clips are ready!", "success"); }
            else if (d.status === "error") { stopPolling(); showError(d.message); }
        } catch { errorCount++; if (errorCount >= 5) { stopPolling(); showError("Lost connection to server."); } }
    }, 1200);
}

function stopPolling() {
    if (pollInterval) { clearInterval(pollInterval); pollInterval = null; }
}

function fmtDuration(s) {
    const m = Math.floor(s / 60), sec = Math.floor(s % 60);
    return m > 0 ? `${m}m ${sec}s` : `${sec}s`;
}

// ─── UI Helpers ────────────────────────────────────────────────────────────
let _scheduleClipFilename = null;

function showSection(name) {
    ["hero", "upload", "processing", "results", "error"].forEach(s => {
        dom[s].classList.toggle("hidden", s !== name);
    });
    if (name === "results") { dom.hero.classList.add("hidden"); dom.upload.classList.add("hidden"); }
}

function updateProgress(pct, msg) {
    dom.progressBar.style.width = pct + "%";
    dom.progressText.textContent = pct + "%";
    if (msg) dom.processingMsg.textContent = msg;
}

function resetSteps() {
    ["step-download", "step-transcribe", "step-analyze", "step-render"]
        .forEach(id => $(id ? `#${id}` : null)?.classList.remove("active", "done"));
}

const STEP_MAP = {
    downloading: { active: "step-download", done: [] },
    transcribing: { active: "step-transcribe", done: ["step-download"] },
    analyzing: { active: "step-analyze", done: ["step-download", "step-transcribe"] },
    rendering: { active: "step-render", done: ["step-download", "step-transcribe", "step-analyze"] },
    done: { active: null, done: ["step-download", "step-transcribe", "step-analyze", "step-render"] },
};

function updateSteps(status) {
    const cfg = STEP_MAP[status];
    if (!cfg) return;
    ["step-download", "step-transcribe", "step-analyze", "step-render"]
        .forEach(id => { $(`#${id}`).classList.remove("active", "done"); });
    cfg.done.forEach(id => $(`#${id}`).classList.add("done"));
    if (cfg.active) $(`#${cfg.active}`).classList.add("active");
}

// ─── Results ───────────────────────────────────────────────────────────────
function showResults(data) {
    showSection("results");
    $("#results-title-text").textContent = data.clips
        ? `${data.clips.length} viral clip${data.clips.length > 1 ? "s" : ""} ready!`
        : "Done!";

    dom.clipsGrid.innerHTML = "";
    (data.clips || []).forEach((clip, i) => {
        const card = document.createElement("div");
        card.className = "clip-card";
        card.style.animationDelay = `${i * 0.07}s`;

        let htags = clip.hashtags || [];
        if (typeof htags === 'string') {
            htags = htags.split(/[\s,]+/);
        }
        if (!Array.isArray(htags)) htags = [];
        const hashtagStr = htags.filter(h => h.trim().length > 0)
            .map(h => h.startsWith("#") ? h : "#" + h).join(" ");
        const tags = htags
            .filter(h => h.trim().length > 0)
            .map(h => `<span class="hashtag">${h.startsWith("#") ? h : "#" + h}</span>`).join("");
        const score = clip.virality_score ? `<span class="clip-tag score">${clip.virality_score}/10</span>` : "";

        card.innerHTML = `
            <div class="clip-card-body">
                <div class="clip-header">
                    <div class="clip-header-left">
                        <span class="clip-number">${i + 1}</span>
                        <h3 class="clip-title">${esc(clip.title)}</h3>
                    </div>
                    <div class="clip-meta">
                        ${score}
                        <span class="clip-tag">${clip.duration}s</span>
                        <span class="clip-tag">${clip.file_size || ""}</span>
                    </div>
                </div>
                <p class="clip-idea">${esc(clip.idea)}</p>
                <div class="clip-hashtags" onclick="copyHashtags(this)" title="Click to copy hashtags">${tags}</div>
                <div class="clip-actions">
                    <a href="${clip.download_url}" class="btn-download" download>
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg>
                        Download
                    </a>
                    <button class="btn-ghost" onclick="previewClip('${clip.download_url}')">
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                        Preview
                    </button>
                    <button class="btn-schedule schedule-btn"
                        data-filename="${escAttr(clip.filename)}"
                        data-title="${escAttr(clip.title)}"
                        data-idea="${escAttr(clip.idea)}"
                        data-hashtags="${escAttr(hashtagStr)}">
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
                        Schedule
                    </button>
                </div>
                <!-- Quick Post Buttons -->
                <div style="display: flex; gap: 5px; margin-top: 10px; padding: 0 15px 15px 15px;">
                    <button class="btn-ghost quick-post-btn" style="flex:1; padding: 6px; font-size: 0.8rem; color: #E1306C; border-color: rgba(225, 48, 108, 0.3);" data-platform="instagram_1" data-filename="${escAttr(clip.filename)}" data-idea="${escAttr(clip.idea)}" data-hashtags="${escAttr(hashtagStr)}">
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right:3px; vertical-align:-2px;"><rect x="2" y="2" width="20" height="20" rx="5" ry="5"></rect><path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z"></path><line x1="17.5" y1="6.5" x2="17.51" y2="6.5"></line></svg>
                        IG 1 Now
                    </button>
                    <button class="btn-ghost quick-post-btn" style="flex:1; padding: 6px; font-size: 0.8rem; color: #E1306C; border-color: rgba(225, 48, 108, 0.3);" data-platform="instagram_2" data-filename="${escAttr(clip.filename)}" data-idea="${escAttr(clip.idea)}" data-hashtags="${escAttr(hashtagStr)}">
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right:3px; vertical-align:-2px;"><rect x="2" y="2" width="20" height="20" rx="5" ry="5"></rect><path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z"></path><line x1="17.5" y1="6.5" x2="17.51" y2="6.5"></line></svg>
                        IG 2 Now
                    </button>
                    <button class="btn-ghost quick-post-btn" style="flex:1; padding: 6px; font-size: 0.8rem; color: #00f2fe; border-color: rgba(0, 242, 254, 0.3);" data-platform="tiktok" data-filename="${escAttr(clip.filename)}" data-idea="${escAttr(clip.idea)}" data-hashtags="${escAttr(hashtagStr)}">
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right:3px; vertical-align:-2px;"><path d="M9 12a4 4 0 1 0 4 4V4a5 5 0 0 0 5 5v3a8 8 0 0 1-8-8H7v12a4 4 0 1 0 2-4z"/></svg>
                        TikTok
                    </button>
                </div>
            </div>
        `;
        dom.clipsGrid.appendChild(card);
    });

    // Wire up buttons via event delegation
    dom.clipsGrid.addEventListener("click", e => {
        const quickBtn = e.target.closest(".quick-post-btn");
        if (quickBtn && !quickBtn.disabled) { 
            quickPostToPlatform(quickBtn); 
            return; 
        }

        const schedBtn = e.target.closest(".schedule-btn");
        if (schedBtn && !schedBtn.disabled) {
            const filename = schedBtn.dataset.filename;
            const title = schedBtn.dataset.title;
            const idea = schedBtn.dataset.idea;
            const hashtags = schedBtn.dataset.hashtags;
            openScheduleModal(filename, title, idea, hashtags);
        }
    });
}

// ─── Preview Modal ─────────────────────────────────────────────────────────
let plyrPlayer = null;

function previewClip(url) {
    let modal = $("#preview-modal");
    if (!modal) {
        modal = document.createElement("div");
        modal.id = "preview-modal";
        modal.style.cssText = `
            position: fixed; inset: 0; z-index: 10000;
            background: rgba(0,0,0,0.85); backdrop-filter: blur(8px);
            display: flex; align-items: center; justify-content: center;
            opacity: 0; transition: opacity 0.3s ease;
        `;
        modal.innerHTML = `
            <div style="position:relative; max-width: 400px; width: 90%;">
                <button id="preview-close" style="
                    position:absolute; top:-40px; right:0; background:none; border:none;
                    color:white; font-size:28px; cursor:pointer; padding:8px; z-index: 100;
                ">x</button>
                <video id="preview-video" playsinline controls style="
                    width:100%; border-radius:12px;
                    box-shadow: 0 20px 60px rgba(0,0,0,0.5);
                    --plyr-color-main: var(--accent);
                "></video>
            </div>
        `;
        document.body.appendChild(modal);
        modal.addEventListener("click", e => { if (e.target === modal) closePreview(); });
        $("#preview-close").addEventListener("click", closePreview);
    }
    const videoEl = $("#preview-video");
    videoEl.src = url;
    
    if (!plyrPlayer && typeof Plyr !== 'undefined') {
        plyrPlayer = new Plyr(videoEl, {
            controls: ['play-large', 'play', 'progress', 'current-time', 'mute', 'volume', 'fullscreen']
        });
    }

    modal.style.display = "flex";
    requestAnimationFrame(() => {
        modal.style.opacity = "1";
        if (plyrPlayer) plyrPlayer.play();
    });
}

function closePreview() {
    const m = $("#preview-modal");
    if (m) {
        m.style.opacity = "0";
        setTimeout(() => { 
            m.style.display = "none"; 
            if (plyrPlayer) plyrPlayer.stop();
            $("#preview-video").src = ""; 
        }, 300);
    }
}

// Close modals with Escape key
document.addEventListener("keydown", e => {
    if (e.key === "Escape") {
        closePreview();
        closeScheduleModal();
        closeAuthModal();
        closePricingModal();
    }
});

function openScheduleModal(filename, title, idea, hashtags) {
    _scheduleClipFilename = filename || null;

    // Pre-fill clip name
    const clipLabel = $("#schedule-clip-label");
    if (clipLabel) clipLabel.textContent = title || filename || "Selected clip";

    // Pre-fill caption with idea + hashtags
    const captionEl = $("#schedule-caption");
    if (captionEl) {
        const caption = `${idea || ""}\n\n${hashtags || ""}`;
        captionEl.value = caption.trim();
        updateCaptionCount();
    }

    // Pre-fill schedule time to +2 minutes from now
    const timeEl = $("#schedule-time");
    if (timeEl) {
        const now = new Date();
        now.setMinutes(now.getMinutes() + 2);
        const tzOffset = now.getTimezoneOffset() * 60000;
        timeEl.value = new Date(now - tzOffset).toISOString().slice(0, 16);
    }

    const m = $("#schedule-modal");
    if (!m) return;
    m.classList.remove("hidden");
    requestAnimationFrame(() => m.style.opacity = "1");
}

function closeScheduleModal() {
    const m = $("#schedule-modal");
    if (!m) return;
    m.style.opacity = "0";
    setTimeout(() => { m.classList.add("hidden"); }, 300);
}

// Caption character counter
function updateCaptionCount() {
    const el = $("#schedule-caption");
    const counter = $("#schedule-caption-count");
    if (el && counter) {
        const len = el.value.length;
        counter.textContent = `${len} / 2200`;
        counter.style.color = len > 2200 ? "var(--error)" : "var(--text-muted)";
    }
}

$("#schedule-caption")?.addEventListener("input", updateCaptionCount);

// Submit schedule
$("#btn-submit-schedule")?.addEventListener("click", async () => {
    if (!_scheduleClipFilename) {
        toast("No clip selected.", "error");
        return;
    }

    const scheduleTime = $("#schedule-time")?.value;
    if (!scheduleTime) {
        toast("Please select a date and time.", "warning");
        return;
    }

    // Validate time is in the future
    if (new Date(scheduleTime) <= new Date()) {
        toast("Please select a future date and time.", "warning");
        return;
    }


    const platforms = Array.from($$('input[name="platform"]:checked')).map(cb => cb.value);
    if (platforms.length === 0) {
        toast("Select at least one platform.", "warning");
        return;
    }

    const caption = $("#schedule-caption")?.value || "";
    if (caption.length > 2200) {
        toast("Caption exceeds 2200 characters.", "warning");
        return;
    }

    const btn = $("#btn-submit-schedule");
    const originalHTML = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `<div class="spinner" style="width:16px;height:16px;border-width:2px;"></div> Scheduling...`;

    try {
        const r = await fetch("/api/schedule", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                filename: _scheduleClipFilename,
                platforms,
                caption,
                schedule_time: scheduleTime
            })
        });
        const data = await r.json();

        if (data.error) {
            toast(data.error, "error");
        } else {
            toast("Post scheduled successfully! 🗓️", "success", 4000);
            closeScheduleModal();
            // Refresh the scheduled posts panel if visible
            if (!$("#scheduled-panel")?.classList.contains("hidden")) {
                loadScheduledPosts();
            }
        }
    } catch (e) {
        toast("Failed to schedule post.", "error");
    } finally {
        btn.disabled = false;
        btn.innerHTML = originalHTML;
    }
});

// ─── Scheduled Posts Panel ─────────────────────────────────────────────────
function toggleScheduledPosts() {
    const panel = $("#scheduled-panel");
    panel.classList.toggle("hidden");
    if (!panel.classList.contains("hidden")) {
        loadScheduledPosts();
    }
}

async function loadScheduledPosts() {
    const body = $("#scheduled-body");
    if (!body) return;
    body.innerHTML = '<p class="scheduled-empty">Loading...</p>';

    try {
        const r = await fetch("/api/scheduled-posts");
        const data = await r.json();

        if (data.error) {
            body.innerHTML = `<p class="scheduled-empty">${esc(data.error)}</p>`;
            return;
        }

        const posts = data.posts || [];
        if (posts.length === 0) {
            body.innerHTML = '<p class="scheduled-empty">No scheduled posts yet. Schedule a clip to see it here.</p>';
            return;
        }

        body.innerHTML = "";
        posts.forEach(post => {
            const statusClass = post.status === "pending" ? "pending"
                : post.status === "completed" ? "completed" : "failed";
            const platformBadges = (post.platforms || []).map(p =>
                `<span class="sched-plat-badge">${esc(p)}</span>`
            ).join("");

            let timeStr = "";
            if (post.schedule_time) {
                try {
                    const d = new Date(post.schedule_time);
                    timeStr = d.toLocaleString(undefined, {
                        month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"
                    });
                } catch { timeStr = post.schedule_time; }
            }

            const cancelBtn = post.status === "pending" ? `
                <button class="sched-cancel-btn" data-post-id="${post.id}" title="Cancel">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
                </button>
            ` : "";

            const card = document.createElement("div");
            card.className = "sched-card";
            card.innerHTML = `
                <div class="sched-card-info">
                    <div class="sched-card-top">
                        <span class="sched-card-clip">${esc(post.clip_filename)}</span>
                        <span class="sched-card-time">${timeStr}</span>
                    </div>
                    <div class="sched-card-caption">${esc(post.caption).substring(0, 120)}${post.caption.length > 120 ? "..." : ""}</div>
                    <div class="sched-card-platforms">${platformBadges}</div>
                </div>
                <div class="sched-card-right">
                    <span class="sched-status ${statusClass}">${post.status}</span>
                    ${cancelBtn}
                </div>
            `;
            body.appendChild(card);
        });

        // Wire cancel buttons
        body.addEventListener("click", async e => {
            const cancelBtn = e.target.closest(".sched-cancel-btn");
            if (!cancelBtn) return;
            const postId = cancelBtn.dataset.postId;
            if (!postId) return;

            cancelBtn.disabled = true;
            cancelBtn.innerHTML = `<div class="spinner" style="width:12px;height:12px;border-width:2px;"></div>`;

            try {
                const r = await fetch(`/api/scheduled-posts/${postId}`, { method: "DELETE" });
                const data = await r.json();
                if (data.error) {
                    toast(data.error, "error");
                    cancelBtn.disabled = false;
                    cancelBtn.innerHTML = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`;
                } else {
                    toast("Post cancelled.", "success");
                    loadScheduledPosts();
                }
            } catch {
                toast("Failed to cancel.", "error");
                cancelBtn.disabled = false;
            }
        });

    } catch {
        body.innerHTML = '<p class="scheduled-empty">Failed to load scheduled posts.</p>';
    }
}

async function quickPostToPlatform(btn) {
    // Read data attributes — browser automatically decodes HTML entities in dataset
    const filename = btn.dataset.filename;
    const idea     = btn.dataset.idea;     // browser decodes &amp; &quot; etc. automatically
    const hashtags = btn.dataset.hashtags;
    const platform = btn.dataset.platform;

    if (!filename) { toast("No filename found.", "error"); return; }
    if (!platform) { toast("No platform specified.", "error"); return; }

    const time = new Date();
    time.setMinutes(time.getMinutes() + 1);
    const tzOffset = time.getTimezoneOffset() * 60000;
    const localISOTime = (new Date(time - tzOffset)).toISOString().slice(0,16);
    
    const caption = `${idea || ""}\n\n${hashtags || ""}`;
    
    const originalHTML = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `<div class="spinner" style="width:15px;height:15px;border-width:2px;display:inline-block;vertical-align:middle;margin-right:5px;"></div> Uploading...`;
    
    try {
        const r = await fetch("/api/schedule", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                filename,
                platforms: [platform],
                caption,
                schedule_time: localISOTime
            })
        });
        const data = await r.json();
        
        if (data.error) {
            toast(data.error, "error");
            btn.disabled = false;
            btn.innerHTML = originalHTML;
        } else {
            toast(`Sending to ${platform.toUpperCase()}! 🚀 Please wait ~60s.`, "success", 5000);
            btn.innerHTML = `✅ Posted!`;
            btn.style.color = "#00b894";
            btn.style.borderColor = "#00b894";
        }
    } catch (e) {
        toast(`Failed to post to ${platform.toUpperCase()}.`, "error");
        btn.disabled = false;
        btn.innerHTML = originalHTML;
    }
}

// ─── Utilities ─────────────────────────────────────────────────────────────
function copyHashtags(el) {
    const text = Array.from(el.querySelectorAll(".hashtag")).map(h => h.textContent).join(" ");
    copyToClipboard(text, "Hashtags copied!");
}

function toggleTranscript() {
    const panel = $("#transcript-panel");
    panel.classList.toggle("hidden");
    if (!panel.classList.contains("hidden") && currentJobId) {
        fetch(`/api/transcript/${currentJobId}`).then(r => r.json()).then(d => {
            $("#transcript-body").textContent = d.transcript || "No transcript.";
        });
    }
}

function copyTranscript() {
    const text = $("#transcript-body").textContent;
    copyToClipboard(text, "Transcript copied!");
}

/** Clipboard helper with fallback for HTTP (non-secure) contexts. */
function copyToClipboard(text, successMsg) {
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(() => toast(successMsg, "success"));
    } else {
        // Fallback: textarea + execCommand for HTTP
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.cssText = "position:fixed;left:-9999px;";
        document.body.appendChild(ta);
        ta.select();
        try {
            document.execCommand("copy");
            toast(successMsg, "success");
        } catch {
            toast("Copy failed — please copy manually.", "warning");
        }
        document.body.removeChild(ta);
    }
}

function showError(msg) {
    showSection("error");
    dom.errorMsg.textContent = msg;
    toast(msg, "error", 5000);
}

function resetUI() {
    stopPolling();
    currentJobId = null;
    showSection("hero");
    dom.upload.classList.remove("hidden");
    dom.headerStats.classList.add("hidden");
    dom.youtubeUrl.value = "";
    dom.videoFile.value = "";
    dom.filename.textContent = "";
    dom.btnGenerate.disabled = true;
    // Restore generate button original content
    dom.btnGenerate.innerHTML = `
        <svg class="btn-icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
        <span class="btn-text">Generate Viral Clips</span>
    `;
    dom.clipsGrid.innerHTML = "";
    updateProgress(0, "");
    resetSteps();
    $("#transcript-panel")?.classList.add("hidden");
}

function esc(t) {
    if (t === null || t === undefined) return "";
    // HTML-escape for safe insertion into innerHTML text content
    return String(t)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

/** Encode a value safe for use in an HTML attribute (data-* etc.) */
function escAttr(t) {
    if (t === null || t === undefined) return "";
    // Only escape characters that break attribute values
    return String(t)
        .replace(/&/g, "&amp;")
        .replace(/"/g, "&quot;");
}

/** Decode HTML entities back to plain text (for reading data- attributes that went through escAttr) */
function decodeAttr(t) {
    if (!t) return "";
    const ta = document.createElement("textarea");
    ta.innerHTML = t;
    return ta.value;
}

// ─── Authentication & Pricing ──────────────────────────────────────────────

let authMode = "login"; // "login" or "register"

async function checkAuth() {
    try {
        const r = await fetch("/api/auth/me");
        const data = await r.json();
        if (data.logged_in) {
            $("#auth-unlogged").classList.add("hidden");
            $("#auth-logged").classList.remove("hidden");
            const creditText = data.is_pro ? "PRO" : `${data.credits} Credits`;
            $("#user-credits-display").textContent = creditText;
            if (data.is_pro) $("#user-credits-display").style.color = "var(--accent-light)";
        } else {
            $("#auth-unlogged").classList.remove("hidden");
            $("#auth-logged").classList.add("hidden");
        }
    } catch (e) {
        console.error("Auth check failed", e);
    }
}

// Check auth on load
checkAuth();

function openAuthModal(mode) {
    authMode = mode;
    $("#auth-title").textContent = mode === "login" ? "Log In" : "Create Account";
    $("#auth-toggle-btn").textContent = mode === "login" ? "Don't have an account? Sign up" : "Already have an account? Log in";
    $("#auth-username").value = "";
    $("#auth-password").value = "";
    
    const m = $("#auth-modal");
    m.classList.remove("hidden");
    requestAnimationFrame(() => m.style.opacity = "1");
}

function closeAuthModal() {
    const m = $("#auth-modal");
    m.style.opacity = "0";
    setTimeout(() => { m.classList.add("hidden"); }, 300);
}

$("#auth-toggle-btn")?.addEventListener("click", () => {
    openAuthModal(authMode === "login" ? "register" : "login");
});

$("#btn-submit-auth")?.addEventListener("click", async () => {
    const u = $("#auth-username").value.trim();
    const p = $("#auth-password").value;
    
    if (!u || p.length < 6) {
        toast("Username required and password must be 6+ chars", "warning");
        return;
    }
    
    const btn = $("#btn-submit-auth");
    btn.disabled = true;
    btn.textContent = "Please wait...";
    
    const endpoint = authMode === "login" ? "/api/auth/login" : "/api/auth/register";
    
    try {
        const r = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ username: u, password: p })
        });
        const data = await r.json();
        
        if (data.error) {
            toast(data.error, "error");
        } else {
            toast(data.message || "Logged in successfully!", "success");
            closeAuthModal();
            checkAuth();
        }
    } catch (e) {
        toast("Connection error", "error");
    } finally {
        btn.disabled = false;
        btn.textContent = "Continue";
    }
});

async function logout() {
    try {
        await fetch("/api/auth/logout", { method: "POST" });
        checkAuth();
        toast("Logged out", "info");
    } catch (e) {}
}

function openPricingModal() {
    const m = $("#pricing-modal");
    m.classList.remove("hidden");
    requestAnimationFrame(() => m.style.opacity = "1");
}

function closePricingModal() {
    const m = $("#pricing-modal");
    m.style.opacity = "0";
    setTimeout(() => { m.classList.add("hidden"); }, 300);
}
