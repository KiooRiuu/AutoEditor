// ═══════════════════════════════════════════
// AutoEditor – Frontend Application (ES6+)
// ═══════════════════════════════════════════

class AutoEditor {
  constructor() {
    /** @type {{id:string, name:string, size:number, type:string, duration:number|null}[]} */
    this.uploadedFiles = [];
    /** @type {any[]} */
    this.jobs = [];
    this.currentTab = 'upload';
    /** @type {WebSocket|null} */
    this.ws = null;
    this.init();
  }

  // ─── Initialization ─────────────────────
  init() {
    this.bindTabs();
    this.setupUploadZone();
    this.setupOptionsPanel();
    this.setupProcessButtons();
    this.setupModal();
    this.setupResultsActions();
    this.loadJobs();
    this.pollJobs();
  }

  // ─── Tab Management ─────────────────────
  bindTabs() {
    document.querySelectorAll('.tab').forEach(btn => {
      btn.addEventListener('click', () => this.switchTab(btn.dataset.tab));
    });
  }

  switchTab(tab) {
    this.currentTab = tab;
    document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.tab === tab));
    document.querySelectorAll('.tab-content').forEach(s => s.classList.toggle('active', s.id === `tab-${tab}`));

    if (tab === 'process') this.renderFileSelectList();
    if (tab === 'results') this.loadJobs();
  }

  // ─── File Upload ────────────────────────
  setupUploadZone() {
    const zone = document.getElementById('upload-zone-video');
    const input = document.getElementById('file-input');

    zone.addEventListener('click', () => input.click());
    input.addEventListener('change', () => { if (input.files.length) this.uploadFiles(input.files); input.value = ''; });

    zone.addEventListener('dragenter', e => { e.preventDefault(); zone.classList.add('drag-over'); });
    zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('drag-over'); });
    zone.addEventListener('dragleave', e => { e.preventDefault(); zone.classList.remove('drag-over'); });
    zone.addEventListener('drop', e => {
      e.preventDefault();
      zone.classList.remove('drag-over');
      if (e.dataTransfer.files.length) this.uploadFiles(e.dataTransfer.files);
    });
  }

  async uploadFiles(fileList) {
    const container = document.getElementById('upload-progress-container');
    const bar = document.getElementById('upload-progress-bar');
    const text = document.getElementById('upload-progress-text');

    container.hidden = false;
    bar.style.width = '0%';
    bar.className = 'progress-fill uploading';
    text.textContent = `Subiendo ${fileList.length} archivo(s)…`;

    const formData = new FormData();
    for (const file of fileList) formData.append('files', file);

    try {
      // Use XMLHttpRequest for upload progress
      const data = await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', '/api/upload');

        xhr.upload.addEventListener('progress', e => {
          if (e.lengthComputable) {
            const pct = Math.round((e.loaded / e.total) * 100);
            bar.style.width = pct + '%';
            text.textContent = `Subiendo… ${pct}%`;
          }
        });

        xhr.addEventListener('load', () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve(JSON.parse(xhr.responseText));
          } else {
            reject(new Error(`Error ${xhr.status}: ${xhr.statusText}`));
          }
        });

        xhr.addEventListener('error', () => reject(new Error('Error de red')));
        xhr.send(formData);
      });

      bar.style.width = '100%';
      bar.className = 'progress-fill complete';
      text.textContent = '¡Subida completada!';

      this.uploadedFiles.push(...data.files);
      this.renderFileList();
      this.showToast(`${data.files.length} archivo(s) subido(s)`, 'success');

      setTimeout(() => { container.hidden = true; }, 2000);
    } catch (err) {
      bar.className = 'progress-fill error';
      bar.style.width = '100%';
      text.textContent = 'Error al subir';
      this.showToast(`Error: ${err.message}`, 'danger');
    }
  }

  renderFileList() {
    // Upload tab list
    const section = document.getElementById('file-list-section');
    const list = document.getElementById('file-list-upload');
    const count = document.getElementById('file-count');

    if (this.uploadedFiles.length === 0) {
      section.hidden = true;
      return;
    }

    section.hidden = false;
    count.textContent = `${this.uploadedFiles.length} archivo(s)`;

    list.innerHTML = this.uploadedFiles.map(f => `
      <div class="file-item" data-id="${f.id}">
        <span class="file-icon">${this.isAudio(f) ? '🎵' : '🎬'}</span>
        <div class="file-info">
          <div class="file-name">${this.escapeHtml(f.name)}</div>
          <div class="file-meta">
            <span>${this.formatSize(f.size)}</span>
            ${f.duration != null ? `<span>${this.formatDuration(f.duration)}</span>` : ''}
            <span>${this.isAudio(f) ? 'Audio' : 'Video'}</span>
          </div>
        </div>
        <div class="file-actions">
          <button class="btn-icon danger" data-delete="${f.id}" title="Eliminar">
            <svg viewBox="0 0 20 20" width="16" height="16" fill="currentColor"><path d="M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z"/></svg>
          </button>
        </div>
      </div>
    `).join('');

    // Event delegation for delete
    list.querySelectorAll('[data-delete]').forEach(btn => {
      btn.addEventListener('click', e => {
        e.stopPropagation();
        this.deleteFile(btn.dataset.delete);
      });
    });

    // Update process tab list if visible
    if (this.currentTab === 'process') this.renderFileSelectList();
  }

  renderFileSelectList() {
    const list = document.getElementById('file-select-list');
    const musicSelect = document.getElementById('music-file');
    const batchBtn = document.getElementById('btn-batch');

    if (this.uploadedFiles.length === 0) {
      list.innerHTML = '<p class="empty-state">No hay archivos subidos. Ve a la pestaña "Subir" primero.</p>';
      batchBtn.hidden = true;
      return;
    }

    const videoFiles = this.uploadedFiles.filter(f => !this.isAudio(f));
    const audioFiles = this.uploadedFiles.filter(f => this.isAudio(f));

    list.innerHTML = videoFiles.map(f => `
      <label class="file-select-item" data-id="${f.id}">
        <input type="checkbox" name="process-file" value="${f.id}">
        <span class="file-icon" style="font-size:1rem">${'🎬'}</span>
        <span class="file-select-name" title="${this.escapeHtml(f.name)}">${this.escapeHtml(f.name)}</span>
      </label>
    `).join('');

    if (videoFiles.length === 0) {
      list.innerHTML = '<p class="empty-state">No hay archivos de video subidos.</p>';
    }

    // Update batch button visibility
    list.querySelectorAll('input[type="checkbox"]').forEach(cb => {
      cb.addEventListener('change', () => {
        const checked = list.querySelectorAll('input:checked').length;
        batchBtn.hidden = checked <= 1;
      });
    });

    // Update music dropdown
    musicSelect.innerHTML = '<option value="">— Sin archivos de audio —</option>';
    audioFiles.forEach(f => {
      musicSelect.innerHTML += `<option value="${f.id}">${this.escapeHtml(f.name)}</option>`;
    });
  }

  async deleteFile(fileId) {
    try {
      await fetch(`/api/files/${fileId}`, { method: 'DELETE' });
      this.uploadedFiles = this.uploadedFiles.filter(f => f.id !== fileId);
      this.renderFileList();
      this.showToast('Archivo eliminado', 'info');
    } catch (err) {
      this.showToast('Error al eliminar archivo', 'danger');
    }
  }

  // ─── Processing Options ─────────────────
  setupOptionsPanel() {
    // Toggle show/hide sub-options
    document.querySelectorAll('.option-body[data-toggle]').forEach(body => {
      const toggleId = body.dataset.toggle;
      const toggle = document.getElementById(toggleId);
      if (!toggle) return;

      const update = () => body.classList.toggle('collapsed', !toggle.checked);
      toggle.addEventListener('change', update);
    });

    // Live slider value updates
    document.querySelectorAll('input[type="range"]').forEach(slider => {
      const label = document.querySelector(`.slider-value[data-for="${slider.id}"]`);
      if (!label) return;

      const update = () => {
        const v = parseFloat(slider.value);
        switch (slider.id) {
          case 'silence-threshold': label.textContent = `${v} dB`; break;
          case 'silence-duration': label.textContent = `${v.toFixed(1)} s`; break;
          case 'highlight-count': label.textContent = `${v}`; break;
          case 'highlight-duration': label.textContent = `${v} s`; break;
          case 'shorts-count': label.textContent = `${v}`; break;
          case 'shorts-duration': label.textContent = `${v} s`; break;
          case 'subtitle-fontsize': label.textContent = `${v} px`; break;
          case 'zoom-intensity': label.textContent = `${v.toFixed(2)}x`; break;
          case 'transition-duration': label.textContent = `${v.toFixed(1)} s`; break;
          case 'music-volume': label.textContent = `${v}%`; break;
          default: label.textContent = v;
        }
      };

      slider.addEventListener('input', update);
    });
  }

  getSelectedOptions() {
    const val = (id) => document.getElementById(id)?.value ?? '';
    const checked = (id) => document.getElementById(id)?.checked ?? false;
    const num = (id) => parseFloat(val(id));

    return {
      remove_silence: checked('opt-silence'),
      silence_threshold_db: num('silence-threshold'),
      min_silence_duration: num('silence-duration'),

      detect_highlights: checked('opt-highlights'),
      highlight_count: num('highlight-count'),
      highlight_duration: num('highlight-duration'),

      create_shorts: checked('opt-shorts'),
      shorts_count: num('shorts-count'),
      shorts_duration: num('shorts-duration'),

      add_subtitles: checked('opt-subtitles'),
      subtitle_font_size: num('subtitle-fontsize'),
      subtitle_color: val('subtitle-color'),
      subtitle_bg: checked('subtitle-bg'),

      apply_zoom: checked('opt-zoom'),
      zoom_intensity: num('zoom-intensity'),
      apply_transitions: checked('opt-transitions'),
      transition_duration: num('transition-duration'),

      background_music_id: val('music-file') || null,
      music_volume: num('music-volume'),

      output_resolution: val('export-resolution'),
      output_format: val('export-format'),
      output_fps: parseInt(val('export-fps'), 10),
    };
  }

  getSelectedFiles() {
    return Array.from(document.querySelectorAll('#file-select-list input[type="checkbox"]:checked'))
      .map(cb => cb.value);
  }

  setupProcessButtons() {
    document.getElementById('btn-process').addEventListener('click', () => this.startProcessing());
    document.getElementById('btn-batch').addEventListener('click', () => this.startProcessing());
  }

  async startProcessing() {
    const fileIds = this.getSelectedFiles();
    if (fileIds.length === 0) {
      return this.showToast('Selecciona al menos un archivo', 'warning');
    }

    const options = this.getSelectedOptions();
    const anyEnabled = options.remove_silence || options.detect_highlights ||
      options.create_shorts || options.add_subtitles || options.apply_zoom ||
      options.apply_transitions || Boolean(options.background_music_id) || Boolean(options.output_resolution);

    if (!anyEnabled) {
      return this.showToast('Selecciona al menos una acción u opción de exportación', 'warning');
    }

    try {
      const res = await fetch('/api/process', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ file_ids: fileIds, options }),
      });

      if (!res.ok) throw new Error(`Error ${res.status}`);
      const data = await res.json();

      this.connectWebSocket(data.job_id);
      this.switchTab('results');
      this.showToast('Procesamiento iniciado', 'success');
    } catch (err) {
      this.showToast(`Error al iniciar procesamiento: ${err.message}`, 'danger');
    }
  }

  // ─── WebSocket ──────────────────────────
  connectWebSocket(jobId) {
    if (this.ws) { try { this.ws.close(); } catch(_) {} }

    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${protocol}//${location.host}/ws/${jobId}`);

    ws.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.type === 'progress') {
          this.updateJobProgress(jobId, msg);
        } else if (msg.type === 'complete') {
          this.loadJobs();
          this.showToast('¡Procesamiento completado!', 'success');
        } else if (msg.type === 'error') {
          this.loadJobs();
          this.showToast(`Error: ${msg.message}`, 'danger');
        }
      } catch (_) {}
    };

    ws.onclose = () => {
      setTimeout(() => this.loadJobs(), 1000);
    };

    ws.onerror = () => {};

    this.ws = ws;
  }

  // ─── Results ────────────────────────────
  setupResultsActions() {
    document.getElementById('btn-refresh-jobs').addEventListener('click', () => this.loadJobs());
  }

  async loadJobs() {
    try {
      const res = await fetch('/api/jobs');
      if (!res.ok) return;
      const data = await res.json();
      this.jobs = data.jobs || [];
      this.renderJobs();
    } catch (_) {}
  }

  renderJobs() {
    const list = document.getElementById('job-list');

    if (this.jobs.length === 0) {
      list.innerHTML = `
        <div class="empty-state-lg">
          <svg viewBox="0 0 48 48" width="64" height="64" fill="none" stroke="currentColor" stroke-width="2">
            <rect x="6" y="6" width="36" height="36" rx="6"/>
            <line x1="16" y1="18" x2="32" y2="18"/>
            <line x1="16" y1="24" x2="32" y2="24"/>
            <line x1="16" y1="30" x2="24" y2="30"/>
          </svg>
          <p>No hay trabajos aún</p>
          <p class="text-secondary">Procesa un video para ver los resultados aquí</p>
        </div>`;
      return;
    }

    list.innerHTML = this.jobs.map(job => {
      const statusMap = {
        queued: { label: 'En cola', cls: 'badge-queued' },
        processing: { label: 'Procesando', cls: 'badge-processing' },
        completed: { label: 'Completado', cls: 'badge-completed' },
        error: { label: 'Error', cls: 'badge-error' },
      };

      const st = statusMap[job.status] || statusMap.queued;
      const pct = job.progress ?? 0;
      const progressCls = job.status === 'completed' ? 'complete'
        : job.status === 'error' ? 'error'
        : job.status === 'processing' ? 'processing'
        : '';

      const fileList = job.output_files || job.results || [];
      const outputs = fileList.map(f => `
        <div class="output-item">
          <div class="output-thumb">🎬</div>
          <div class="output-info">
            <div class="output-name">${this.escapeHtml(f.name)}</div>
            <div class="output-size">${f.size ? this.formatSize(f.size) : ''}</div>
          </div>
          <div class="output-actions">
            <button class="btn btn-sm btn-secondary" onclick="app.openPreview('/api/download/${job.id}/${encodeURIComponent(f.name)}')" title="Vista previa">
              <svg viewBox="0 0 20 20" width="14" height="14" fill="currentColor"><path d="M10 12a2 2 0 100-4 2 2 0 000 4z"/><path fill-rule="evenodd" d="M.458 10C1.732 5.943 5.522 3 10 3s8.268 2.943 9.542 7c-1.274 4.057-5.064 7-9.542 7S1.732 14.057.458 10zM14 10a4 4 0 11-8 0 4 4 0 018 0z" clip-rule="evenodd"/></svg>
            </button>
            <button class="btn btn-sm btn-primary" onclick="app.downloadFile('${job.id}','${this.escapeHtml(f.name)}')" title="Descargar">
              <svg viewBox="0 0 20 20" width="14" height="14" fill="currentColor"><path d="M10 2a1 1 0 011 1v5.586l2.293-2.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 111.414-1.414L9 8.586V3a1 1 0 011-1zM4 14a1 1 0 011 1v1a1 1 0 001 1h8a1 1 0 001-1v-1a1 1 0 112 0v1a3 3 0 01-3 3H6a3 3 0 01-3-3v-1a1 1 0 011-1z"/></svg>
            </button>
          </div>
        </div>
      `).join('');

      return `
        <div class="job-card" data-job="${job.id}" id="job-${job.id}">
          <div class="job-card-header" onclick="app.toggleJobCard('${job.id}')">
            <div class="job-card-left">
              <span class="job-card-name">${this.escapeHtml(job.name || job.id)}</span>
              <span class="badge ${st.cls}"><span class="badge-dot"></span>${st.label}</span>
            </div>
            <div class="job-card-right">
              <button class="btn-icon danger" onclick="event.stopPropagation(); app.deleteJob('${job.id}')" title="Eliminar">
                <svg viewBox="0 0 20 20" width="14" height="14" fill="currentColor"><path d="M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z"/></svg>
              </button>
              <svg class="job-expand-arrow" viewBox="0 0 20 20" width="16" height="16" fill="currentColor"><path fill-rule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clip-rule="evenodd"/></svg>
            </div>
          </div>
          ${(job.status === 'processing' || job.status === 'queued') ? `
          <div class="job-card-progress">
            <div class="job-progress-info">
              <span>${job.stage || ''}</span>
              <span>${pct}%</span>
            </div>
            <div class="progress-bar">
              <div class="progress-fill ${progressCls}" style="width:${pct}%"></div>
            </div>
          </div>` : ''}
          <div class="job-card-body">
            ${outputs.length ? `
            <div class="job-outputs">
              <div class="job-outputs-title">Archivos generados (${fileList.length})</div>
              ${outputs}
            </div>` : '<div class="job-outputs"><p class="empty-state">Sin archivos de salida</p></div>'}
          </div>
        </div>`;
    }).join('');
  }

  toggleJobCard(jobId) {
    const card = document.getElementById(`job-${jobId}`);
    if (card) card.classList.toggle('expanded');
  }

  updateJobProgress(jobId, msg) {
    const card = document.getElementById(`job-${jobId}`);
    if (!card) return;

    // Update progress bar
    const fill = card.querySelector('.progress-fill');
    const info = card.querySelector('.job-progress-info');
    if (fill) fill.style.width = `${msg.progress || 0}%`;
    if (info) {
      info.querySelector('span:first-child').textContent = msg.stage || '';
      info.querySelector('span:last-child').textContent = `${msg.progress || 0}%`;
    }
  }

  downloadFile(jobId, filename) {
    window.open(`/api/download/${jobId}/${encodeURIComponent(filename)}`, '_blank');
  }

  async deleteJob(jobId) {
    try {
      await fetch(`/api/jobs/${jobId}`, { method: 'DELETE' });
      this.loadJobs();
      this.showToast('Trabajo eliminado', 'info');
    } catch (err) {
      this.showToast('Error al eliminar trabajo', 'danger');
    }
  }

  // ─── Video Preview Modal ────────────────
  setupModal() {
    const modal = document.getElementById('preview-modal');
    const player = document.getElementById('preview-player');
    const closeBtn = document.getElementById('modal-close-btn');

    closeBtn.addEventListener('click', () => this.closePreview());
    modal.addEventListener('click', (e) => {
      if (e.target === modal) this.closePreview();
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && !modal.hidden) this.closePreview();
    });
  }

  openPreview(videoUrl) {
    const modal = document.getElementById('preview-modal');
    const player = document.getElementById('preview-player');
    player.src = videoUrl;
    modal.hidden = false;
    player.play().catch(() => {});
  }

  closePreview() {
    const modal = document.getElementById('preview-modal');
    const player = document.getElementById('preview-player');
    player.pause();
    player.src = '';
    modal.hidden = true;
  }

  // ─── Toast Notifications ────────────────
  showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    const icons = { success: '✅', warning: '⚠️', danger: '❌', info: 'ℹ️' };

    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.innerHTML = `<span class="toast-icon">${icons[type] || icons.info}</span><span>${this.escapeHtml(message)}</span>`;

    container.appendChild(toast);

    setTimeout(() => {
      toast.classList.add('removing');
      toast.addEventListener('animationend', () => toast.remove());
    }, 4000);
  }

  // ─── Polling Fallback ───────────────────
  pollJobs() {
    setInterval(() => {
      if (this.jobs.some(j => j.status === 'processing' || j.status === 'queued')) {
        this.loadJobs();
      }
    }, 3000);
  }

  // ─── Utilities ──────────────────────────
  isAudio(file) {
    return file.type?.startsWith('audio') || /\.(mp3|wav|aac|ogg|flac|m4a)$/i.test(file.name);
  }

  formatSize(bytes) {
    if (bytes == null) return '';
    const units = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    let size = bytes;
    while (size >= 1024 && i < units.length - 1) { size /= 1024; i++; }
    return `${size.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  formatDuration(seconds) {
    if (seconds == null) return '';
    const s = Math.round(seconds);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = s % 60;
    const pad = n => String(n).padStart(2, '0');
    return h > 0 ? `${h}:${pad(m)}:${pad(sec)}` : `${m}:${pad(sec)}`;
  }

  escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }
}

// ─── Initialize ───────────────────────────
let app;
document.addEventListener('DOMContentLoaded', () => {
  app = new AutoEditor();
  window.app = app;
});
