const $ = id => document.getElementById(id);
const canvas = $('canvas'), ctx = canvas.getContext('2d'), off = document.createElement('canvas');
let source = null, isVideo = false, running = false, paused = false, records = [], objectUrl = null;
let generation = 0, backendStatus = {}, activeSample = null, currentBoxes = [], page = 0, sourceBlob = null;

function setSourceName(name) {
  $('source-name').textContent = name;
  $('source-name').title = name;
  $('viewer-title').textContent = name;
  $('footer-source').textContent = name;
  $('scene-label').textContent = name;
}

function resetResults() {
  hideMagnifier();
  records = []; currentBoxes = []; page = 0;
  $('count').textContent = '—'; $('latency').textContent = '—'; $('frames').textContent = '0';
  $('save').disabled = true; $('snapshot').disabled = true;
  $('error').textContent = ''; $('working').hidden = true;
  renderRows();
}

function stopCurrent() {
  generation++; running = false; paused = false;
  $('pause').textContent = '暂停'; $('pause').disabled = true; $('stop').disabled = true;
  $('working').hidden = true;
}

function showBackend() {
  const id = $('backend').value, state = backendStatus[id], label = id === 'h10' ? 'HAILO10H' : '云端 CPU';
  $('health').textContent = `${label} · ${state?.message || '正在连接'}`;
  $('health').classList.toggle('connected', Boolean(state?.available));
  $('connection').textContent = state?.message || '正在检查连接';
  $('conf').min = id === 'h10' ? '0.25' : '0.01';
  $('conf-min').textContent = $('conf').min;
  if (Number($('conf').value) < Number($('conf').min)) $('conf').value = $('conf').min;
  $('cv').textContent = Number($('conf').value).toFixed(2);
}

async function refreshBackends() {
  try {
    const response = await fetch('/api/backends');
    if (!response.ok) throw Error('连接检查失败');
    const data = await response.json();
    backendStatus = Object.fromEntries(data.backends.map(b => [b.id, b]));
    showBackend();
  } catch (error) { $('connection').textContent = '连接检查失败'; }
}

async function loadSource(blob, name, sampleId = null) {
  stopCurrent(); const token = generation; resetResults();
  $('start').disabled = true;
  if (objectUrl) URL.revokeObjectURL(objectUrl);
  objectUrl = URL.createObjectURL(blob); sourceBlob = blob;
  isVideo = blob.type.startsWith('video/');
  const nextSource = isVideo ? $('video') : new Image();
  try {
    await new Promise((resolve, reject) => {
      nextSource[isVideo ? 'onloadeddata' : 'onload'] = resolve;
      nextSource.onerror = () => reject(Error('无法读取此素材'));
      nextSource.src = objectUrl;
    });
    if (token !== generation) return;
    source = nextSource; activeSample = sampleId;
    document.querySelectorAll('.sample').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === sampleId)));
    setSourceName(name); draw([]);
    $('image-mode').textContent = isVideo ? '视频' : '原始图片';
    $('start').disabled = false;
    $('status').textContent = `${isVideo ? '视频' : '图片'}已就绪，点击开始检测`;
  } catch (error) {
    if (token === generation) { source = null; $('error').textContent = error.message; }
  }
}

async function selectSample(sample) {
  stopCurrent(); const token = generation; $('start').disabled = true;
  $('status').textContent = '正在载入样例'; $('error').textContent = '';
  try {
    const response = await fetch(sample.url);
    if (!response.ok) throw Error('样例载入失败');
    const blob = await response.blob();
    if (token !== generation) return;
    await loadSource(blob, sample.title, sample.id);
  } catch (error) { if (token === generation) $('error').textContent = error.message; }
}

async function loadSamples() {
  try {
    const response = await fetch('/api/samples');
    if (!response.ok) throw Error('样例暂不可用');
    const data = await response.json(); $('samples').replaceChildren();
    data.samples.forEach((sample, index) => {
      const button = document.createElement('button');
      button.className = 'sample'; button.dataset.id = sample.id;
      button.setAttribute('aria-pressed', 'false');
      button.setAttribute('aria-label', `选择样例 ${index + 1}：${sample.title}`);
      button.title = sample.title;
      const image = document.createElement('img'); image.src = sample.url; image.alt = sample.title;
      const label = document.createElement('span'); label.textContent = `0${index + 1} ${sample.title}`;
      button.append(image, label); button.onclick = () => selectSample(sample);
      $('samples').append(button);
    });
    if (data.samples.length && !source) await selectSample(data.samples[0]);
  } catch (error) { $('samples').textContent = '样例暂不可用，请上传本地文件'; }
}

