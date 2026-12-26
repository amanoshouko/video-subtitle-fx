import '@spectrum-web-components/theme/sp-theme.js';
import '@spectrum-web-components/theme/theme-dark.js';
import '@spectrum-web-components/theme/scale-medium.js';
import '@spectrum-web-components/button/sp-button.js';
import '@spectrum-web-components/action-button/sp-action-button.js';
import '@spectrum-web-components/action-group/sp-action-group.js';
import '@spectrum-web-components/split-view/sp-split-view.js';
import '@spectrum-web-components/number-field/sp-number-field.js';
import '@spectrum-web-components/slider/sp-slider.js';
import '@spectrum-web-components/switch/sp-switch.js';
import '@spectrum-web-components/search/sp-search.js';
import '@spectrum-web-components/accordion/sp-accordion.js';
import '@spectrum-web-components/accordion/sp-accordion-item.js';
import '@spectrum-web-components/status-light/sp-status-light.js';
import '@spectrum-web-components/textfield/sp-textfield.js';
import '@spectrum-web-components/field-label/sp-field-label.js';
import '@spectrum-web-components/tooltip/sp-tooltip.js';
import '@spectrum-web-components/picker/sp-picker.js';
import '@spectrum-web-components/menu/sp-menu-item.js';
import './style.css';
import { ask, confirmAction, installHints, installPickerKeyboard } from './workbench';
import { type Settings, type Field, type Cue, type Project, type Style, type Init, clone, clamp, formatTime as fmt, timecode as tc, movementBounds, trimBounds, trimAt, snapInterval, splitCue, pasteAt, withProjectOffset } from './model';
import { api } from './api';
type Control = HTMLElement & {
    value: string | number;
    checked: boolean;
    disabled: boolean;
    selected: boolean;
};
const el = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const ctl = (id: string) => el<Control>(id);
const text = (id: string, v: string) => el(id).textContent = v;
const status = (s: string) => { text('status', s); el('status').toggleAttribute('data-error', /失败|错误|无法|异常/.test(s)); };
const click = (id: string, fn: () => void) => el(id).addEventListener('click', fn);
const listen = (id: string, event: string, fn: (e: Event) => void) => el(id).addEventListener(event, fn);
let project: Project;
let styles: Style[] = [];
let selectedId = '';
let now = 1.25, playing = false, loop = false, checker = false, zoom = 1;
let lastWall = 0, lastRender = 0, raf = 0, stateVersion = 0, previewURL = '', mediaURL = '', pending = false, busy = false;
let gallerySelected = '', activeStyle = '', activeAbort: AbortController | null = null, galleryTimer = 0, hoverGeneration = 0, category = '全部';
type HistoryEntry = { project: Project; selectedId: string; selectedIds: string[]; now: number; charFirst: number | null; };
let undoStack: HistoryEntry[] = [], redoStack: HistoryEntry[] = [];
let schema: [
    string,
    Field[]
][] = [];
let defaults: Settings = {}, styleDefaults: Record<string, Settings> = {}, stylePatches: Record<string, Settings> = {};
let globalScope = false, snap = true;
let fileHandle: any = null, projectDirty = false, saveBusy = false, projectEpoch = 0, editRevision = 0;
let outputToken = '', outputPath = '', recoveryBusy = false, recoveryRevision = -1;
let monitorBounds: number[] | null = null, boundsCue = '', boundsTime = -1;
let selectedIds = new Set<string>(), sharedScope = '', copiedStyle: Settings | null = null, copiedSegment: {
    cues: Cue[];
    start: number;
    end: number;
} | null = null, regionLoop = false, charTapping = false, charFirst: number | null = null;
let mediaToken = '', mediaDuration = 0, exportId = '', exportBusy = false, exportReady = false, exportTimer = 0;
let exportStarting = false, exportCancelRequested = false, exportCancelling = false;
let proxyPending=false, proxyFailed=false, mediaStillURL='', stillPending=false, stillSeq=0;
let waveform: number[] = [], onsets: number[] = [], waveStep = .01, tapping = false, tapBusy = false;
const video = el<HTMLVideoElement>('video');
const overlay = el<HTMLImageElement>('overlay');
const chosen = () => project.cues.find(c => c.id === selectedId);
const projectOffset = () => Number(project.globalSettings?.offset || 0);
const overlap = () => Number(project.globalSettings?.overlap ?? .12);
const styleBy = (name: string) => styles.find(s => s.name === name);
const getURL = (name: string, frame: number) => '/api/gallery?name=' + encodeURIComponent(name) + '&frame=' + frame;
const setDisabled = (id: string, disabled: boolean) => { ctl(id).disabled = disabled; };
const setControl = (id: string, v: string | number) => { (ctl(id) as any).value = v; };
const setChecked = (id: string, v: boolean) => { ctl(id).checked = v; };
function captureHistory(): HistoryEntry { return {project: clone(project), selectedId, selectedIds: [...selectedIds], now, charFirst}; }
function restoreHistory(entry: HistoryEntry) {
    const keepTapClock=(tapping||charTapping)&&playing; const liveTime=mediaURL&&!video.paused?video.currentTime:now;
    const currentMedia = {videoPath: project.videoPath, width: project.width, height: project.height, fps: project.fps};
    project = entry.project;
    if (mediaToken) {
        Object.assign(project, currentMedia);
        project.duration = Math.max(mediaDuration, ...project.cues.map(c => c.end));
    }
    selectedId = entry.selectedId;
    selectedIds = new Set(entry.selectedIds);
    charFirst = entry.charFirst;
    now = keepTapClock?liveTime:entry.now;
    stateVersion++;
    markDirty();
    renderAll();
    if(!keepTapClock)setTime(now);
}
function undoMark() { undoStack.push(captureHistory()); if (undoStack.length > 80) undoStack.shift(); redoStack = []; updateUndo(); }
function updateUndo() { setDisabled('undo', !undoStack.length); setDisabled('redo', !redoStack.length); }
function markDirty() { editRevision++; projectDirty = true; text('save-state', '未保存'); }
function change(fn: () => void, msg = '已修改本句') { undoMark(); fn(); stateVersion++; markDirty(); renderAll(); status(msg); }
function doUndo() { if (undoStack.length) { redoStack.push(captureHistory()); restoreHistory(undoStack.pop()!); status('撤销完成'); } }
function doRedo() { if (redoStack.length) { undoStack.push(captureHistory()); restoreHistory(redoStack.pop()!); status('重做完成'); } }
function select(id: string, seek = false, e?: MouseEvent | KeyboardEvent) {
    const old = selectedId;
    if (e?.shiftKey && old) {
        const a = project.cues.findIndex(c => c.id === old), b = project.cues.findIndex(c => c.id === id);
        selectedIds = new Set(project.cues.slice(Math.min(a, b), Math.max(a, b) + 1).map(c => c.id));
        selectedId = id;
    } else if (e?.ctrlKey || e?.metaKey) {
        if (selectedIds.has(id)) {
            selectedIds.delete(id);
            selectedId = selectedIds.has(old) ? old : [...selectedIds][0] || '';
        } else {
            selectedIds.add(id);
            selectedId = id;
        }
    } else {
        selectedId = id;
        selectedIds = new Set([id]);
    }
    const c = chosen();
    if (seek && c) setTime(c.start + Math.min(.6, (c.end - c.start) / 2));
    for (const clip of document.querySelectorAll<HTMLElement>('#cue-track .clip, #cue-list .cue[data-cue-id]')) {
        const id = clip.dataset.cueId!;
        clip.classList.toggle('active', id === selectedId);
        clip.classList.toggle('selected', id !== selectedId && selectedIds.has(id));
        if (clip.classList.contains('cue')) clip.setAttribute('aria-pressed', String(selectedIds.has(id)));
    }
    renderInspector(); updateMonitorEdit(); requestRender();
}
const targets = () => project.cues.filter(c => selectedIds.has(c.id) || (selectedIds.size === 0 && c.id === selectedId));
function renderAll() { selectedIds = new Set([...selectedIds].filter(id => project.cues.some(c => c.id === id))); if (!selectedIds.has(selectedId)) selectedId = [...selectedIds][0] || ''; now = clamp(now, 0, project.duration); renderList(); renderTimeline(); renderInspector(); updateMeta(); updateUndo(); requestRender(); }
function renderList() {
    const list = el('cue-list');
    list.replaceChildren();
    const q = String(ctl('cue-search').value || '').trim().toLowerCase();
    project.cues.forEach((c, i) => {
        if (q && !c.text.toLowerCase().includes(q) && !c.card.toLowerCase().includes(q))
            return;
        const card = document.createElement('div');
        card.dataset.cueId = c.id;
        card.className = 'cue' + (c.id === selectedId ? ' active' : selectedIds.has(c.id) ? ' selected' : '');
        card.tabIndex = 0;
        card.setAttribute('role', 'button');
        card.setAttribute('aria-pressed', String(selectedIds.has(c.id)));
        const idx = document.createElement('span');
        idx.className = 'cue-index';
        idx.textContent = String(i + 1).padStart(2, '0');
        const main = document.createElement('div');
        main.className = 'cue-main';
        const title = document.createElement('div');
        title.className = 'cue-text';
        title.textContent = c.text || '（空字幕）';
        const time = document.createElement('div');
        time.className = 'cue-time';
        time.textContent = fmt(c.start) + ' – ' + fmt(c.end);
        const style = document.createElement('div');
        style.className = 'cue-style';
        style.textContent = c.card;
        main.append(title, time, style);
        card.append(idx, main);
        card.addEventListener('click', e => select(c.id, false, e));
        card.addEventListener('dblclick', () => select(c.id, true));
        card.addEventListener('contextmenu', e => { e.preventDefault(); if (!selectedIds.has(c.id))
            select(c.id, false); showOperations(); });
        card.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            select(c.id, true);
        } });
        list.append(card);
    });
    for (const row of project.untimedRows || []) {
        if (q && !row.text.toLowerCase().includes(q))
            continue;
        const card = document.createElement('div');
        card.className = 'cue untimed';
        const idx = document.createElement('span');
        idx.className = 'cue-index';
        idx.textContent = '—';
        const main = document.createElement('div');
        main.className = 'cue-main';
        const title = document.createElement('div');
        title.className = 'cue-text';
        title.textContent = row.text;
        const time = document.createElement('div');
        time.className = 'cue-time';
        time.textContent = '待点拍';
        main.append(title, time);
        card.append(idx, main);
        list.append(card);
    }
    if (!list.childElementCount) list.textContent = q ? '没有匹配的字幕' : '导入 TXT 或点击 ＋ 添加字幕';
    text('cue-count', project.cues.length + ' 句' + (project.untimed ? ' · ' + project.untimed + ' 待点拍' : ''));
    setDisabled('tap-mode', !project.untimed && !tapping);
}
function renderInspector() {
    const c = chosen();
    ['size', 'opacity', 'pos-x', 'pos-y', 'cue-text', 'position-slider', 'cue-start', 'cue-end', 'kana'].forEach(id => setDisabled(id, !c));
    if (!c) {
        text('selected-label', '未选择');
        text('selected-time', '');
        renderAdvanced();
        return;
    }
    const index = project.cues.indexOf(c) + 1;
    text('selected-label', targets().length > 1 ? '已选 ' + targets().length + ' 句' : '第 ' + String(index).padStart(2, '0') + ' / ' + project.cues.length + ' 句');
    text('selected-time', fmt(c.start) + '—' + fmt(c.end));
    setControl('cue-text', c.text);
    setControl('size', c.size);
    setControl('opacity', c.opacity);
    setControl('pos-x', Math.round(c.x * 100));
    setControl('pos-y', Math.round(c.y * 100));
    setControl('position-slider', Math.round(c.y * 100));
    setControl('cue-start', c.start);
    setControl('cue-end', c.end);
    setChecked('kana', c.kana !== false);
    const col = c.color || hex(c.settings?.ink || styleDefaults[c.card]?.ink || [255, 255, 255]);
    el<HTMLInputElement>('color').value = col;
    text('color-text', col.toUpperCase());
    text('current-style', targets().length > 1 && targets().some(v => v.card !== c.card) ? '混合样式' : c.card);
    const s = styleBy(c.card);
    if (s)
        el<HTMLImageElement>('style-still').src = getURL(s.name, s.still);
    else {const font=c.settings?.font_label||project.globalSettings?.font_label||defaults.font_label;el<HTMLImageElement>('style-still').src='/api/font-sample?label='+encodeURIComponent(String(font));}
    renderAdvanced();
}
function renderTimeline() {
    cancelGesture?.();
    const tr = el('track-content');
    tr.style.width = 'calc((100% - 100px) * ' + zoom + ')';
    const ruler = el('ruler');
    ruler.replaceChildren();
    const step = project.duration > 120 ? Math.ceil(project.duration / 12) : project.duration > 30 ? 5 : project.duration > 12 ? 2 : 1;
    for (let t = 0; t <= project.duration + 0.001; t += step) {
        const tick = document.createElement('div');
        tick.className = 'tick';
        tick.style.left = (t / project.duration * 100) + '%';
        const cap = document.createElement('span');
        cap.textContent = fmt(t).split('.')[0];
        tick.append(cap);
        ruler.append(tick);
    }
    const lane = el('cue-track');
    lane.replaceChildren();
    for (const c of project.cues) {
        const clip = document.createElement('button');
        clip.type = 'button';
        clip.dataset.cueId = c.id;
        clip.hidden = c.end <= 0;
        clip.className = 'clip' + (selectedId === c.id ? ' active' : selectedIds.has(c.id) ? ' selected' : '');
        clip.textContent = c.text;
        clip.title = c.text + ' · ' + fmt(c.start) + '–' + fmt(c.end);
        clip.style.left = c.start / project.duration * 100 + '%';
        clip.style.width = (c.end - c.start) / project.duration * 100 + '%';
        for (const edge of ['left', 'right'] as const) {
            const handle = document.createElement('span');
            handle.className = 'trim-' + edge;
            handle.title = edge === 'left' ? '调整入点' : '调整出点';
            handle.addEventListener('pointerdown', e => dragClip(e, c, lane, edge));
            clip.append(handle);
        }
        clip.addEventListener('click', e => select(c.id, false, e));
        clip.addEventListener('contextmenu', e => { e.preventDefault(); if (!selectedIds.has(c.id))
            select(c.id, false); showOperations(); });
        clip.addEventListener('dblclick', () => { select(c.id, true); ctl('cue-text').focus(); });
        clip.addEventListener('pointerdown', e => dragClip(e, c, lane));
        lane.append(clip);
    }
    el('track-content').querySelector('.work-range')?.remove();
    const range = project.native?.music?.range;
    if (range?.every((v: any) => typeof v === 'number') && range[1] > range[0]) {
        const node = document.createElement('div');
        node.className = 'work-range';
        node.style.left = range[0] / project.duration * 100 + '%';
        node.style.width = (range[1] - range[0]) / project.duration * 100 + '%';
        el('track-content').append(node);
    }
    const marks = project.native?.music?.markers || [];
    for (const m of marks) {
        if (m.time >= 0 && m.time <= project.duration) {
            const tick = document.createElement('div');
            tick.className = 'track-marker';
            tick.style.left = m.time / project.duration * 100 + '%';
            const label = document.createElement('span');
            label.textContent = m.label;
            tick.append(label);
            tick.addEventListener('click', e => { e.stopPropagation(); setTime(m.time); });
            tick.addEventListener('contextmenu', async e => { e.preventDefault(); e.stopPropagation(); const name = await ask('重命名段落（留空删除）', m.label); if (name === null)
                return; change(() => { if (name.trim())
                m.label = name.trim().slice(0, 48);
            else
                music().markers = music().markers.filter((v: any) => v !== m); }, '段落已更新'); });
            ruler.append(tick);
        }
    }
    drawWave();
    updatePlayhead();
}
function seekFromEvent(e: MouseEvent) { const b = el('track-content').getBoundingClientRect(); setTime(Math.round(clamp((e.clientX - b.left) / b.width, 0, 1) * project.duration * project.fps) / project.fps); }
function updatePlayhead() { el('playhead').style.left = (now / project.duration * 100) + '%'; text('timecode', tc(now, project.fps)); updateMonitorEdit(); }
function syncOffset() {
    const value = projectOffset();
    setControl('project-offset', value);
    setDisabled('reset-offset', value === 0);
    el('project-offset').parentElement!.classList.toggle('has-offset', value !== 0);
    const early = project.cues.filter(c => c.start < 0).length;
    const late = mediaDuration ? project.cues.filter(c => c.end > mediaDuration + .0005).length : 0;
    const warnings = [early && early + ' 句从零秒前开始', late && late + ' 句超出素材结尾'].filter(Boolean);
    text('timeline-status', warnings.join(' · ') || '拖动字幕块可改时间 · 工程偏移正数推迟，负数提前');
}
function applyOffset(value: number) {
    const offset = Math.round(clamp(value, -3600, 3600) * 1000) / 1000;
    if (!Number.isFinite(offset) || offset === projectOffset()) return syncOffset();
    if (tapping || charTapping || tapBusy) {
        syncOffset();
        return status('请先结束点拍，再调整工程时间偏移');
    }
    try {
        const shifted = withProjectOffset(project, offset, mediaDuration);
        const label = offset === 0 ? '工程时间偏移已归零' : '全部字幕相对原始打点' + (offset > 0 ? '推迟 ' : '提前 ') + Math.abs(offset).toFixed(3) + ' 秒';
        change(() => { project = shifted; }, label);
    } catch (err) {
        syncOffset();
        status(String(err));
    }
}
function updateMeta() {
    const fps = Number(project.fps.toFixed(3)) + ' fps';
    text('media-meta', project.width + ' × ' + project.height + ' · ' + fps + ' · 透明预览');
    text('timeline-info', project.duration.toFixed(2) + ' 秒 · ' + fps);
    syncOffset();
    el('stage').style.aspectRatio = project.width + ' / ' + project.height;
    sizeStage();
    updatePlayhead();
}
type Splitter = HTMLElement & {
    splitterPos: number;
};
function fitWorkspace() {
    const outer = document.querySelector<Splitter>('.workspace'), left = document.querySelector<Splitter>('.upper > sp-split-view'), inner = document.querySelector<Splitter>('.main-panes > sp-split-view');
    if (!outer || !left || !inner)
        return;
    const width = el('monitor').closest('.workbench')!.clientWidth, height = outer.clientHeight;
    if (!width || !height)
        return;
    const leftWidth = width < 1120 ? 190 : 244, rightWidth = width < 1120 ? 270 : Math.min(360, Math.round(width * .25));
    outer.splitterPos = Math.max(360, Math.round(height * .68));
    left.splitterPos = leftWidth;
    inner.splitterPos = Math.max(330, width - leftWidth - rightWidth - 6);
}
function sizeStage() { const m = el('monitor'); const stage = el('stage'); const w = m.clientWidth - 48, h = m.clientHeight - 40; if (w > 0 && h > 0) {
    const r = project.width / project.height;
    stage.style.width = Math.floor(Math.min(w, h * r)) + 'px';
    stage.style.height = Math.floor(Math.min(h, w / r)) + 'px';
} }
function requestRender() { pending = true; if (!busy)
    void pump(); }
