const state = {
  videoFile: null,
  jobId: null,
  pollTimer: null,
  missionStarted: Date.now(),
  trackPoints: [],
  history: [],
};

const $ = (id) => document.getElementById(id);
const stage = document.querySelector('.video-stage');
const uploadOverlay = $('uploadOverlay');
const videoInput = $('videoInput');
const modelInput = $('modelInput');

function setStage(mode) {
  stage.classList.remove('active-source', 'active-preview', 'active-result');
  stage.classList.add(`active-${mode}`);
  $('viewMode').textContent = mode.toUpperCase();
}

function formatClock(seconds) {
  const h = String(Math.floor(seconds / 3600)).padStart(2, '0');
  const m = String(Math.floor((seconds % 3600) / 60)).padStart(2, '0');
  const s = String(Math.floor(seconds % 60)).padStart(2, '0');
  return `${h}:${m}:${s}`;
}

setInterval(() => {
  $('localTime').textContent = new Date().toLocaleTimeString('en-GB', { hour12: false });
  $('missionTime').textContent = formatClock((Date.now() - state.missionStarted) / 1000);
}, 1000);

async function checkHealth() {
  try {
    const response = await fetch('/api/health');
    const data = await response.json();
    $('modelState').textContent = data.custom_model_available ? 'CUSTOM READY' : 'MOTION READY';
    $('modelState').className = 'ok';
  } catch {
    $('modelState').textContent = 'OFFLINE';
  }
}

function loadVideo(file) {
  if (!file) return;
  state.videoFile = file;
  const url = URL.createObjectURL(file);
  $('sourceVideo').src = url;
  uploadOverlay.classList.add('hidden');
  setStage('source');
  $('processButton').disabled = false;
  $('showSourceButton').disabled = false;
  $('feedStatus').textContent = file.name.toUpperCase();
  $('outputState').textContent = 'Ready to process';
}

$('chooseVideoButton').addEventListener('click', () => videoInput.click());
videoInput.addEventListener('change', () => loadVideo(videoInput.files[0]));
$('dropZone').addEventListener('dragover', (event) => { event.preventDefault(); uploadOverlay.classList.add('drag'); });
$('dropZone').addEventListener('dragleave', () => uploadOverlay.classList.remove('drag'));
$('dropZone').addEventListener('drop', (event) => {
  event.preventDefault();
  uploadOverlay.classList.remove('drag');
  const file = [...event.dataTransfer.files].find((item) => item.type.startsWith('video/') || item.name.endsWith('.mkv'));
  loadVideo(file);
});

$('confidenceRange').addEventListener('input', (event) => $('confidenceOutput').textContent = `${event.target.value}%`);
$('areaRange').addEventListener('input', (event) => $('areaOutput').textContent = `${event.target.value} px²`);
$('modeSelect').addEventListener('change', (event) => $('engineLabel').textContent = event.target.value.toUpperCase());