function draw(boxes) {
  if (!source) return;
  canvas.width = isVideo ? source.videoWidth : source.naturalWidth;
  canvas.height = isVideo ? source.videoHeight : source.naturalHeight;
  canvas.style.display = 'block'; $('empty').hidden = true;
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  ctx.lineWidth = Math.max(2, canvas.width / 400);
  ctx.font = `${Math.max(14, canvas.width / 45)}px system-ui`;
  for (const b of boxes) {
    ctx.strokeStyle = '#c2e78c'; ctx.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
    const text = `UAV ${b[4].toFixed(2)}`, height = Math.max(22, canvas.width / 30);
    const y = Math.max(height, b[1]);
    ctx.fillStyle = '#c2e78c'; ctx.fillRect(b[0], y - height, ctx.measureText(text).width + 10, height);
    ctx.fillStyle = '#15200e'; ctx.fillText(text, b[0] + 5, y - 5);
  }
  $('dimensions').textContent = `${canvas.width} × ${canvas.height}`;
  if (lensPointer) renderMagnifier();
}


const lens = $('magnifier'), lensCanvas = $('magnifier-canvas'), lensCtx = lensCanvas.getContext('2d');
let lensPointer = null;
function hideMagnifier() { lensPointer = null; lens.hidden = true; }
function renderMagnifier() {
  if (!lensPointer || !source || !canvas.width || !canvas.height) return hideMagnifier();
  const rect = canvas.getBoundingClientRect(), stage = $('stage').getBoundingClientRect();
  const displayScale = Math.min(rect.width / canvas.width, rect.height / canvas.height);
  const width = canvas.width * displayScale, height = canvas.height * displayScale;
  const x = lensPointer.x - rect.left - (rect.width - width) / 2;
  const y = lensPointer.y - rect.top - (rect.height - height) / 2;
  if (x < 0 || y < 0 || x > width || y > height || !displayScale) return hideMagnifier();
  const size = Math.min(180, stage.width - 8, stage.height - 8);
  if (size < 48) return hideMagnifier();
  const left = Math.max(4, Math.min(stage.width - size - 4, lensPointer.x - stage.left - size / 2));
  const top = Math.max(4, Math.min(stage.height - size - 4, lensPointer.y - stage.top - size / 2));
  lens.style.width = lens.style.height = `${size}px`;
  lens.style.left = `${left}px`; lens.style.top = `${top}px`;
  const ratio = window.devicePixelRatio || 1;
  const pixels = Math.round(size * ratio);
  if (lensCanvas.width !== pixels || lensCanvas.height !== pixels) lensCanvas.width = lensCanvas.height = pixels;
  lensCtx.setTransform(ratio, 0, 0, ratio, 0, 0);
  lensCtx.fillStyle = '#090b0d'; lensCtx.fillRect(0, 0, size, size);
  lensCtx.imageSmoothingEnabled = false;
  lensCtx.drawImage(canvas, size / 2 - x * 3, size / 2 - y * 3, width * 3, height * 3);
  lens.hidden = false;
}
canvas.addEventListener('pointermove', event => {
  if (event.pointerType === 'touch') return;
  lensPointer = {x: event.clientX, y: event.clientY}; renderMagnifier();
});
canvas.addEventListener('pointerleave', hideMagnifier);
canvas.addEventListener('pointercancel', hideMagnifier);
window.addEventListener('blur', hideMagnifier);
window.addEventListener('resize', hideMagnifier);
new ResizeObserver(hideMagnifier).observe($('stage'));

function pageSize() { return Math.max(1, Math.floor(($('table-wrap').clientHeight - 30) / 48)); }
function renderRows() {
  const size = pageSize(), pages = Math.ceil(currentBoxes.length / size);
  page = Math.min(page, Math.max(0, pages - 1)); $('rows').replaceChildren();
  currentBoxes.slice(page * size, (page + 1) * size).forEach((box, index) => {
    const row = document.createElement('tr');
    const target = document.createElement('td'); target.textContent = `#${page * size + index + 1}`;
    const score = document.createElement('td'); score.textContent = box[4].toFixed(3);
    const position = document.createElement('td');
    position.append(`${box[0].toFixed(0)}, ${box[1].toFixed(0)}`, document.createElement('br'), `${box[2].toFixed(0)}, ${box[3].toFixed(0)}`);
    row.append(target, score, position); $('rows').append(row);
  });
  $('no-results').hidden = Boolean(currentBoxes.length);
  $('no-results').textContent = records.length ? '当前帧未检出目标' : '检测完成后显示目标明细';
  $('detection-total').textContent = `${currentBoxes.length} 个目标`;
  $('page-label').textContent = `${pages ? page + 1 : 0} / ${pages}`;
  $('previous').disabled = page === 0; $('next').disabled = !pages || page >= pages - 1;
}