async function pump() {
    if (!pending || busy)
        return;
    pending = false;
    busy = true;
    const t = now, v = stateVersion, requestedId = selectedId, start = performance.now();
    const snapshot = { width: project.width, height: project.height, fps: project.fps, duration: project.duration, cues: clone(dragPreview || project.cues) };
    try {
        const resp = await fetch('/api/frame', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project: snapshot, time: t, selected: playing ? '' : requestedId }) });
        if (!resp.ok) {
            const d = await resp.json();
            throw new Error(d.error);
        }
        const blob = await resp.blob();
        if (v === stateVersion) {
            const rawBounds = resp.headers.get('X-Subtitle-Bounds');
            monitorBounds = rawBounds ? JSON.parse(rawBounds) : null;
            boundsCue = requestedId;
            boundsTime = t;
            const url = URL.createObjectURL(blob);
            const prev = previewURL;
            previewURL = url;
            overlay.src = url;
            if (prev)
                URL.revokeObjectURL(prev);
            text('frame-status', '真实渲染 ' + Math.round(performance.now() - start) + ' ms · 本地 Python · v0.7.5 工作台');
            updateMonitorEdit();
        }
    }
    catch (e) {
        status('预览失败：' + String(e));
    }
    finally {
        busy = false;
        if (pending)
            void pump();
    }
}
function setTime(t: number) { now = clamp(t, 0, project.duration); if (mediaURL && Number.isFinite(video.duration))video.currentTime=Math.min(now,video.duration);if(proxyPending||proxyFailed)void requestStill(); updatePlayhead(); requestRender(); }
function togglePlay() { if(!playing&&(proxyPending||proxyFailed)){status(proxyPending?'兼容预览代理正在生成，可继续静帧编辑':'此素材代理生成失败，请更换可预览格式');return}playing = !playing; updateMonitorEdit(); ctl('play').selected = playing; el('play-icon').textContent = playing ? 'Ⅱ' : '▶'; if (playing) {
    if (now >= project.duration - .01)
        setTime(0);
    if (mediaURL)
        void video.play().catch(() => { });
    lastWall = performance.now();
    raf = requestAnimationFrame(tick);
}
else {
    cancelAnimationFrame(raf);
    video.pause();
    requestRender();
} }
function tick(wall: number) {
    if (!playing)
        return;
    const dt = (wall - lastWall) / 1000;
    lastWall = wall;
    now += Math.min(.15, dt);
    if (mediaURL && !video.paused)
        now = video.currentTime;
    const c = chosen();
    const bounds = project.native?.music?.range;
    if (regionLoop && bounds?.every((v: any) => typeof v === 'number') && now >= bounds[1])
        setTime(bounds[0]);
    else if (loop && c && c.end > 0 && now >= c.end) {
        setTime(c.start);
    }
    if (now >= project.duration) {
        setTime(project.duration);
        togglePlay();
        return;
    }
    updatePlayhead();
    if (wall - lastRender > 56) {
        lastRender = wall;
        requestRender();
    }
    raf = requestAnimationFrame(tick);
}
function updateNumber(id: string, key: keyof Cue, convert: (v: number) => number = v => v) { listen(id, 'change', () => { let c = chosen(), v = Number(ctl(id).value); if (!c || !Number.isFinite(v))
    return; let value = convert(v); const map: Record<string, string> = { size: 'size', opacity: 'opacity', x: 'pos_x', y: 'pos_y' }; change(() => { for (const row of targets())
    setCueField(row, map[key] || key, String(value)); }); }); }
function stopStyle() { hoverGeneration++; window.clearTimeout(galleryTimer); activeAbort?.abort(); activeAbort = null; const prev = activeStyle; activeStyle = ''; if (prev) {
    const s = styleBy(prev);
    const card = Array.from(el('gallery-grid').querySelectorAll<HTMLElement>('.gallery-card')).find(c => c.dataset.style === prev);
    if (card && s) {
        card.classList.remove('animating');
        const img = card.querySelector('img')!;
        const old = img.dataset.blob;
        img.removeAttribute('data-blob');
        img.src = getURL(s.name, s.still);
        if (old)
            URL.revokeObjectURL(old);
    }
} }
function startStyle(s: Style, card: HTMLElement) {
    if (activeStyle === s.name)
        return;
    stopStyle();
    activeStyle = s.name;
    card.classList.add('animating');
    const img = card.querySelector('img')!;
    const start = performance.now(), generation = hoverGeneration;
    const run = async () => {
        if (activeStyle !== s.name || generation !== hoverGeneration)
            return;
        const frame = Math.min(Math.round(s.duration * 18), Math.floor(((performance.now() - start) / 1000 % (s.duration + .18)) * 18));
        let abort = new AbortController();
        activeAbort = abort;
        try {
            const result = await fetch(getURL(s.name, frame), { signal: abort.signal });
            if (!result.ok)
                throw Error('preview');
            const blob = await result.blob();
            if (activeStyle === s.name && generation === hoverGeneration && !abort.signal.aborted) {
                const url = URL.createObjectURL(blob), old = img.dataset.blob;
                img.src = url;
                img.dataset.blob = url;
                if (old)
                    URL.revokeObjectURL(old);
            }
        }
        catch { }
        finally {
            if (activeStyle === s.name && generation === hoverGeneration) {
                galleryTimer = window.setTimeout(run, 35);
            }
        }
    };
    void run();
}
function chooseStyle(name: string) { gallerySelected = name; text('gallery-selected', '已选择：' + name + ' · 确认套用范围'); setDisabled('gallery-apply', !chosen() && ctl('gallery-scope').value !== 'global'); for (const card of el('gallery-grid').querySelectorAll<HTMLElement>('.gallery-card')) {
    card.classList.toggle('selected', card.dataset.style === name);
    card.setAttribute('aria-pressed', String(card.dataset.style === name));
} }
function renderGallery() {
    stopStyle();
    const grid = el('gallery-grid');
    grid.replaceChildren();
    for (const item of el('category').querySelectorAll<Control>('sp-action-button'))
        item.selected = item.dataset.category === category;
    const q = String(ctl('style-search').value || '').toLowerCase();
    for (const s of styles) {
        if (category !== '全部' && s.category !== category)
            continue;
        if (q && !(s.name + s.description).toLowerCase().includes(q))
            continue;
        const card = document.createElement('button');
        card.type = 'button';
        card.className = 'gallery-card' + (gallerySelected === s.name ? ' selected' : '');
        card.dataset.style = s.name;
        card.setAttribute('aria-pressed', String(gallerySelected === s.name));
        card.setAttribute('aria-label', s.name + ' · ' + s.description);
        const sample = document.createElement('div');
        sample.className = 'gallery-sample';
        sample.style.background = 'radial-gradient(ellipse at 30% 26%,' + s.light + ',' + s.dark + ' 82%)';
        const img = document.createElement('img');
        img.src = getURL(s.name, s.still);
        img.alt = s.name + ' 字幕预览';
        const badge = document.createElement('span');
        badge.className = 'preview-badge';
        badge.textContent = '▶ 实时预览';
        sample.append(img, badge);
        const label = document.createElement('div');
        label.className = 'card-text';
        const title = document.createElement('strong');
        title.textContent = s.name;
        const desc = document.createElement('small');
        desc.textContent = s.description;
        label.append(title, desc);
        card.append(sample, label);
        card.addEventListener('pointerenter', () => startStyle(s, card));
        card.addEventListener('pointerleave', stopStyle);
        card.addEventListener('focus', () => startStyle(s, card));
        card.addEventListener('blur', stopStyle);
        card.addEventListener('click', () => chooseStyle(s.name));
        grid.append(card);
    }
    if (!grid.childElementCount) grid.textContent = '没有匹配的风格，请更换分类或关键词。';
}
const dialog = el<HTMLDialogElement>('gallery-dialog');
function showGallery() { if (playing)
    togglePlay(); gallerySelected = ''; ctl('gallery-scope').value = globalScope ? 'global' : 'cue'; category = '全部'; setControl('style-search', ''); text('gallery-selected', '尚未选择'); setDisabled('gallery-apply', true); renderGallery(); dialog.showModal(); }