$('modelButton').addEventListener('click', () => modelInput.click());
modelInput.addEventListener('change', async () => {
  if (!modelInput.files[0]) return;
  const form = new FormData();
  form.append('model', modelInput.files[0]);
  $('modelButton').textContent = 'UPLOADING MODEL...';
  try {
    const response = await fetch('/api/models', { method: 'POST', body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Model upload failed');
    $('modelButton').textContent = 'MODEL READY';
    $('modelState').textContent = 'CUSTOM READY';
    $('modelState').className = 'ok';
  } catch (error) {
    $('modelButton').textContent = error.message;
  }
});

$('processButton').addEventListener('click', startTracking);

async function startTracking() {
  if (!state.videoFile) return;
  clearInterval(state.pollTimer);
  const form = new FormData();
  form.append('video', state.videoFile);
  form.append('mode', $('modeSelect').value);
  form.append('confidence', Number($('confidenceRange').value) / 100);
  form.append('min_area', $('areaRange').value);
  form.append('apply_night_vision', $('nvgToggle').checked);
  form.append('target_class', $('targetClass').value);

  $('progressOverlay').classList.add('show');
  $('processButton').disabled = true;
  $('processorState').textContent = 'PROCESSING';
  $('feedStatus').textContent = 'UPLOADING VIDEO';
  updateProgress(1, 'Uploading video');

  try {
    const response = await fetch('/api/jobs', { method: 'POST', body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Unable to create job');
    state.jobId = data.id;
    state.trackPoints = [];
    state.history = [];
    pollJob();
    state.pollTimer = setInterval(pollJob, 850);
  } catch (error) {
    showError(error.message);
  }
}

async function pollJob() {
  if (!state.jobId) return;
  try {
    const response = await fetch(`/api/jobs/${state.jobId}`);
    const job = await response.json();
    if (!response.ok) throw new Error(job.detail || 'Job status unavailable');
    renderJob(job);
    if (job.status === 'completed' || job.status === 'failed') {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  } catch (error) {
    clearInterval(state.pollTimer);
    showError(error.message);
  }
}

function renderJob(job) {
  updateProgress(job.progress, job.message);
  $('modeUsed').textContent = (job.mode_used || 'pending').toUpperCase();
  $('engineLabel').textContent = (job.mode_used || job.mode_requested).toUpperCase();
  const m = job.metrics || {};
  $('trackId').textContent = m.track_id ?? '—';
  $('confidenceValue').textContent = `${Math.round((m.confidence || 0) * 100)}%`;
  $('lockValue').textContent = m.target_locked ? 'LOCKED' : 'SCANNING';
  $('lockValue').style.color = m.target_locked ? 'var(--green)' : 'var(--text)';
  $('speedValue').textContent = Math.round(m.speed_px_s || 0);
  $('detectionCount').textContent = m.detections_total || 0;
  $('currentDetections').textContent = String(m.detections_current || 0).padStart(2, '0');
  $('positionValue').textContent = m.position ? `${m.position[0]}, ${m.position[1]}` : '—';
  $('targetStatus').textContent = m.target_locked ? 'TRACKED' : 'SCANNING';
  $('lockRatio').textContent = `${Math.round((m.target_lock_ratio || 0) * 100)}%`;
  $('peakConfidence').textContent = `${Math.round((m.peak_confidence || m.confidence || 0) * 100)}%`;
  $('outputResolution').textContent = m.resolution || '—';

  if (m.position) {
    state.trackPoints.push(m.position);
    state.trackPoints = state.trackPoints.slice(-80);
  }
  state.history.push(job.progress);
  state.history = state.history.slice(-80);
  drawTrackMap();
  drawHistory();
  updateDetectionRow(m);

  if (job.preview_url && job.status === 'processing') {
    $('trackingPreview').src = `${job.preview_url}?t=${Date.now()}`;
    setStage('preview');
  }

  if (job.status === 'completed') {
    $('progressOverlay').classList.remove('show');
    $('processorState').textContent = 'COMPLETE';
    $('processorState').className = 'ok';
    $('feedStatus').textContent = 'TRACKING COMPLETE';
    $('resultVideo').src = `${job.output_url}?t=${Date.now()}`;
    setStage('result');
    $('showResultButton').disabled = false;
    $('downloadButton').classList.remove('disabled');
    $('downloadButton').href = `/api/jobs/${job.id}/download`;
    $('outputState').textContent = `${m.duration_seconds || 0}s • ${m.resolution || ''} • ${job.mode_used.toUpperCase()}`;
    $('processButton').disabled = false;
    $('threatLevel').textContent = m.target_lock_ratio > 0.1 ? 'TRACKING RESULT: TARGET DETECTED' : 'TRACKING RESULT: NO STABLE TARGET';
  }

  if (job.status === 'failed') showError(job.error || 'Tracking failed');
}

function updateDetectionRow(m) {
  const stateText = m.target_locked ? 'LOCKED' : 'SCANNING';
  const confidence = Math.round((m.confidence || 0) * 100);
  $('detectionRows').innerHTML = `
    <div class="detection ${m.target_locked ? 'active' : ''}">
      <span class="object-icon">✣</span>
      <span><strong>DRONE CANDIDATE ${m.track_id ? `#${m.track_id}` : ''}</strong><small>Confidence ${confidence}%</small></span>
      <em>${stateText}</em>
    </div>
    <div class="detection"><span class="object-icon">◇</span><span><strong>FRAME DETECTIONS</strong><small>${m.detections_total || 0} accumulated</small></span><em>${m.detections_current || 0}</em></div>
    <div class="detection"><span class="object-icon">⌁</span><span><strong>RELATIVE SPEED</strong><small>Image-plane estimate</small></span><em>${Math.round(m.speed_px_s || 0)} px/s</em></div>`;
}

function updateProgress(value, message) {
  $('progressBar').style.width = `${value}%`;
  $('progressValue').textContent = `${value}%`;
  $('progressMessage').textContent = message;
}

function showError(message) {
  clearInterval(state.pollTimer);
  $('progressOverlay').classList.remove('show');
  $('processorState').textContent = 'ERROR';
  $('processorState').style.color = 'var(--red)';
  $('feedStatus').textContent = message.toUpperCase();
  $('outputState').textContent = message;
  $('processButton').disabled = false;
}

$('showSourceButton').addEventListener('click', () => setStage('source'));
$('showResultButton').addEventListener('click', () => setStage('result'));
$('helpButton').addEventListener('click', () => $('helpDialog').showModal());
$('closeHelp').addEventListener('click', () => $('helpDialog').close());

function drawRadar() {
  const canvas = $('radarCanvas');
  const ctx = canvas.getContext('2d');
  const cx = canvas.width / 2;
  const cy = canvas.height / 2 + 5;
  const radius = 100;
  const angle = (Date.now() / 1600) % (Math.PI * 2);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = '#246f36';
  ctx.lineWidth = 1;
  for (let i = 1; i <= 4; i++) {
    ctx.beginPath(); ctx.arc(cx, cy, radius * i / 4, 0, Math.PI * 2); ctx.stroke();
  }
  ctx.beginPath(); ctx.moveTo(cx - radius, cy); ctx.lineTo(cx + radius, cy); ctx.moveTo(cx, cy - radius); ctx.lineTo(cx, cy + radius); ctx.stroke();
  const gradient = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
  gradient.addColorStop(0, 'rgba(89,255,104,.28)'); gradient.addColorStop(1, 'rgba(89,255,104,0)');
  ctx.fillStyle = gradient;
  ctx.beginPath(); ctx.moveTo(cx, cy); ctx.arc(cx, cy, radius, angle - .30, angle + .03); ctx.closePath(); ctx.fill();
  ctx.fillStyle = '#59ff68';
  state.trackPoints.slice(-6).forEach((point, index) => {
    const last = state.trackPoints[state.trackPoints.length - 1] || [1, 1];
    const x = cx + ((point[0] / Math.max(last[0] * 2, 1)) - .5) * radius * 1.6;
    const y = cy + ((point[1] / Math.max(last[1] * 2, 1)) - .5) * radius * 1.6;
    ctx.globalAlpha = (index + 1) / 6; ctx.beginPath(); ctx.arc(x, y, 3, 0, Math.PI * 2); ctx.fill();
  });
  ctx.globalAlpha = 1;
  ctx.font = '11px monospace'; ctx.fillText('N', cx - 4, cy - radius - 8); ctx.fillText('S', cx - 4, cy + radius + 16); ctx.fillText('W', cx - radius - 18, cy + 4); ctx.fillText('E', cx + radius + 10, cy + 4);
  requestAnimationFrame(drawRadar);
}

function drawTrackMap() {
  const canvas = $('trackCanvas');
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = '#173e42'; ctx.lineWidth = 1;
  for (let x = 0; x < canvas.width; x += 30) { ctx.beginPath(); ctx.moveTo(x,0); ctx.lineTo(x,canvas.height); ctx.stroke(); }
  for (let y = 0; y < canvas.height; y += 30) { ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(canvas.width,y); ctx.stroke(); }
  if (!state.trackPoints.length) return;
  const xs = state.trackPoints.map(p => p[0]); const ys = state.trackPoints.map(p => p[1]);
  const maxX = Math.max(...xs, 1); const maxY = Math.max(...ys, 1);
  ctx.strokeStyle = '#59ff68'; ctx.lineWidth = 2; ctx.beginPath();
  state.trackPoints.forEach((p, index) => {
    const x = 18 + p[0] / maxX * (canvas.width - 36); const y = 18 + p[1] / maxY * (canvas.height - 36);
    if (!index) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
  const last = state.trackPoints[state.trackPoints.length - 1];
  const x = 18 + last[0] / maxX * (canvas.width - 36); const y = 18 + last[1] / maxY * (canvas.height - 36);
  ctx.fillStyle = '#59ff68'; ctx.beginPath(); ctx.arc(x, y, 5, 0, Math.PI * 2); ctx.fill();
}

function drawHistory() {
  const canvas = $('historyCanvas'); const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = '#17373e';
  for (let y = 25; y < canvas.height; y += 30) { ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(canvas.width,y); ctx.stroke(); }
  if (!state.history.length) return;
  ctx.strokeStyle = '#59ff68'; ctx.lineWidth = 2; ctx.beginPath();
  state.history.forEach((value, index) => {
    const x = index / Math.max(state.history.length - 1, 1) * (canvas.width - 20) + 10;
    const y = canvas.height - 12 - value / 100 * (canvas.height - 24);
    if (!index) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

checkHealth();
drawRadar();
drawTrackMap();
drawHistory();