async function loop(token) {
  const backend = $('backend').value;
  try {
    while (running && !paused && token === generation) {
      $('working').hidden = false;
      let blob = sourceBlob;
      if (isVideo) {
        off.width = source.videoWidth; off.height = source.videoHeight;
        off.getContext('2d').drawImage(source, 0, 0);
        blob = await new Promise(resolve => off.toBlob(resolve, backend === 'h10' ? 'image/png' : 'image/jpeg', .94));
      }
      const response = await fetch(`/api/detect?backend=${backend}&confidence=${$('conf').value}`, {
        method: 'POST', headers: {'Content-Type': blob.type || 'application/octet-stream'}, body: blob
      });
      if (!response.ok) { const error = await response.json(); throw Error(error.detail || response.status); }
      const data = await response.json();
      if (token !== generation) return;
      currentBoxes = data.boxes; page = 0; draw(currentBoxes);
      records.push({frame: records.length + 1, time: isVideo ? source.currentTime : 0, ...data});
      $('count').textContent = data.boxes.length; $('frames').textContent = records.length;
      $('latency').textContent = Number(data.pipeline_ms).toFixed(1);
      $('image-mode').textContent = '检测结果';
      $('save').disabled = false; $('snapshot').disabled = false;
      $('status').textContent = isVideo ? `已完成 ${records.length} 帧 · ${source.currentTime.toFixed(1)} / ${source.duration.toFixed(1)} 秒` : '检测完成，可保存图片或导出结果';
      renderRows();
      if (!isVideo || source.currentTime + .2 >= source.duration || records.length >= 1000) { running = false; break; }
      await new Promise((resolve, reject) => {
        source.onseeked = resolve; source.onerror = reject;
        source.currentTime = Math.min(source.duration - .01, source.currentTime + .2);
      });
    }
  } catch (error) { if (token === generation) { $('error').textContent = `检测失败：${error.message}`; running = false; } }
  finally {
    if (token === generation) {
      $('working').hidden = true; $('start').disabled = running || !source;
      $('pause').disabled = !running || !isVideo; $('stop').disabled = !running;
    }
  }
}

$('backend').onchange = () => { stopCurrent(); resetResults(); if (source) draw([]); $('start').disabled = !source; $('image-mode').textContent = isVideo ? '视频' : '原始图片'; showBackend(); refreshBackends(); };
$('conf').oninput = () => { $('cv').textContent = Number($('conf').value).toFixed(2); };
$('upload').onclick = () => $('file').click();
$('file').onchange = () => { const file = $('file').files[0]; if (file) loadSource(file, file.name); };
$('start').onclick = () => { if (!source) return; stopCurrent(); resetResults(); running = true; $('start').disabled = true; $('pause').disabled = !isVideo; $('stop').disabled = false; $('status').textContent = '正在识别，请稍候'; loop(generation); };
$('pause').onclick = () => { paused = !paused; generation++; $('pause').textContent = paused ? '恢复' : '暂停'; $('working').hidden = paused; $('status').textContent = paused ? '已暂停，点击恢复继续' : '正在继续检测'; if (!paused) loop(generation); };
$('stop').onclick = () => { stopCurrent(); $('start').disabled = !source; $('status').textContent = `已停止，保留 ${records.length} 帧结果`; };
$('previous').onclick = () => { page--; renderRows(); };
$('next').onclick = () => { page++; renderRows(); };
new ResizeObserver(renderRows).observe($('table-wrap'));

function download(blob, name) { const url = URL.createObjectURL(blob), a = document.createElement('a'); a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
$('save').onclick = () => download(new Blob([JSON.stringify({backend: records[0]?.backend, backend_id: records[0]?.backend_id, H10_used: records[0]?.H10_used, frames: records}, null, 2)], {type: 'application/json'}), 'pinp2-detections.json');
$('snapshot').onclick = () => canvas.toBlob(blob => download(blob, 'pinp2-result.png'));
async function fullscreen() { try { if (document.fullscreenElement) await document.exitFullscreen(); else await document.documentElement.requestFullscreen(); } catch (_) {} }
$('fullscreen').onclick = fullscreen;
document.addEventListener('keydown', event => { if (event.key.toLowerCase() === 'f' && !['INPUT', 'SELECT', 'TEXTAREA'].includes(event.target.tagName)) fullscreen(); });
refreshBackends(); loadSamples(); setInterval(refreshBackends, 15000);