function closeGallery() { stopStyle(); dialog.close(); }
function download(blob: Blob, filename: string) { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = filename; a.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); }
function showSnap(t: number | null) { let node = el('snap-guide'); if (t === null) {
    node?.remove();
    return;
} if (!node) {
    node = document.createElement('div');
    node.id = 'snap-guide';
    node.className = 'snap-line';
    el('track-content').append(node);
} node.style.left = t / project.duration * 100 + '%'; }
const mergedSettings = (c: Cue): Settings => ({ ...clone(c.settings || styleDefaults[c.card] || defaults), size: String(c.size), pos_x: String(c.x), pos_y: String(c.y), opacity: String(c.opacity), kana: c.kana !== false, ...(c.color ? { ink: rgb(c.color) } : {}) });
function rgb(value: string) { return [1, 3, 5].map(i => parseInt(value.slice(i, i + 2), 16)); }
function hex(value: number[]) { return '#' + value.map(v => Number(v).toString(16).padStart(2, '0')).join(''); }
function setCueField(c: Cue, key: string, value: any, inherit = false) { c.settings = mergedSettings(c); c.settings[key] = value; if (!inherit) {
    c.inherits = c.inherits?.filter(v => v !== key);
    c.sharedInherits = c.sharedInherits?.filter(v => v !== key);
} if (key === 'size')
    c.size = Number(value); if (key === 'style') {
    if (value === 'D' && ['打字', '大字'].includes(c.settings.motion))
        c.settings.motion = '书写';
    if (value !== 'D' && value !== 'M')
        c.settings.motion = '静态';
    c.card = value === 'D' ? '手写' : value === 'M' ? '常规字幕' : value + ' 兼容样式';
} if (key === 'pos_x')
    c.x = Number(value); if (key === 'pos_y')
    c.y = Number(value); if (key === 'opacity')
    c.opacity = Number(value); if (key === 'kana')
    c.kana = value; if (key === 'ink')
    c.color = hex(value); if (key === 'motion' && value === '大字') {
    c.size = Math.min(c.size, 90);
    c.settings.size = String(c.size);
    c.settings.out_motion = '切出';
} }
const basics: Field[] = [['size', '字号', 'number', 8, 400, 1], ['pos_x', '水平位置', 'number', 0, 1, .01], ['pos_y', '垂直位置', 'number', 0, 1, .01], ['opacity', '不透明度 %', 'number', 0, 100, 1], ['ink', '主色', 'color'], ['kana', '缺字转假名', 'bool']];
function renderAdvanced() {
    const c = chosen(), area = el('advanced-fields');
    const previous = new Map([...area.querySelectorAll('sp-accordion-item')].map(item => [item.dataset.group, item.open]));
    const active = document.activeElement;
    const focused = active && area.contains(active) ? (active.closest('sp-picker') ?? active).id : '';
    const scroll = area.parentElement!;
    const top = scroll.scrollTop;
    area.replaceChildren();
    el('quick-fields').hidden = globalScope || !!sharedScope;
    el('cue-kana-note').hidden = globalScope || !!sharedScope;
    el('scope-cue').classList.toggle('scope-active', !globalScope && !sharedScope);
    el('scope-global').classList.toggle('scope-active', globalScope);
    el('scope-verse').classList.toggle('scope-active', sharedScope === '主歌');
    el('scope-chorus').classList.toggle('scope-active', sharedScope === '副歌');
    for (const tab of document.querySelectorAll('.scope-tabs button')) tab.setAttribute('aria-pressed', String(tab.classList.contains('scope-active')));
    text('scope-badge', sharedScope ? '共享' + sharedScope : globalScope ? '工程默认' : '独立样式');
    text('scope-note', sharedScope ? '共享'+sharedScope+' · 引用该共享样式的句子随之变化' : globalScope ? '工程默认 · 继承参数随之变化' : '本句 · 非全局修改');
    const state = sharedScope ? (project.profiles?.[sharedScope] || styleDefaults['盗作 Live · ' + sharedScope]) : globalScope ? (project.globalSettings || defaults) : (c ? mergedSettings(c) : null);
    if (!state)
        return;
    const groups: [
        string,
        Field[]
    ][] = [...((globalScope || sharedScope) ? [['工程基础', basics] as [
                string,
                Field[]
            ], ['工程时间', [['overlap', '字幕叠接 秒', 'number', 0, 2, .01], ['lead', '点拍提前 秒', 'number', 0, 2, .01]]] as [
                string,
                Field[]
            ]] : []), ...schema];
    for (const [group, fields] of groups) {
        const detail = document.createElement('sp-accordion-item');
        detail.className = 'advanced-group';
        detail.dataset.group = group;
        detail.open = previous.get(group) ?? (group === '工程基础');
        const grid = document.createElement('div');
        grid.className = 'advanced-grid';
        detail.append(grid);
        for (const [key, label, type, ...rest] of fields) {
            if (['hold_time', 'cursor_width', 'blink_hz'].includes(key) && state.motion !== '打字')
                continue;
            if (['cut_mode', 'cut_interval', 'cut_fx', 'cut_duration', 'glow_strength', 'glow_range'].includes(key) && state.motion !== '大字')
                continue;
            if (['hand_style', 'natural', 'cross_join', 'write_on'].includes(key) && state.style !== 'D')
                continue;
            const caption = document.createElement('div');
            caption.className = 'field-caption';
            const title = document.createElement('sp-field-label');
            title.textContent = label;
            title.setAttribute('for', 'param-' + key);
            caption.append(title);
            let input: HTMLInputElement | HTMLElementTagNameMap['sp-picker' | 'sp-number-field' | 'sp-switch' | 'sp-textfield'];
            if (type === 'select') {
                const sel = document.createElement('sp-picker');
                installPickerKeyboard(sel);
                sel.label = label;
                const options = key === 'motion' && state.style === 'D' ? rest[0].filter((v: string) => v !== '打字' && v !== '大字') : key === 'out_motion' ? rest[0].filter((v: string) => state.motion === '大字' ? v === '切出' : state.motion === '打字' || v !== '退格') : rest[0];
                for (const option of options) {
                    const node = document.createElement('sp-menu-item');
                    node.value = String(option);
                    node.textContent = String(option);
                    sel.append(node);
                }
                input = sel;
                input.value = String(state[key] ?? '');
            }
            else if (type === 'number') {
                const field = document.createElement('sp-number-field');
                field.min = Number(rest[0]);
                field.max = key === 'size' && state.motion === '大字' ? 90 : Number(rest[1]);
                field.step = Number(rest[2]);
                field.value = Number(state[key] ?? rest[0]);
                field.setAttribute('hide-stepper', '');
                input = field;
            }
            else if (type === 'bool') {
                const toggle = document.createElement('sp-switch');
                toggle.checked = Boolean(state[key]);
                input = toggle;
            }
            else if (type === 'color' || type === 'hex') {
                const color = document.createElement('input');
                color.type = 'color';
                color.value = type === 'color' ? hex(state[key] || [255, 255, 255]) : String(state[key] ?? '');
                input = color;
            }
            else {
                input = document.createElement('sp-textfield');
                input.value = String(state[key] ?? '');
            }
            input.setAttribute('aria-label', label);
            input.id = 'param-' + key;
            if (sharedScope && ['offset', 'overlap', 'lead'].includes(key))
                input.disabled = true;
            input.addEventListener('change', () => {
                let val: any = 'value' in input ? input.value : input.checked;
                if (type === 'number') {
                    const n = Number(val);
                    if (!Number.isFinite(n))
                        return;
                    val = String(clamp(n, Number(rest[0]), key === 'size' && state.motion === '大字' ? 90 : Number(rest[1])));
                }
                else if (type === 'color')
                    val = rgb(val);
                if (sharedScope) {
                    const section = sharedScope;
                    change(() => { project.profiles = { ...project.profiles, [section]: { ...state, [key]: val } }; if (project.globalSettings?.collection === '盗作 Live · ' + section)
                        project.globalSettings[key] = val; for (const row of project.cues) {
                        if (row.sharedSection === section && row.sharedInherits?.includes(key))
                            setCueField(row, key, val, true);
                    } }, '已修改共享' + section);
                }
                else if (globalScope) {
                    const previous = clone(project.globalSettings || defaults);
                    change(() => { project.globalSettings = { ...previous, [key]: val };
                    for (const row of project.cues) {
                        if (row.inherits?.includes(key))
                            setCueField(row, key, val, true);
                    } }, '已修改工程默认参数（不同逐句值保留）');
                }
                else if (c)
                    change(() => { for (const row of targets())
                        setCueField(row, key, val); }, '已修改 ' + label);
                // The picker may have released focus before its change event.
                if (type === 'select' || type === 'bool') requestAnimationFrame(() => {
                    if (document.activeElement === document.body)
                        document.getElementById(input.id)?.focus({preventScroll:true});
                });
            });
            if (!globalScope && !sharedScope && c) {
                const reset = document.createElement('button');
                reset.className = 'param-reset';
                reset.textContent = '↺';
                reset.title = '恢复默认 · ' + label;
                reset.id = 'reset-' + key;
                reset.setAttribute('aria-label', reset.title);
                reset.addEventListener('click', () => { change(() => { for (const row of targets()) {
                    const inherited = row.sharedSection ? project.profiles?.[row.sharedSection] || styleDefaults['盗作 Live · ' + row.sharedSection] : project.globalSettings || defaults;
                    if (key in inherited) {
                        setCueField(row, key, inherited[key], true);
                        if (row.sharedSection)
                            row.sharedInherits = [...new Set([...(row.sharedInherits || []), key])];
                        else
                            row.inherits = [...new Set([...(row.inherits || []), key])];
                    }
                } }, '已恢复默认 ' + label); });
                caption.append(reset);
            }
            grid.append(caption);
            if (input instanceof HTMLInputElement && input.type === 'color') {
                const row = document.createElement('div');
                row.className = 'color-row';
                row.append(input, input.value.toUpperCase());
                grid.append(row);
            } else grid.append(input);
            if (key === 'font_label') {
                const img = document.createElement('img');
                img.className = 'font-sample';
                img.loading = 'lazy';
                img.alt = '所选字体的真实字形预览';
                img.src = '/api/font-sample?label=' + encodeURIComponent(String(state[key]));
                grid.append(img);
            }
        }
        const count = grid.querySelectorAll('.field-caption').length;
        if (!count) continue;
        detail.label = group + ' · ' + count;
        area.append(detail);
    }
    requestAnimationFrame(() => {
        scroll.scrollTop = top;
        if (focused && document.activeElement === document.body)
            document.getElementById(focused)?.focus({ preventScroll: true });
    });
}
function renderProjectName(name: string) { text('project-name', name); text('save-state', projectDirty ? '未保存' : '已打开'); }
async function checkReplace() { if (saveBusy) { status('请等待当前工程保存完成'); return false; } return !projectDirty || await confirmAction('当前工程尚未保存。仍要打开其他工程吗？'); }
function installProject(p: Project, name: string, handle: any) {
    if (playing)
        togglePlay();
    if (mediaURL) {
        resetMediaStill();
        if (mediaURL.startsWith('blob:'))
            URL.revokeObjectURL(mediaURL);
        mediaToken = '';
        mediaDuration = 0;
        mediaURL = '';
        waveform = [];
        onsets = [];
        video.removeAttribute('src');
        video.hidden = true;
        video.load();
    }
    projectEpoch++; editRevision++;
    project = p;
    fileHandle = handle;
    projectDirty = false;
    outputToken = '';
    outputPath = p.native?.output?.out_dir || '';
    stateVersion++;
    now = 0;
    selectedId = p.cues[0]?.id || '';
    selectedIds = new Set(selectedId ? [selectedId] : []);
    tapping = false; charTapping = false; charFirst = null; regionLoop = false; loop = false;
    globalScope = false; sharedScope = '';
    ctl('tap-mode').selected = false; ctl('loop').selected = false;
    undoStack = [];
    redoStack = [];
    renderAll();
    renderProjectName(name);
    text('media-track-label', p.videoPath ? '原素材路径已保留 · 请重新关联' : '未载入素材');
    status('已打开 ' + p.cues.length + ' 句' + (p.untimed ? ' · ' + p.untimed + ' 行未点拍' : '') + (p.videoPath ? ' · 请重新导入原素材' : ''));
}
async function openFile(f: File, handle: any) { try {
    const data = JSON.parse((await f.text()).replace(/^\uFEFF/, ''));
    let p: Project;
    if (data.format === 'subtitle-fx-v07-prototype') {
        if (!Array.isArray(data.cues))
            throw Error('无效样机工程');
        p = data;
        p.globalSettings = clone(defaults);
        p.cues.forEach(c => { c.id = crypto.randomUUID(); c.settings = clone(styleDefaults[c.card] || defaults); });
        handle = null;
    }
    else
        p = await api('/api/project/open', { data });
    installProject(p, f.name, handle);
    void clearRecovery();
}
catch (e) {
    status('工程未打开：' + String(e));
} }
async function openNative() { if (!await checkReplace())
    return; try {
    const pick = (window as any).showOpenFilePicker;
    if (pick) {
        const [handle] = await pick({ types: [{ description: '字幕工程', accept: { 'application/json': ['.json'] } }], multiple: false });
        await openFile(await handle.getFile(), handle);
    }
    else {
        const input = el<HTMLInputElement>('project-input');
        input.value = '';
        input.click();
    }
}
catch (e: any) {
    if (e.name !== 'AbortError')
        status('打开工程失败：' + e.message);
} }
async function saveNative(saveAs = false) {
    if (saveBusy) { status('工程正在保存，请稍候'); return; }
    saveBusy = true;
    const epoch = projectEpoch;
    try {
        let handle = saveAs ? null : fileHandle;
        const pick = (window as any).showSaveFilePicker;
        if (!handle && pick)
            handle = await pick({ suggestedName: '字幕工程-v0.7.json', types: [{ description: '字幕工程（兼容旧版）', accept: { 'application/json': ['.json'] } }] });
        if (epoch !== projectEpoch) return;
        const revision = editRevision;
        const data = await api('/api/project/save', { project });
        const content = JSON.stringify(data, null, 2);
        if (handle) {
            const writer = await handle.createWritable();
            try {
                await writer.write(content);
                await writer.close();
            }
            catch (e) {
                await writer.abort();
                throw e;
            }
            ;
            if (epoch === projectEpoch) { fileHandle = handle; renderProjectName(handle.name); }
        }
        else
            download(new Blob([content], { type: 'application/json' }), '字幕工程-v0.7.json');
        if (epoch !== projectEpoch) return;
        if (revision === editRevision) {
            projectDirty = false;
            text('save-state', '已保存');
            void clearRecovery();
            status('已保存原生字幕工程（兼容 v0.6.2）');
        } else {
            text('save-state', '未保存');
            status('已保存当时快照，后续修改仍未保存');
            void saveRecovery();
        }
    }
    catch (e: any) {
        if (e.name !== 'AbortError')
            status('工程未保存：' + String(e));
    } finally { saveBusy = false; }
}
async function importText() {
    const input = el<HTMLInputElement>('txt-input');
    const f = input.files?.[0];
    input.value = '';
    if (!f)
        return;
    try {
        const bytes = new Uint8Array(await f.arrayBuffer());
        if (bytes.length > 2 * 1024 * 1024)
            throw Error('文本过大');
        let raw = '';
        for (let i = 0; i < bytes.length; i += 16384)
            raw += String.fromCharCode(...bytes.subarray(i, i + 16384));
        const p: Project = await api('/api/txt', { data: btoa(raw), auto: el<HTMLInputElement>('auto-txt').checked, interval: Number(el<HTMLElementTagNameMap['sp-number-field']>('txt-interval').value), base: project.globalSettings || defaults });
        if (playing)
            togglePlay();
        change(() => { p.width = project.width; p.height = project.height; p.fps = project.fps; p.duration = Math.max(p.duration, mediaURL ? project.duration : 0); p.videoPath = project.videoPath || ''; if (p.native && project.native) {
            p.native.video = p.videoPath;
            p.native.output = clone(project.native.output);
            p.native.music = clone(project.native.music || {});
        } projectEpoch++; project = p; selectedId = p.cues[0]?.id || ''; selectedIds = new Set(selectedId ? [selectedId] : []); now = 0; }, '已导入 ' + f.name + ' · ' + p.cues.length + ' 句 · ' + p.encoding + (p.untimed ? ' · ' + p.untimed + ' 行待点拍' : ''));
        fileHandle = null;
        renderProjectName(f.name);
    }
    catch (e) {
        status('TXT 未导入：' + String(e));
    }
}
function resetMediaStill() {
    proxyPending=false;proxyFailed=false;stillSeq++;if(mediaStillURL)URL.revokeObjectURL(mediaStillURL);
    mediaStillURL='';el<HTMLImageElement>('media-still').hidden=true;
}
async function requestStill(){
    if(!mediaToken||stillPending)return;
    stillPending=true;const token=mediaToken,at=Math.min(now,mediaDuration),seq=++stillSeq;
    try{const r=await fetch('/api/media/still?token='+encodeURIComponent(token)+'&time='+at);
        if(r.ok&&token===mediaToken&&seq===stillSeq&&(proxyPending||proxyFailed)){
            const url=URL.createObjectURL(await r.blob());if(mediaStillURL)URL.revokeObjectURL(mediaStillURL);
            mediaStillURL=url;const img=el<HTMLImageElement>('media-still');img.src=url;img.hidden=false;
        }
    }catch{}finally{stillPending=false;if(token===mediaToken&&Math.abs(Math.min(now,mediaDuration)-at)>.03&&(proxyPending||proxyFailed))void requestStill()}
}
async function ensureProxy(token:string){
    if(token!==mediaToken||proxyPending||proxyFailed)return;
    if(playing)togglePlay();
    proxyPending=true;video.hidden=true;status('浏览器无法直接解码，正在生成 FFmpeg 兼容预览；可继续静帧编辑');
    void requestStill();
    try{
        await api('/api/media/proxy',{token});
        while(token===mediaToken){
            await new Promise(r=>setTimeout(r,600));
            const response=await fetch('/api/media/proxy-status?token='+encodeURIComponent(token));const j=await response.json();
            if(!response.ok)throw Error(j.error);
            if(j.status==='ready'){
                proxyPending=false;proxyFailed=false;
                const src='/api/media/file?token='+encodeURIComponent(token)+'&proxy=1';mediaURL=src;
                video.onerror=()=>{proxyFailed=true;video.hidden=true;void requestStill();status('兼容代理无法播放，可继续静帧编辑')};
                video.onloadedmetadata=()=>{if(token!==mediaToken)return;video.currentTime=Math.min(now,video.duration);video.hidden=false;el<HTMLImageElement>('media-still').hidden=true;status('FFmpeg 兼容预览已就绪；导出仍使用原始素材')};
                video.src=src;return;
            }
            if(j.status==='error'||j.status==='cancelled')throw Error(j.error||'兼容预览已取消');
        }
    }catch(e){if(token===mediaToken){proxyPending=false;proxyFailed=true;status('兼容预览失败，可继续静帧编辑：'+String(e))}}
}
async function selectMedia(relink = false) {
    setDisabled('open-media', true);status('请在系统窗口选择素材…');
    try {
        const info=await api(relink?'/api/media/relink':'/api/media/select',relink?{path:project.videoPath}:{});
        if(info.cancelled){status('已取消素材选择');return}
        if(playing)togglePlay();
        resetMediaStill();
        if(mediaURL.startsWith('blob:'))URL.revokeObjectURL(mediaURL);
        mediaToken=info.token;mediaDuration=info.dur;mediaURL='/api/media/file?token='+encodeURIComponent(mediaToken);
        const token=mediaToken;
        // The watchdog is for initial decoding, not later user seeks.
        // A decoded video can temporarily drop to HAVE_METADATA while seeking.
        let nativeDecoded=false;
        const markDecoded=()=>{if(token===mediaToken&&video.videoWidth>0&&video.readyState>=2)nativeDecoded=true};
        video.onloadeddata=markDecoded;
        video.oncanplay=markDecoded;
        video.onerror=()=>void ensureProxy(token);
        video.onloadedmetadata=()=>{if(token===mediaToken&&!video.videoWidth)void ensureProxy(token)};
        video.src=mediaURL;video.hidden=false;video.load();
        video.muted=true;ctl('mute').selected=true;text('mute-label','静音');
        project.width=info.w;project.height=info.h;project.fps=info.fps;project.duration=Math.max(info.dur,...project.cues.map(c=>c.end));project.videoPath=info.path;now=0;
        stateVersion++;markDirty();renderAll();status('已关联 '+info.name+' · '+info.fps.toFixed(3)+' fps · 原路径随工程保存');
        text('media-track-label',info.name);void loadWave(info.token);
        // Some containers expose an audio track but silently fail to decode the video track.
        window.setTimeout(()=>{if(token===mediaToken&&!nativeDecoded&&!mediaURL.includes('proxy=1')&&!proxyPending&&!proxyFailed&&(video.readyState<2||!video.videoWidth||video.error))void ensureProxy(token)},3500);
    }catch(e){status('素材未关联：'+String(e))}finally{setDisabled('open-media',false)}
}
function showExport() { if (playing)
    togglePlay(); const d = el<HTMLDialogElement>('export-dialog'); if (exportId) {
    d.showModal();
    return;
} const opts = project.native?.output; el<HTMLElementTagNameMap['sp-textfield']>('export-name').value = opts?.name || 'subs'; for (const key of ['prores', 'webm', 'png', 'preview', 'burned'])
    el<HTMLInputElement>('fmt-' + key).checked = opts ? Boolean(opts['fmt_' + key]) : key === 'prores'; el<HTMLElementTagNameMap['sp-number-field']>('export-start').value = 0; el<HTMLElementTagNameMap['sp-number-field']>('export-end').value = mediaDuration || project.duration; text('output-path', outputToken ? outputPath : outputPath ? '旧目录：' + outputPath + '（请重新选择）' : '默认下载保存');setDisabled('output-open',!outputToken); text('export-message', '等待开始'); el<HTMLProgressElement>('export-progress').value = 0; d.showModal(); }
function resetExportStart(message: string) {
    exportBusy = false; exportReady = false; exportId = '';
    setDisabled('export-go', false); setDisabled('export-cancel', false);
    text('export-cancel', '关闭'); text('export-message', message);
}
async function startExport() {
    if (exportBusy || exportReady) return;
    exportBusy = true; exportStarting = true; exportCancelRequested = false;
    setDisabled('export-go', true);
    text('export-cancel', '取消导出');
    text('export-message', '正在启动渲染任务…');
    try {
        const formats: string[] = [];
        for (const key of ['prores', 'webm', 'png', 'preview', 'burned'])
            if (el<HTMLInputElement>('fmt-' + key).checked) formats.push(key === 'burned' ? 'burned_mov' : key);
        if (project.untimed && !await confirmAction('还有 ' + project.untimed + ' 行没有时间，不会参与导出。仍要继续吗？')) {
            resetExportStart('已取消'); return;
        }
        const end = Number(el<HTMLElementTagNameMap['sp-number-field']>('export-end').value), start = Number(el<HTMLElementTagNameMap['sp-number-field']>('export-start').value), name = el<HTMLElementTagNameMap['sp-textfield']>('export-name').value;
        if (project.cues.some(c => c.start >= end || c.end <= start) && !await confirmAction('部分字幕在导出区间外，继续吗？')) {
            resetExportStart('已取消'); return;
        }
        if (exportCancelRequested) { resetExportStart('已取消'); return; }
        const snapshot = { width: project.width, height: project.height, fps: project.fps, duration: project.duration, cues: clone(project.cues) };
        let planToken = '';
        if (outputToken) {
            const plan = await api('/api/output/plan', { token: outputToken, name, formats });
            if (exportCancelRequested) { resetExportStart('已取消'); return; }
            if (plan.existing.length && !await confirmAction('确认覆盖以下同名成果？\n' + plan.existing.join('\n'))) {
                resetExportStart('保留原有结果，已取消'); return;
            }
            planToken = plan.token;
        }
        if (exportCancelRequested) { resetExportStart('已取消'); return; }
        const issues = await api('/api/preflight', { project, start, end, sample: false });
        if (exportCancelRequested) { resetExportStart('已取消'); return; }
        const serious = issues.filter((i: any) => i.kind !== '时间范围');
        if (serious.length && !await confirmAction('出片检查发现 ' + serious.length + ' 项问题：\n' + serious.slice(0, 5).map((i: any) => i.kind + '：' + i.message).join('\n') + '\n仍要继续？')) {
            resetExportStart('请先修复检查问题'); return;
        }
        if (exportCancelRequested) { resetExportStart('已取消'); return; }
        // Assign the job ID before sending so cancellation can win even if the
        // start request hasn't reached the server yet.
        exportId = crypto.randomUUID().replace(/-/g, '');
        await api('/api/export/start', { id: exportId, project: snapshot, formats, name, start, end, mediaToken, planToken });
        if (!exportCancelRequested) {
            music();
            project.native.output = { name, out_dir: outputPath || project.native.output?.out_dir || '', fmt_prores: formats.includes('prores'), fmt_webm: formats.includes('webm'), fmt_png: formats.includes('png'), fmt_preview: formats.includes('preview'), fmt_burned: formats.includes('burned_mov') };
            markDirty();
        }
    } catch (e) {
        if (!exportCancelRequested || !exportId) resetExportStart('导出失败：' + String(e));
    } finally {
        exportStarting = false;
        if (exportId && !exportCancelling) void pollExport();
    }
}
async function pollExport() {
    if (!exportId || exportStarting || exportCancelling) return;
    const id = exportId;
    clearTimeout(exportTimer);
    try {
        const r = await fetch('/api/export/status?id=' + id);
        const j = await r.json();
        if (id !== exportId || exportCancelling) return;
        if (!r.ok)
            throw Error(j.error);
        el<HTMLProgressElement>('export-progress').value = 100 * (j.done || 0) / Math.max(1, j.total || 1);
        if (j.status === 'running') {
            text('export-message', j.done + ' / ' + j.total + ' 帧 · ' + (j.log || '渲染中'));
            exportTimer = window.setTimeout(pollExport, 500);
            return;
        }
        exportBusy = false;
        if (j.status === 'ready') {
            exportReady = true;
            exportCancelRequested = false;
            text('export-message', '导出已完成，请点击下载；多格式/PNG 将打包 ZIP');
            el<HTMLProgressElement>('export-progress').value = 100;
            el('export-download').hidden = false;
            text('export-cancel', '放弃导出文件');
            status('真实导出已完成，等待保存');
            return;
        }
        if (j.status === 'saved') {
            text('export-message', '已写入 ' + (j.outputs || []).join('；'));
            status('导出文件已安全保存到指定目录');
        }
        else if (j.status === 'downloaded') {
            text('export-message', '已发送导出文件下载');
            status('导出文件已下载');
        }
        else {
            text('export-message', j.status === 'cancelled' ? '已取消' : '导出失败：' + (j.error || j.status));
            status(j.status === 'cancelled' ? '已取消导出' : '导出失败');
        }
        exportId = '';
        exportCancelRequested = false;
        exportReady = false;
        el('export-download').hidden = true;
        text('export-cancel', '关闭');
        setDisabled('export-go', false);
    }
    catch (e) {
        if (id !== exportId || exportCancelling) return;
        text('export-message', '状态读取失败：' + String(e));
        exportTimer = window.setTimeout(pollExport, 1500);
    }
}
function downloadExport() { if (!exportId || !exportReady)
    return; const a = document.createElement('a'); a.href = '/api/export/download?id=' + exportId; a.download = ''; a.click(); text('export-message', '正在保存导出文件…'); exportTimer = window.setTimeout(pollExport, 800); }
async function closeExport() {
    if (exportBusy || exportReady) {
        if (exportCancelling || exportCancelRequested) return;
        const id = exportId;
        if (!await confirmAction(exportBusy ? '确认取消当前导出？' : '确认放弃已经导出的文件？')) return;
        // Startup may have finished while the confirmation was open.
        if (!exportBusy && !exportReady) return;
        if (id && id !== exportId) return;
        exportCancelRequested = true;
        text('export-message', '正在取消…');
        setDisabled('export-cancel', true);
        if (!exportId) return; // preflight will stop before sending a job
        exportCancelling = true;
        clearTimeout(exportTimer);
        try { await api('/api/export/cancel', { id: exportId, pending: true }); }
        catch (e) { exportCancelRequested = false; text('export-message', '取消失败：' + String(e)); }
        finally {
            exportCancelling = false;
            setDisabled('export-cancel', false);
            if (!exportStarting) void pollExport();
        }
        return;
    }
    clearTimeout(exportTimer); el<HTMLDialogElement>('export-dialog').close();
}
function drawWave() { const canvas = el<HTMLCanvasElement>('waveform'); const w = Math.min(16000, Math.max(1, canvas.clientWidth * devicePixelRatio)), h = Math.max(1, canvas.clientHeight * devicePixelRatio); canvas.width = w; canvas.height = h; const ctx = canvas.getContext('2d'); if (!ctx || !waveform.length)
    return; ctx.strokeStyle = '#91c9d6'; ctx.beginPath(); for (let x = 0; x < w; x++) {
    const a = Math.floor(x / w * project.duration / waveStep), b = Math.max(a + 1, Math.floor((x + 1) / w * project.duration / waveStep));
    let peak = 0;
    for (let i = a; i < b && i < waveform.length; i++)
        peak = Math.max(peak, waveform[i]);
    const height = peak * h * .44;
    ctx.moveTo(x, h / 2 - height);
    ctx.lineTo(x, h / 2 + height);
} ctx.stroke(); }
async function loadWave(token: string) { waveform = []; onsets = []; drawWave(); try {
    const r = await fetch('/api/media/wave?token=' + encodeURIComponent(token));
    const value = await r.json();
    if (!r.ok || token !== mediaToken)
        return;
    waveform = value.wave;
    onsets = value.onsets;
    waveStep = value.step;
    drawWave();
}
catch { } }
// Keep transient positions out of saved projects, autosaves and undo history.
let dragPreview: Cue[] | null = null;
let cancelGesture: (() => void) | null = null;
function timelineGesture(e: PointerEvent, threshold: number, preview: (x: number) => void, finish: (commit: boolean) => void) {
    if (!e.isPrimary || cancelGesture) return;
    const target = e.currentTarget as HTMLElement;
    const events = new AbortController(), opts = { signal: events.signal };
    let active = false;
    const move = (ev: PointerEvent) => {
        if (ev.pointerId !== e.pointerId || (!active && Math.abs(ev.clientX - e.clientX) < threshold)) return;
        active = true;
        preview(ev.clientX);
    };
    const end = (commit: boolean) => {
        events.abort();
        cancelGesture = null;
        if (target.hasPointerCapture(e.pointerId)) target.releasePointerCapture(e.pointerId);
        if (!active) return;
        if (commit) {
            // The browser emits a click after pointerup. Do not seek or collapse a group.
            const swallow = (click: MouseEvent) => { click.preventDefault(); click.stopImmediatePropagation(); };
            window.addEventListener('click', swallow, { capture: true, once: true });
            setTimeout(() => window.removeEventListener('click', swallow, true), 0);
        }
        finish(commit);
    };
    const cancel = () => end(false);
    cancelGesture = cancel;
    target.setPointerCapture(e.pointerId);
    window.addEventListener('pointermove', move, opts);
    window.addEventListener('pointerup', ev => {
        if (ev.pointerId !== e.pointerId) return;
        move(ev);
        end(true);
    }, opts);
    target.addEventListener('lostpointercapture', ev => { if (ev.pointerId === e.pointerId) cancel(); }, opts);
    window.addEventListener('pointercancel', ev => { if (ev.pointerId === e.pointerId) cancel(); }, opts);
    window.addEventListener('blur', cancel, opts);
    window.addEventListener('keydown', ev => {
        if (ev.key === 'Escape') { ev.preventDefault(); ev.stopImmediatePropagation(); cancel(); }
    }, { ...opts, capture: true });
}
function dragClip(e: PointerEvent, c: Cue, lane: HTMLElement, edge?: 'left' | 'right') {
    if (e.button !== 0 || e.ctrlKey || e.shiftKey || e.metaKey || !e.isPrimary) return;
    e.stopPropagation();
    const ids = !edge && selectedIds.has(c.id) ? new Set(selectedIds) : new Set([c.id]);
    const group = project.cues.filter(row => ids.has(row.id));
    const nodes = new Map(Array.from(lane.querySelectorAll<HTMLElement>('.clip'), node => [node.dataset.cueId!, node]));
    const width = lane.getBoundingClientRect().width, limit = mediaDuration || project.duration;
    const base = edge === 'right' ? c.end : c.start;
    const [lower, upper] = edge
        ? trimBounds(c, project.cues, edge, project.fps, limit, overlap(), projectOffset())
        : movementBounds(project.cues, ids, limit, overlap(), projectOffset(), project.fps);
    const lo = edge ? lower : base + lower, hi = edge ? upper : base + upper;
    let next = group;
    const paint = (row: Cue) => {
        const clip = nodes.get(row.id);
        if (!clip) return;
        clip.style.left = row.start / project.duration * 100 + '%';
        clip.style.width = (row.end - row.start) / project.duration * 100 + '%';
        clip.hidden = row.end <= 0;
    };
    timelineGesture(e, 3, x => {
        const delta = (x - e.clientX) / width * project.duration;
        const frame = edge ? Math.round((base + delta) * project.fps) / project.fps
            : base + Math.round(delta * project.fps) / project.fps;
        const [time, guide] = Math.abs(x - e.clientX) < 3 ? [base, null] :
            snapInterval(clamp(frame, lo, hi), edge ? 0 : c.end - c.start, c.id, project, now, width, snap, onsets, lo, hi, ids);
        const shift = time - base;
        next = !shift ? group : edge ? [trimAt(c, edge, time)] :
            group.map(row => ({ ...row, start: row.start + shift, end: row.end + shift }));
        const moving = new Map(next.map(row => [row.id, row]));
        dragPreview = project.cues.map(row => moving.get(row.id) || row);
        next.forEach(paint);
        showSnap(guide);
        stateVersion++;
        requestRender();
    }, commit => {
        showSnap(null);
        const result = dragPreview;
        dragPreview = null;
        if (!commit || !result || next === group) {
            group.forEach(paint);
            stateVersion++;
            requestRender();
            return;
        }
        change(() => {
            project.cues = result;
            selectedId = c.id;
            selectedIds = ids;
        }, edge ? '字幕边缘已修剪' : '已移动 ' + ids.size + ' 句字幕');
        if (!edge) {
            const moved = chosen()!;
            setTime(moved.start + Math.min(.1, (moved.end - moved.start) / 2));
        }
    });
}
async function tapNext() { if(mediaURL&&(video.seeking||video.readyState<2||proxyPending))return status('素材定位中，等待播放后再点拍'); if (tapBusy || !project.untimed)
    return; tapBusy = true; try {
    const at = mediaURL && !video.paused ? video.currentTime : now;
    const revision = editRevision, epoch = projectEpoch;
    const { tappedId, ...p }: Project & { tappedId: string } = await api('/api/project/tap', { project, time: at });
    if (epoch !== projectEpoch || revision !== editRevision) return status('工程已变更，未写入这次点拍');
    change(() => { project = p; selectedId = tappedId || p.cues[0]?.id || ''; selectedIds = new Set(selectedId ? [selectedId] : []); }, '已点拍，剩余 ' + p.untimed + ' 行');
    if (!p.untimed) {
        status('所有未定时字幕已点拍，Esc 退出或 Backspace 撤回');
    }
}
catch (e) {
    status('点拍失败：' + String(e));
}
finally {
    tapBusy = false;
} }
function music() { if (!project.native)
    project.native = { format: 'subtitle-studio/1', lyrics: '', video: project.videoPath || '', params: clone(project.globalSettings || defaults), live_profiles: {}, output: { name: 'subs', out_dir: '', fmt_prores: true, fmt_webm: false, fmt_png: false, fmt_preview: false, fmt_burned: false } }; if (!project.native.music)
    project.native.music = { markers: [], range: [null, null] }; project.native.music.markers ??= []; project.native.music.range ??= [null, null]; return project.native.music; }
function frameTime(t: number) { return clamp(Math.round(t * project.fps) / project.fps, 0, project.duration); }
function rangeFromSelection() {
    const rows = targets();
    if (!rows.length) return status('请先选中字幕');
    const start = Math.max(0, Math.min(...rows.map(c => c.start)));
    const end = Math.max(...rows.map(c => c.end));
    if (end <= start) return status('选中字幕全部在零秒之前，无法设置工作区间');
    change(() => { music().range = [start, end]; }, '选区已设为工作区间');
}
function setRange(edge: number) { change(() => { const data = music(), r = [...data.range]; r[edge] = frameTime(now); if (r[0] !== null && r[1] !== null && r[0] >= r[1])
    r[1 - edge] = null; data.range = r; }, '已设置工作区间'); }
function rangeDrag(e: PointerEvent) {
    if (e.button !== 0 || (e.target as HTMLElement).closest('.track-marker')) return;
    const b = el('ruler').getBoundingClientRect();
    const position = (x: number) => frameTime((x - b.left) / b.width * project.duration);
    const start = position(e.clientX);
    let end = start;
    const band = document.createElement('div');
    band.className = 'work-range';
    timelineGesture(e, 5, x => {
        end = position(x);
        band.style.left = Math.min(start, end) / project.duration * 100 + '%';
        band.style.width = Math.abs(end - start) / project.duration * 100 + '%';
        if (!band.isConnected) el('track-content').append(band);
    }, commit => {
        band.remove();
        if (commit && start !== end)
            change(() => music().range = [Math.min(start, end), Math.max(start, end)], '已设置工作区间');
    });
}
async function addMarker() { const name = await ask('段落标记名称', '副歌'); if (!name?.trim())
    return; change(() => { const m = music(); const t = frameTime(now); m.markers = m.markers.filter((v: any) => v.time !== t); m.markers.push({ time: t, label: name.trim().slice(0, 48) }); m.markers.sort((a: any, b: any) => a.time - b.time); }, '已添加段落标记'); }
function copySelection(range: boolean) { const r = project.native?.music?.range; if (range && !(r?.every((v: any) => typeof v === 'number')))
    return status('请先设置工作区间'); const rows = range && r?.every((v: any) => typeof v === 'number') ? project.cues.filter(c => c.start >= r[0] && c.end <= r[1]) : targets(); if (!rows.length) {
    status('没有可复制字幕');
    return;
} copiedSegment = { cues: rows.map(c=>({...clone(c),settings:mergedSettings(c),inherits:[],sharedInherits:[],sharedSection:null})), start: range ? r[0] : Math.min(...rows.map(c => c.start)), end: range ? r[1] : Math.max(...rows.map(c => c.end)) }; status('已复制 ' + rows.length + ' 句，保留相对间距和拍点'); }
async function pasteSelection(fit:boolean) {
    const source=copiedSegment;if(!source)return status('请先复制字幕');
    const r=project.native?.music?.range, at=fit?r?.[0]:now,ratio=fit?(r?.[1]-r?.[0])/(source.end-source.start):1;
    if(!Number.isFinite(at)||!Number.isFinite(ratio)||ratio<=0||at<Math.max(0,Number(project.globalSettings?.offset||0)))return status('当前位置无法粘贴字幕');
    let rows:Cue[];
    try {rows=pasteAt(source.cues,source.start,at,ratio,()=>crypto.randomUUID());} catch(e){return status(String(e))}
    const end=Math.max(...rows.map(c=>c.end));
    if((mediaDuration&&end>mediaDuration+.001)||project.cues.some(v=>v.start<end-.0005&&v.end>at+.0005))return status('粘贴范围越界或已有字幕，请移到空档');
    if(fit&&!await confirmAction('将 '+rows.length+' 句按 '+ratio.toFixed(2)+' 倍拉伸到目标区间？'))return;
    change(()=>{project.cues.push(...rows);project.cues.sort((a,b)=>a.start-b.start);project.duration=Math.max(project.duration,end);selectedIds=new Set(rows.map(c=>c.id));selectedId=rows[0].id},'已粘贴字幕');
}
function reuseChorus(stylesOnly:boolean) {
    const source=copiedSegment,rows=targets().sort((a,b)=>a.start-b.start);
    if(!source||rows.length!==source.cues.length)return status('目标句数必须与复制段落一致');
    const originals=source.cues.slice().sort((a,b)=>a.start-b.start);
    if(!stylesOnly){
        const anchor=rows[0].start,other=project.cues.filter(c=>!selectedIds.has(c.id));
        const plan=rows.map((c,i)=>({c,start:Math.round((anchor+originals[i].start-originals[0].start)*1000)/1000,duration:originals[i].end-originals[i].start}));
        if(plan.some(p=>p.start<Math.max(0,Number(project.globalSettings?.offset||0))||
            (mediaDuration&&p.start+p.duration>mediaDuration+.001)||
            (p.c.beats||[]).some(v=>v>=p.duration)||
            other.some(v=>v.start<p.start+p.duration-.0005&&v.end>p.start+.0005)))return status('目标时间越界、与未选字幕重叠或短于已有逐字拍点');
        change(()=>{for(const p of plan){p.c.start=p.start;p.c.end=p.start+p.duration;project.duration=Math.max(project.duration,p.c.end)}},'已复用相对时间，保留目标文字与字间拍点');
        return;
    }
    change(()=>{rows.forEach((c,i)=>{const source=originals[i];c.card=source.card;c.settings=mergedSettings(source);c.size=source.size;c.x=source.x;c.y=source.y;c.opacity=source.opacity;c.color=source.color;c.kana=source.kana;c.inherits=[];c.sharedSection=null;c.sharedInherits=[]})},'已复用整段样式');
}
function applyCard(name: string, global: boolean) {
    const st = clone(styleDefaults[name] || defaults);
    if (global) {
        change(() => { const old = project.globalSettings || defaults; project.globalSettings = { ...old, ...stylePatches[name] }; for (const c of project.cues) {
            for (const key of c.inherits || [])
                if (key in project.globalSettings)
                    setCueField(c, key, project.globalSettings[key], true);
            if (c.inherits?.includes('collection'))
                c.card = name;
        } }, '已套用工程样式 ' + name);
        return;
    }
    const section = name === '盗作 Live · 主歌' ? '主歌' : name === '盗作 Live · 副歌' ? '副歌' : '';
    change(() => { for (const c of targets()) {
        let old = mergedSettings(c);
        c.variants ??= {};
        c.variants[c.card] = Object.fromEntries(Object.entries(old).filter(([k]) => !['offset', 'lead'].includes(k)));
        c.card = name;
        const variant = c.variants[name];
        c.settings = clone(variant || project.profiles?.[section] || st);
        if (variant) {
            c.x = Number(variant.pos_x);
            c.y = Number(variant.pos_y);
            c.size = Number(variant.size);
            c.opacity = Number(variant.opacity);
        }
        else {
            if (c.inherits?.includes('pos_x') || !c.inherits)
                c.x = Number(c.settings.pos_x);
            if (c.inherits?.includes('pos_y') || !c.inherits)
                c.y = Number(c.settings.pos_y);
            if (section)
                c.size = Number(c.settings.size);
            c.opacity = Number(c.settings.opacity);
        }
        c.inherits = [];
        c.sharedSection = section || null;
        c.sharedInherits = section ? Object.keys(c.settings).filter(k => !['pos_x', 'pos_y', 'size', 'offset', 'lead'].includes(k)) : [];
        c.presetName = '';
        c.color = hex(c.settings.ink);
        if (!variant && section === '副歌')
            c.size = Math.min(90, Number(c.settings.size) || 72);
    } }, '已套用「' + name + '」到 ' + targets().length + ' 句');
}
async function showRaw() { try {
    const data = await api('/api/project/save', { project });
    el<HTMLTextAreaElement>('raw-text').value = data.lyrics;
    el<HTMLDialogElement>('raw-dialog').showModal();
}
catch (e) {
    status('原文未打开：' + String(e));
} }
async function applyRaw() { try {
    const result = await api('/api/project/raw', { project, lyrics: el<HTMLTextAreaElement>('raw-text').value });
    if (result.unmatched && !await confirmAction('有 ' + result.unmatched + ' 条原逐句设置无法明确匹配，继续应用？可撤销。'))
        return;
    change(() => { project = result; selectedId = result.cues[0]?.id || ''; selectedIds = new Set([selectedId]); }, '已应用原文');
    el<HTMLDialogElement>('raw-dialog').close();
}
catch (e) {
    text('raw-status', '原文未应用：' + String(e));
} }
function showOperations() {
    const area = el('operation-content');
    area.replaceChildren();
    function group(title: string, actions: [
        string,
        () => void
    ][], note = '') { const box = document.createElement('div'); box.className = 'operation-section'; const header = document.createElement('strong'); header.textContent = title; box.append(header); for (const [label, fn] of actions) {
        const b = document.createElement('button');
        b.textContent = label;
        b.addEventListener('click', () => { el<HTMLDialogElement>('operation-dialog').close(); fn(); });
        box.append(b);
    } if (note) {
        const small = document.createElement('small');
        small.textContent = note;
        box.append(small);
    } area.append(box); }
    group('工程', [['关联原素材', async () => { if (project.videoPath && await confirmAction('关联工程记录的原视频：\n' + project.videoPath + '？'))
                void selectMedia(true);
            else if (!project.videoPath)
                void selectMedia(); }], ['新建工程', async () => { if (await checkReplace()) {
                const p: Project = { width: 1920, height: 1080, fps: 25, duration: 8, cues: [], globalSettings: clone(defaults) };
                installProject(p, '未命名工程', null);
                markDirty();
            } }], ['另存为', () => void saveNative(true)], ['原文编辑', () => void showRaw()], ['所有功能与快捷键', showHelp], ['我的预设', () => void showPresets()]]);
    group('段落与工作区间', [['添加段落 M', addMarker], ['设入点 I', () => setRange(0)], ['设出点 O', () => setRange(1)], ['从选中句设置', rangeFromSelection], ['循环区间', () => { regionLoop = !regionLoop; status(regionLoop ? '循环区间开启' : '循环区间关闭'); }], ['清除区间', () => change(() => music().range = [null, null], '已清除区间')], ['导出区间', () => { const r = project.native?.music?.range; if (!r || r[0] == null || r[1] == null)
                return status('请先设置区间'); showExport(); el<HTMLElementTagNameMap['sp-number-field']>('export-start').value = r[0]; el<HTMLElementTagNameMap['sp-number-field']>('export-end').value = r[1]; }]], '拖时间尺也可以设置工作区间；点击标记跳转，右键重命名/删除。');
    group('字幕与副歌复用', [['复制所选 Ctrl+C', () => copySelection(false)], ['复制工作区间', () => copySelection(true)], ['粘贴到播放头 Ctrl+V', () => pasteSelection(false)], ['拉伸粘贴到区间', () => pasteSelection(true)], ['复用整段样式', () => reuseChorus(true)], ['复用相对时间', () => reuseChorus(false)], ['逐字点拍本句', startCharTap], ['向前一位', () => reorderSelection(-1)], ['向后一位', () => reorderSelection(1)]]);
    group('样式复用', [['复制本句样式', () => { const c = chosen(); if (c) {
                copiedStyle = mergedSettings(c);
                status('已复制本句样式');
            } }], ['粘贴全部样式', () => { if (copiedStyle)
                applyPreset(copiedStyle, ''); }], ['选择性粘贴', () => { if (copiedStyle)
                showParts(); }], ['设为独立', () => change(() => { for (const c of targets()) {
                c.settings = mergedSettings(c);
                c.inherits = [];
                c.sharedInherits = [];
                c.sharedSection = null;
            } }, '所选字幕已设独立')], ['恢复跟随工程', () => change(() => { for (const c of targets()) {
                const st = project.globalSettings || defaults;
                c.settings = clone(st);
                c.card = st.collection || '手写';
                c.inherits = Object.keys(st);
                c.sharedSection = null;
                c.sharedInherits = [];
                c.size = Number(st.size);
                c.x = Number(st.pos_x);
                c.y = Number(st.pos_y);
                c.opacity = Number(st.opacity);
                c.color = hex(st.ink);
                c.kana = st.kana;
            } }, '所选字幕恢复工程默认')]]);
    text('operation-note', targets().length + ' 句已选');
    el<HTMLDialogElement>('operation-dialog').showModal();
}
let presets: Record<string, Settings> = {}, presetPreviewGeneration = 0;
async function showPresets() { try {
    const r = await fetch('/api/presets');
    presets = await r.json();
    if (!r.ok)
        throw Error((presets as any).error);
    renderPresets();ctl('preset-scope').value=globalScope?'global':'cue';
    el<HTMLDialogElement>('preset-dialog').showModal();
}
catch (e) {
    status('预设未打开：' + String(e));
} }
function renderPresets() { const box = el('preset-list'); box.replaceChildren(); for (const [name, state] of Object.entries(presets)) {
    const row = document.createElement('div');
    row.className = 'preset-row';
    const title = document.createElement('b');
    title.textContent = name;
    row.append(title);
    for (const [label, fn] of [['套用', () => { applyPreset(state, name,ctl('preset-scope').value==='global'); el<HTMLDialogElement>('preset-dialog').close(); }], ['部分', () => { copiedStyle = state; el<HTMLDialogElement>('preset-dialog').close(); showParts(); }], ['重命名', async () => { const n = await ask('新名称', name); if (n?.trim() && n !== name)
                void editPreset({ op: 'rename', name, target: n }); }], ['删除', async () => { if (await confirmAction('确认删除预设「' + name + '」？已有工程样式不受影响。'))
                void editPreset({ op: 'delete', name }); }]] as [
        string,
        () => void
    ][]) {
        const b = document.createElement('button');
        b.textContent = label;
        b.addEventListener('click', fn);
        row.append(b);
    }
    row.addEventListener('pointerenter', () => void previewPreset(state));
    box.append(row);
} if (!Object.keys(presets).length)
    box.textContent = '暂无本机预设，可将当前样式存为预设。'; }
async function previewPreset(state: Settings) { const gen = ++presetPreviewGeneration; try {
    const cue = { id: 'preview', card: state.collection || '手写', settings: state, text: '测试字幕', start: 0, end: 3, size: Number(state.size), x: Number(state.pos_x), y: Number(state.pos_y), opacity: Number(state.opacity), kana: state.kana };
    const r = await fetch('/api/frame', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project: { width: 640, height: 360, fps: 25, duration: 3, cues: [cue] }, time: 1.6 }) });
    if (r.ok && gen === presetPreviewGeneration) {
        const img = el<HTMLImageElement>('preset-preview'), old = img.src;
        img.src = URL.createObjectURL(await r.blob());
        if (old.startsWith('blob:'))
            URL.revokeObjectURL(old);
    }
}
catch { } }
async function editPreset(data: any) { try {
    presets = await api('/api/presets/edit', data);
    renderPresets();
    text('preset-info', '预设已保存');
}
catch (e) {
    text('preset-info', String(e));
} }
async function savePreset() { const name = el<HTMLElementTagNameMap['sp-textfield']>('preset-name').value.trim(); const state = globalScope ? {...project.globalSettings,live_profiles:clone(project.profiles||{})} : chosen() ? mergedSettings(chosen()!) : project.globalSettings; if (!name || !state)
    return; text('preset-info', '保存中'); const overwrite = !!presets[name]; if (overwrite && !await confirmAction('明确覆盖同名预设「' + name + '」？'))
    return; await editPreset({ op: 'save', name, preset: state, overwrite }); }
function applyPreset(state:Settings,name:string,global=false) {
    if(global){change(()=>{
        // Older saved style presets can include unrelated project timing.
        const {live_profiles,offset,lead,...params}=state;
        project.globalSettings={...project.globalSettings,...params};project.profiles={...project.profiles,...(live_profiles||{})};
        for(const row of project.cues){
            for(const key of row.inherits||[])if(key in params)setCueField(row,key,params[key],true);
            if(row.inherits?.includes('collection'))row.card=params.collection||row.card;
            if(row.sharedSection){const profile=project.profiles?.[row.sharedSection];if(profile)for(const k of row.sharedInherits||[])if(k in profile)setCueField(row,k,profile[k],true)}
        }},'已套用工程样式预设');return;
    }
    change(() => { for (const row of targets()) {
    row.card = state.collection || row.card;
    row.settings = clone(state);
    row.size = Number(state.size);
    row.x = Number(state.pos_x);
    row.y = Number(state.pos_y);
    row.opacity = Number(state.opacity);
    row.color = hex(state.ink);
    row.kana = state.kana;
    row.inherits = [];
    row.sharedSection = null;
    row.sharedInherits = [];
    row.presetName = name;
} }, '已套用样式预设'); }
const partGroups = ['字体与字形', '位置与排版', '颜色与边缘', '入场与退场', '笔迹与质感'];
function showParts() { const box = el('parts-fields'); box.replaceChildren(); for (const name of partGroups) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = name;
    input.checked = true;
    label.append(input, document.createTextNode(name));
    box.append(label);
} el<HTMLDialogElement>('parts-dialog').showModal(); }
async function pasteParts() { const source = copiedStyle, rows = targets(); if (!source || !rows.length)
    return; const groups = [...el('parts-fields').querySelectorAll<HTMLInputElement>('input:checked')].map(c => c.value); try {
    const results = await api('/api/style/parts', { source, targets: rows.map(mergedSettings), groups });
    if (!await confirmAction('将更新 ' + rows.length + ' 句，' + results.filter((v: any) => v.skipped.length).length + ' 句有不适用字段，确认？'))
        return;
    change(() => { rows.forEach((row, i) => Object.entries(results[i].fields).forEach(([k, v]) => setCueField(row, k, v))); }, '已选择性粘贴样式');
    el<HTMLDialogElement>('parts-dialog').close();
}
catch (e) {
    text('parts-info', String(e));
} }
function updateMonitorEdit() { if (!project)
    return; const c = chosen(), box = el('monitor-edit'); if (!c || playing || now < c.start || now >= c.end) {
    box.hidden = true;
    return;
} if (!monitorBounds || boundsCue !== c.id || Math.abs(boundsTime - now) > .06) {
    box.hidden = true;
    return;
} const [x0, y0, x1, y1] = monitorBounds; box.hidden = false; box.tabIndex = 0; box.style.left = (x0 + x1) * 50 + '%'; box.style.top = (y0 + y1) * 50 + '%'; box.style.width = (x1 - x0) * 100 + '%'; box.style.height = (y1 - y0) * 100 + '%'; }
function monitorDrag(e: PointerEvent) {
    const c = chosen();
    if (!c || playing || e.button !== 0)
        return;
    e.preventDefault();
    e.stopPropagation();
    el('monitor-edit').focus();
    const scale = (e.target as HTMLElement).id === 'scale-handle', startX = e.clientX, startY = e.clientY, x = c.x, y = c.y, size = c.size, b = el('stage').getBoundingClientRect();
    let changed = false;
    const move = (ev: PointerEvent) => { if (!changed && Math.hypot(ev.clientX - startX, ev.clientY - startY) < 3)
        return; if (!changed) {
        undoMark();
        changed = true;
    } if (scale)
        setCueField(c, 'size', String(clamp(Math.round(size * (1 + (ev.clientX - startX) / Math.max(50, b.width * .2))), 8, mergedSettings(c).motion === '大字' ? 90 : 400)));
    else {
        setCueField(c, 'pos_x', String(clamp(x + (ev.clientX - startX) / b.width, 0, 1)));
        setCueField(c, 'pos_y', String(clamp(y + (ev.clientY - startY) / b.height, 0, 1)));
    } stateVersion++; updateMonitorEdit(); requestRender(); };
    const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); if (changed) {
        markDirty();
        renderAll();
    } };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up, { once: true });
}
function focusTimeline(){const ruler=el('ruler');ruler.tabIndex=0;ruler.focus({preventScroll:true})}
function exitTap(){tapping=false;charTapping=false;charFirst=null;ctl('tap-mode').selected=false;if(playing)togglePlay();renderList();status('已退出点拍')}
async function startCharTap() { const c = chosen(); if (!c)
    return; if (mergedSettings(c).motion !== '大字')
    return status('请先套用 Live 副歌大字动效'); if (!await confirmAction('从当前句开始逐字打点？将替换该句既有拍点，可撤销。'))
    return; change(() => { c.beats = []; setCueField(c, 'cut_mode', '逐字打点'); }, '逐字点拍：空格记录每个字，Esc 退出'); charTapping = true; charFirst = null; focusTimeline(); setTime(c.start); if (mediaURL && !playing)
    togglePlay(); }
function tapCharacter() { if(mediaURL&&(video.seeking||video.readyState<2||proxyPending))return status('素材定位中，等待播放后再点拍');const c = chosen(); if (!c)
    return; const t = mediaURL && !video.paused ? video.currentTime : now; const count = [...c.text.replace(/\s/g, '')].length; if (charFirst === null) {
    if (t < projectOffset()) return status('首字时间早于工程偏移，请后移播放头再点拍');
    change(() => { charFirst = t; const dur = c.end - c.start; c.start = t; c.end = t + dur; c.beats = []; project.duration = Math.max(project.duration, c.end); }, '已标记首字');
    if (count <= 1) status('逐字点拍完成，Esc 退出或 Backspace 撤回');
    return;
} if ((c.beats?.length || 0) + 1 >= count) return status('全部字已完成，Esc 退出或 Backspace 撤回'); const offset = Math.round((t - charFirst) * 1000) / 1000; if (offset <= (c.beats || []).at(-1)! || offset <= 0 || t >= c.end)
    return status('拍点必须递增且在句内'); change(() => { c.beats = [...(c.beats || []), offset]; }, '已记录 ' + ((c.beats?.length || 0) + 1) + ' / ' + count + ' 字'); if ((c.beats?.length || 0) + 1 >= count) {
    status('逐字点拍完成，Esc 退出或 Backspace 撤回');
} }
async function chooseOutput() { try {
    const r = await api('/api/output/select', {});
    if (!r.cancelled) {
        outputToken = r.token;
        outputPath = r.path;
        text('output-path', outputPath);setDisabled('output-open',false);
        status('已选择输出目录');
    }
}
catch (e) {
    text('export-message', String(e));
} }
async function inspectOutput(sample: boolean) { const box = el('inspection-list'); box.replaceChildren(); text('inspection-info', '检查中…'); el<HTMLDialogElement>('inspection-dialog').showModal(); try {
    const start = Number(el<HTMLElementTagNameMap['sp-number-field']>('export-start').value), end = Number(el<HTMLElementTagNameMap['sp-number-field']>('export-end').value);
    const issues = await api('/api/preflight', { project, start, end, sample });
    text('inspection-info', issues.length + ' 项问题');
    if (!issues.length)
        box.textContent = '未发现歌词、时间、字体或拍点问题。';
    for (const i of issues) {
        const row = document.createElement('div');
        row.className = 'inspection-row';
        const kind = document.createElement('strong');
        kind.textContent = i.kind;
        const msg = document.createElement('span');
        msg.textContent = i.message;
        const link = document.createElement('button');
        link.textContent = '定位';
        link.disabled = i.time === null && !i.id;
        link.addEventListener('click', () => { if (i.id)
            select(i.id, false); if (i.time !== null)
            setTime(i.time); el<HTMLDialogElement>('inspection-dialog').close(); el<HTMLDialogElement>('export-dialog').close(); });
        row.append(kind, msg, link);
        box.append(row);
    }
}
catch (e) {
    text('inspection-info', '检查失败：' + String(e));
} }
async function saveRecovery() { if (!projectDirty || recoveryBusy || recoveryRevision === editRevision)
    return; recoveryBusy = true; const revision = editRevision; try {
    await api('/api/recovery/save', { project, name: el('project-name').textContent });
    recoveryRevision = revision;
}
catch (e) {
    status('自动恢复快照保存失败：' + String(e));
}
finally {
    recoveryBusy = false;
} }
async function clearRecovery() {
    const revision = editRevision;
    while (recoveryBusy) await new Promise(r => setTimeout(r, 30));
    if (projectDirty || revision !== editRevision) return;
    recoveryBusy = true;
    try { await api('/api/recovery/clear', {}); recoveryRevision = -1; }
    catch (e) { status('恢复快照未清理：' + String(e)); }
    finally { recoveryBusy = false; if (projectDirty) void saveRecovery(); }
}
async function offerRecovery() { try {
    const response = await fetch('/api/recovery');
    const candidates = await response.json();
    if (!response.ok || !candidates.length || projectDirty)
        return;
    const item = candidates[0];
    if (await confirmAction('发现未保存的恢复快照「' + item.name + '」。现在恢复？')) {
        const p = await api('/api/recovery/restore', { id: item.id });
        installProject(p, item.name + ' · 已恢复', null);
        markDirty();
    }
    else if (await confirmAction('是否丢弃该恢复快照？取消将保留到下次。'))
        await api('/api/recovery/restore', { id: item.id, discard: true });
}
catch (e) {
    status('恢复检查失败：' + String(e));
} }
function boxSelect(e: PointerEvent) {
    const lane = el('cue-track');
    if (e.button !== 0 || e.target !== lane) return;
    const r = lane.getBoundingClientRect(), start = e.clientX - r.left;
    const node = document.createElement('div');
    node.className = 'selection-box';
    node.style.top = node.style.bottom = '0';
    let lo = start, hi = start;
    timelineGesture(e, 4, x => {
        const end = clamp(x - r.left, 0, r.width);
        lo = Math.min(start, end);
        hi = Math.max(start, end);
        node.style.left = lo + 'px';
        node.style.width = hi - lo + 'px';
        if (!node.isConnected) lane.append(node);
    }, commit => {
        node.remove();
        if (!commit || lo === hi) return;
        const from = lo / r.width * project.duration, to = hi / r.width * project.duration;
        const ids = project.cues.filter(c => c.start < to && c.end > from).map(c => c.id);
        const add = e.ctrlKey || e.metaKey;
        selectedIds = new Set(add ? [...selectedIds, ...ids] : ids);
        selectedId = ids[0] || (add ? selectedId : '');
        renderAll();
        status('已框选 ' + selectedIds.size + ' 句');
    });
}
function reorderSelection(direction: number) { const c = chosen(); if (!c)
    return; const index = project.cues.indexOf(c), other = project.cues[index + direction]; if (!other)
    return; change(() => { const a = c.line, b = other.line; c.line = b; other.line = a; project.cues.splice(index, 1); project.cues.splice(index + direction, 0, c); }, '字幕原文顺序已调整'); }
function showHelp() { const box = el('operation-content'); if (!el<HTMLDialogElement>('operation-dialog').open)
    el<HTMLDialogElement>('operation-dialog').showModal(); box.replaceChildren(); const pre = document.createElement('div'); pre.style.whiteSpace = 'pre-line'; pre.textContent = 'Ctrl+O 打开工程 · Ctrl+S 保存 · Ctrl+Shift+S 另存为\nCtrl+Z / Ctrl+Y 撤销/重做 · Ctrl+G 风格库 · Ctrl+E 导出 · F5 播放 · F11 专注预览\nCtrl/Shift 点击或时间轴空白拖动框选 · Ctrl+A 全选\nCtrl+C / Ctrl+V 复制/粘贴字幕 · Space 播放/暂停/点拍\nI/O 设置工作区间，M 添加段落 · Esc 结束点拍\n点拍时 Backspace 可撤销最近一次；字幕边缘拖动修剪，中部拖动平移。\n导入 TXT/LRC 后可保留原时间，或为没有时间的行按间隔生成初始时间。\n默认交付真实 ProRes 4444 透明字幕，可选 PNG、VP9、带底片预览。\n工程样式、共享主副歌、本句参数互相区分，原版 JSON 兼容。'; box.append(pre); }
function clickFocus(){const view=el('monitor').closest('.viewer')!;view.classList.toggle('focus-monitor');requestAnimationFrame(sizeStage)}
function bind() {
    listen('project-offset', 'change', () => applyOffset(Number(ctl('project-offset').value)));
    click('reset-offset', () => applyOffset(0));
    installHints();
    click('project-menu', showOperations);

    click('raw-editor', () => void showRaw());
    click('raw-cancel', () => el<HTMLDialogElement>('raw-dialog').close());
    click('raw-apply', () => void applyRaw());
    click('timeline-menu', showOperations);
    click('operation-close', () => el<HTMLDialogElement>('operation-dialog').close());
    click('preset-open', () => { closeGallery(); void showPresets(); });
    click('preset-close', () => el<HTMLDialogElement>('preset-dialog').close());
    click('preset-save', () => void savePreset());
    click('parts-close', () => el<HTMLDialogElement>('parts-dialog').close());
    click('parts-apply', () => void pasteParts());
    el('ruler').addEventListener('pointerdown', rangeDrag);
    el('cue-track').addEventListener('pointerdown', boxSelect);
    click('locate-cue', () => { const c = chosen(); if (c)
        setTime(Math.min(c.end - .001, c.start + Math.min(.6, (c.end - c.start) / 2))); });
    click('focus-monitor',clickFocus);
    el('monitor-edit').addEventListener('pointerdown', monitorDrag);
    el('monitor-edit').addEventListener('dblclick', async () => { const c = chosen(); if (c) {
        const value = await ask('修改字幕文字', c.text);
        if (value !== null)
            change(() => c.text = value);
    } });
    click('gallery-open', showGallery);
    click('gallery-open-2', showGallery);
    click('gallery-close', closeGallery);
    click('gallery-cancel', closeGallery);
    dialog.addEventListener('cancel', stopStyle);
    dialog.addEventListener('close', stopStyle);
    click('gallery-apply', () => { if (gallerySelected) {
        applyCard(gallerySelected, ctl('gallery-scope').value === 'global');
        closeGallery();
    } });
    listen('gallery-scope', 'change', () => setDisabled('gallery-apply', !gallerySelected || (!chosen() && ctl('gallery-scope').value !== 'global')));
    el('category').addEventListener('click', e => { const target = (e.target as HTMLElement).closest('[data-category]') as HTMLElement | null; if (target) {
        category = target.dataset.category || '全部';
        for (const item of el('category').querySelectorAll<Control>('sp-action-button'))
            item.selected = item === target;
        renderGallery();
    } });
    listen('style-search', 'input', renderGallery);
    listen('style-search', 'change', renderGallery);
    listen('cue-search', 'input', renderList);
    listen('cue-search', 'change', renderList);
    listen('cue-text', 'change', () => { let c = chosen(); if (c) {
        const value = String(ctl('cue-text').value);
        if (value.length > 3000)
            return status('单句文字超过 3000 字，未修改');
        change(() => c.text = value);
    } });
    updateNumber('size', 'size', v => clamp(v, 8, 400));
    updateNumber('opacity', 'opacity', v => clamp(v, 0, 100));
    updateNumber('pos-x', 'x', v => clamp(v / 100, 0, 1));
    updateNumber('pos-y', 'y', v => clamp(v / 100, 0, 1));
    updateNumber('position-slider', 'y', v => clamp(v / 100, 0, 1));
    for(const [id,edge] of [['cue-start','left'],['cue-end','right']] as const)listen(id,'change',()=>{
        const c=chosen(),v=Number(ctl(id).value);if(!c||!Number.isFinite(v))return;
        const [lo,hi]=trimBounds(c,project.cues,edge,project.fps,mediaDuration||project.duration,overlap(),projectOffset());
        change(()=>Object.assign(c,trimAt(c,edge,clamp(Math.round(v*1000)/1000,lo,hi))),'字幕边缘已修剪');
    });
    listen('color', 'change', () => { const c = chosen(); if (c)
        change(() => { for (const row of targets())
            setCueField(row, 'ink', rgb(el<HTMLInputElement>('color').value)); }); });
    listen('kana', 'change', () => { const c = chosen(); if (c)
        change(() => { for (const row of targets())
            setCueField(row, 'kana', ctl('kana').checked); }); });
    click('undo', doUndo);
    click('redo', doRedo);
    click('play', togglePlay);
    click('checker', () => { checker = !checker; el('stage').classList.toggle('grid', checker); ctl('checker').selected = checker; });
    click('loop', () => { loop = !loop; ctl('loop').selected = loop; status(loop ? '循环当前句' : '循环关闭'); });
    click('frame-prev', () => setTime(now - 1 / project.fps));
    click('frame-next', () => setTime(now + 1 / project.fps));
    click('prev', () => { const c = chosen(), i = c ? project.cues.indexOf(c) : 0; if (i > 0)
        select(project.cues[i - 1].id, true); });
    click('next', () => { const c = chosen(), i = c ? project.cues.indexOf(c) : -1; if (i + 1 < project.cues.length)
        select(project.cues[i + 1].id, true); });
    listen('ruler', 'click', e => seekFromEvent(e as MouseEvent));
    listen('cue-track', 'click', e => { if (e.target === el('cue-track'))
        seekFromEvent(e as MouseEvent); });
    listen('zoom', 'change', () => { zoom = Number(ctl('zoom').value) || 1; renderTimeline(); });
    click('add-cue',async ()=>{
        if(tapping||charTapping)return status('请先结束点拍');
        const frame=1/Math.max(1,project.fps),start=Math.round(now*1000)/1000,limit=mediaDuration||project.duration;
        if(start<Math.max(0,Number(project.globalSettings?.offset||0))||start+frame>limit)return status('当前位置不足一帧，或整体偏移使起点为负');
        const ordered=[...project.cues].sort((a,b)=>a.start-b.start),upcoming=ordered.find(c=>c.start>=start),previous=ordered.filter(c=>c.start<start).at(-1);
        if(upcoming&&upcoming.start-start<frame)return status('当前位置与已有字幕起点过近');
        if(previous&&((previous.beats||[]).some(v=>previous.start+v+frame>start)||start-previous.start<frame))return status('请在最后一个拍点后或至少一帧后添加');
        const value=await ask('添加字幕 · '+fmt(start)+(previous&&previous.end>start?'，上一句将在此结束':''));
        if(!value?.trim())return;
        const st=project.globalSettings||defaults,c:Cue={id:crypto.randomUUID(),start,end:Math.min(limit,start+2.8,upcoming?.start??Infinity),text:value.trim(),card:st.collection||'手写',size:Number(st.size||96),x:Number(st.pos_x||.5),y:Number(st.pos_y||.83),opacity:Number(st.opacity||94),settings:clone(st),inherits:Object.keys(st),kana:st.kana??true};
        change(()=>{if(previous&&previous.end>start)previous.end=start;const index=upcoming?project.cues.indexOf(upcoming):project.cues.length;project.cues.splice(index,0,c);selectedId=c.id;selectedIds=new Set([c.id])},'已新增字幕');
    });
    click('delete-cue', () => {
        if (tapping || charTapping) return status('请先结束点拍');
        const ids = new Set(targets().map(c => c.id));
        if (ids.size) change(() => { project.cues = project.cues.filter(c => !ids.has(c.id)); }, '已删除 ' + ids.size + ' 句字幕，可撤销');
    });
    click('split',()=>{
        const c=chosen();
        if(!c||targets().length!==1||tapping||charTapping)return status('请选中一条已定时字幕');
        const cut=Math.round(now*1000)/1000,next=project.cues.filter(v=>v.id!==c.id&&v.start>=c.start).sort((a,b)=>a.start-b.start)[0];
        let parts:[Cue,Cue];
        try {parts=splitCue(c,cut,crypto.randomUUID(),Math.min(c.end,next?.start??Infinity))}catch(e){return status(String(e))}
        change(()=>{const [first,second]=parts;Object.assign(c,first);const i=project.cues.indexOf(c);project.cues.splice(i+1,0,second);selectedId=second.id;selectedIds=new Set([second.id])},'已分割，保留原始文字和结束时间');
    });
    click('reset-cue', () => { const c = chosen(); if (c)
        change(() => { c.x = .5; c.y = .75; c.size = 76; c.opacity = 94; c.settings = clone(styleDefaults[c.card] || defaults); c.inherits = []; delete c.color; }, '已重设本句属性'); });
    click('open-media', () => void selectMedia());
    click('mute', () => { video.muted = !video.muted; ctl('mute').selected = video.muted; text('mute-label', video.muted ? '静音' : '声音'); });
    click('save-project', () => void saveNative());
    click('open-project', () => void openNative());
    click('import-txt', () => el<HTMLDialogElement>('txt-dialog').showModal());
    click('txt-cancel', () => el<HTMLDialogElement>('txt-dialog').close());
    click('txt-choose', () => { el<HTMLDialogElement>('txt-dialog').close(); el<HTMLInputElement>('txt-input').click(); });
    el<HTMLInputElement>('txt-input').addEventListener('change', () => void importText());
    el<HTMLInputElement>('project-input').addEventListener('change', () => { const f = el<HTMLInputElement>('project-input').files?.[0]; if (f)
        void openFile(f, null); });
    click('scope-cue', () => { globalScope = false; sharedScope = ''; renderAdvanced(); });
    click('scope-global', () => { globalScope = true; sharedScope = ''; renderAdvanced(); });
    click('scope-verse', () => { globalScope = false; sharedScope = '主歌'; renderAdvanced(); });
    click('scope-chorus', () => { globalScope = false; sharedScope = '副歌'; renderAdvanced(); });
    click('tap-mode', () => { if (!project.untimed && !tapping)
        return; tapping = !tapping; ctl('tap-mode').selected = tapping; status(tapping ? '点拍中：播放素材，每次空格标记下一句，Esc 退出' : '已退出点拍'); if(tapping)focusTimeline();if (tapping && !playing && mediaURL)togglePlay();else if(!tapping&&playing)togglePlay(); });
    click('snap', () => { snap = !snap; ctl('snap').selected = snap; status(snap ? '自动吸附已开启' : '自动吸附已关闭'); });
    window.addEventListener('beforeunload', e => { if (projectDirty) {
        e.preventDefault();
        e.returnValue = '';
    } });
    click('output-select', () => void chooseOutput());click('output-open',()=>{if(outputToken)void api('/api/output/open',{token:outputToken}).catch(e=>text('export-message',String(e)))})
    click('preflight', () => void inspectOutput(false));
    click('preflight-sample', () => void inspectOutput(true));
    click('inspection-close', () => el<HTMLDialogElement>('inspection-dialog').close());
    click('export', showExport);
    click('export-go', () => void startExport());
    click('export-cancel', () => void closeExport());
    click('export-download', downloadExport);
    el<HTMLDialogElement>('export-dialog').addEventListener('cancel', e => { e.preventDefault(); void closeExport(); });
    const tapKeys=new Set<string>();
    document.addEventListener('keydown', e=>{
        if(document.querySelector('dialog[open]') || (e.target as Element).closest('.inspector, .project-offset')) return;
        if(!(tapping||charTapping)||!['Space','Backspace','Escape'].includes(e.code))return;
        e.preventDefault();e.stopImmediatePropagation();tapKeys.add(e.code);
        if(e.repeat)return;
        if(e.code==='Space'){if(charTapping)tapCharacter();else void tapNext()}
        else if(e.code==='Backspace')doUndo();
        else exitTap();
    },true);
    document.addEventListener('keyup',e=>{if(tapKeys.delete(e.code)){e.preventDefault();e.stopImmediatePropagation()}},true);
    document.addEventListener('keydown', e => { const t = e.composedPath()[0] as HTMLElement; if (document.querySelector('dialog[open]')) return; if (e.defaultPrevented || ((e.target as Element).closest('.inspector') && !e.ctrlKey)) return; if ((t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement || t.isContentEditable) && !(e.ctrlKey && ['s','o','g','e'].includes(e.key.toLowerCase())))
        return; if (e.ctrlKey && e.key.toLowerCase() === 's') {
        e.preventDefault();
        if (t instanceof HTMLInputElement && e.target === el('project-offset')) t.blur();
        void saveNative(e.shiftKey);
    }
    else if (e.ctrlKey && e.key.toLowerCase() === 'o') {
        e.preventDefault();
        void openNative();
    }
    else if (e.ctrlKey && e.key.toLowerCase() === 'z') {
        e.preventDefault();
        e.shiftKey ? doRedo() : doUndo();
    }
    else if (e.ctrlKey && e.key.toLowerCase() === 'y') {
        e.preventDefault();
        doRedo();
    }
    else if(e.ctrlKey&&e.key.toLowerCase()==='e'){e.preventDefault();showExport()}
    else if(e.key==='F5'){e.preventDefault();togglePlay()}
    else if(e.key==='F11'){e.preventDefault();clickFocus()}
    else if (e.ctrlKey && e.key.toLowerCase() === 'g') {
        e.preventDefault();
        showGallery();
    }
    else if (e.code === 'Space' && !dialog.open) {
        e.preventDefault();
        if (charTapping)
            tapCharacter();
        else if (tapping)
            void tapNext();
        else
            togglePlay();
    }
    else if (e.key === 'Delete' && !e.repeat && !cancelGesture && !(e.target as Element).closest('.project-offset')) {
        e.preventDefault();
        el('delete-cue').click();
    }
    else if (e.key === 'Backspace' && (tapping || charTapping)) {
        e.preventDefault();
        doUndo();
    }
    else if (e.key === 'Escape' && (tapping || charTapping)) {
        tapping = false;
        charTapping = false;
        charFirst = null;
        ctl('tap-mode').selected = false;
        status('已退出点拍');
    }
    else if (e.key.toLowerCase() === 'i') {
        setRange(0);
    }
    else if (e.key.toLowerCase() === 'o') {
        setRange(1);
    }
    else if (e.key.toLowerCase() === 'm') {
        addMarker();
    }
    else if (e.key === 'F1') {
        e.preventDefault();
        showHelp();
    }
    else if (e.ctrlKey && e.key.toLowerCase() === 'a') {
        e.preventDefault();
        selectedIds = new Set(project.cues.map(c => c.id));
        renderAll();
    }
    else if (e.ctrlKey && e.key.toLowerCase() === 'c') {
        e.preventDefault();
        copySelection(false);
    }
    else if (e.ctrlKey && e.key.toLowerCase() === 'v') {
        e.preventDefault();
        pasteSelection(false);
    }
    else if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.code) && document.activeElement?.closest('#monitor-edit')) {
        e.preventDefault();
        const c = chosen();
        if (c) {
            const step = e.shiftKey ? 10 : 1;
            change(() => { if (e.code === 'ArrowLeft' || e.code === 'ArrowRight')
                setCueField(c, 'pos_x', String(clamp(c.x + (e.code === 'ArrowLeft' ? -1 : 1) * step / project.width, 0, 1)));
            else
                setCueField(c, 'pos_y', String(clamp(c.y + (e.code === 'ArrowUp' ? -1 : 1) * step / project.height, 0, 1))); }, '已微调字幕位置');
        }
    }
    else if (e.code === 'ArrowLeft' && !dialog.open) {
        e.preventDefault();
        setTime(now - 1 / project.fps);
    }
    else if (e.code === 'ArrowRight' && !dialog.open) {
        e.preventDefault();
        setTime(now + 1 / project.fps);
    } });
    new ResizeObserver(() => { if (project)
        sizeStage(); }).observe(el('monitor'));
    window.addEventListener('resize', () => requestAnimationFrame(fitWorkspace));
    customElements.whenDefined('sp-split-view').then(() => requestAnimationFrame(fitWorkspace));
}
async function start() { try {
    const response = await fetch('/api/init');
    if (!response.ok)
        throw Error('无法连接本地服务');
    const init: Init = await response.json();
    project = init.demo;
    styles = init.styles;
    schema = init.schema;
    defaults = init.defaults;
    styleDefaults = init.styleDefaults;
    stylePatches = init.stylePatches;
    project.globalSettings = clone(defaults);
    project.cues.forEach(c => { c.id = crypto.randomUUID(); c.settings = clone(styleDefaults[c.card]); });
    selectedId = project.cues[0]?.id || ''; selectedIds = new Set(selectedId ? [selectedId] : []);
    bind();
    renderAll();
    window.setInterval(() => void saveRecovery(), 12000);
    void offerRecovery();
    status('本地引擎已连接 · ' + init.engine + ' · ' + styles.length + ' 个真实风格');
}
catch (e) {
    status('启动失败：' + String(e));
    text('engine-state', '引擎不可用');
} }
void start();
