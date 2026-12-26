/** Domain model and pure editing operations for the Spectrum workbench.
 * Keep browser, DOM, I/O, and the Python renderer out of this module.
 */
export type Settings = Record<string, any>;
export type Field = [
    string,
    string,
    string,
    ...any[]
];
export type Cue = {
    id: string;
    line?: number;
    start: number;
    end: number;
    text: string;
    card: string;
    size: number;
    x: number;
    y: number;
    opacity: number;
    color?: string;
    kana?: boolean;
    settings?: Settings;
    beats?: number[];
    inherits?: string[];
    sharedSection?: string | null;
    sharedInherits?: string[];
    variants?: Record<string, Settings>;
    presetName?: string;
};
export type Project = {
    width: number;
    height: number;
    fps: number;
    duration: number;
    offsetBaseDuration?: number;
    cues: Cue[];
    native?: any;
    baseline?: Cue[];
    globalSettings?: Settings;
    profiles?: Record<string, Settings>;
    warnings?: string[];
    untimed?: number;
    untimedRows?: {
        line: number;
        text: string;
    }[];
    videoPath?: string;
    encoding?: string;
};
export type Style = {
    name: string;
    text: string;
    description: string;
    light: string;
    dark: string;
    duration: number;
    still: number;
    category: string;
};
export type Init = {
    demo: Project;
    styles: Style[];
    engine: string;
    preview_fps: number;
    schema: [
        string,
        Field[]
    ][];
    defaults: Settings;
    styleDefaults: Record<string, Settings>;
    stylePatches: Record<string, Settings>;
};
export const clone = <T,>(data: T): T => JSON.parse(JSON.stringify(data));
export const clamp = (n: number, a: number, b: number) => Math.min(b, Math.max(a, n));
// Cue times are on the playback clock. Native lyric timestamps exclude the offset.
export function withProjectOffset(project: Project, offset: number, mediaDuration: number): Project {
    const previous = Number(project.globalSettings?.offset || 0);
    const delta = offset - previous;
    const shift = (time: number) => Math.round((time + delta) * 1e9) / 1e9;
    const cues = project.cues.map(c => ({ ...c, start: shift(c.start), end: shift(c.end) }));
    const music = project.native?.music;
    const anchors = [...(music?.range || []), ...(music?.markers || []).map((m: any) => m.time)].filter(Number.isFinite);
    // Keep intentional empty tail space, but do not accumulate it on repeated nudges.
    const last = Math.max(0, ...project.cues.map(c => c.end));
    const base = mediaDuration || project.offsetBaseDuration ||
        (previous > 0 && last && project.duration - last < 1 / project.fps
            ? Math.max(1, project.duration - previous) : project.duration);
    const duration = Math.max(base, ...anchors, ...cues.map(c => c.end));
    if (!Number.isFinite(duration) || duration > 12 * 3600)
        throw Error('偏移后工程将超出 12 小时上限');
    return { ...project, cues, duration, offsetBaseDuration: base,
        globalSettings: { ...project.globalSettings, offset: String(offset) } };
}
export function formatTime(t: number): string {
    const raw = Math.round(Math.abs(t) * 100);
    const minutes = Math.floor(raw / 6000), seconds = (raw % 6000) / 100;
    return (t < 0 ? '−' : '') + String(minutes).padStart(2, '0') + ':' + seconds.toFixed(2).padStart(5, '0');
}
export function timecode(t: number, fps: number): string {
    const frame = Math.max(0, Math.floor(t * fps + 1e-8));
    const nominal = Math.max(1, Math.round(fps));
    const s = Math.floor(frame / nominal), ff = frame % nominal;
    return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60, ff].map(v => String(v).padStart(2, '0')).join(':');
}
export function cueOverlap(left: Cue, right: Cue, allowed: number): number {
    const isLive = (cue: Cue) => cue.settings?.style === 'M' && ['打字', '大字'].includes(cue.settings?.motion);
    return isLive(left) || isLive(right) ? 0 : Math.max(0, Number.isFinite(allowed) ? allowed : .12);
}
export function movementBounds(cues: readonly Cue[], ids: ReadonlySet<string>, duration: number, allowed = 0, offset = 0, fps = 25): [number, number] {
    const ordered = [...cues].sort((a,b)=>a.start-b.start);
    const frame = 1 / Math.max(1, fps);
    if (!ordered.some(c=>ids.has(c.id))) return [0,0];
    let lower = -Infinity, upper = Infinity;
    ordered.forEach((row,i) => {
        if (!ids.has(row.id)) return;
        lower = Math.max(lower, Math.min(0, Math.max(0,offset)-row.start));
        upper = Math.min(upper, Math.max(0,duration-row.end));
        const before=ordered[i-1], after=ordered[i+1];
        if (before&&!ids.has(before.id)) {
            const bound=Math.max(before.start+frame,before.end-cueOverlap(before,row,allowed));
            lower=Math.max(lower,Math.min(0,bound-row.start));
        }
        if(after&&!ids.has(after.id)) {
            const bound=Math.min(after.start-frame-row.start,after.start-row.end+cueOverlap(row,after,allowed));
            upper=Math.min(upper,Math.max(0,bound));
        }
    });
    return [lower,upper];
}
export function trimBounds(cue:Cue, cues:readonly Cue[], edge:'left'|'right', fps:number, duration:number, allowed=.12, offset=0):[number,number] {
    const ordered=[...cues].sort((a,b)=>a.start-b.start),i=ordered.findIndex(c=>c.id===cue.id);
    const previous=ordered[i-1], next=ordered[i+1], frame=1/Math.max(1,fps), beats=cue.beats||[];
    if(edge==='left') {
        let low=Math.min(cue.start,Math.max(0,offset));
        if(previous) low=Math.max(low,Math.min(cue.start,Math.max(previous.start+frame,previous.end-cueOverlap(previous,cue,allowed))));
        const hi=Math.min(cue.end-frame, beats.length?cue.start+beats[0]-.001:Infinity, next?next.start-frame:Infinity);
        return [low,Math.max(cue.start,hi)];
    }
    const low=cue.start+Math.max(frame,beats.length?beats.at(-1)!+frame:0);
    let hi=Math.max(cue.end,duration);
    if(next) hi=Math.min(hi,Math.max(cue.end,next.start+cueOverlap(cue,next,allowed)));
    return [Math.min(low,cue.end),hi];
}
export function snapInterval(candidate: number, duration: number, id: string, project: Project, playhead: number, width: number, enabled: boolean, onsets: readonly number[], lo: number, hi: number, selected: ReadonlySet<string> = new Set()): [
    number,
    number | null
] {
    if (!enabled)
        return [clamp(candidate, lo, hi), null];
    let best = clamp(candidate, lo, hi), line: number | null = null, dist = 9 / Math.max(1, width) * project.duration;
    const points = [playhead, 0, project.duration, ...project.cues.filter(c => c.id !== id && !selected.has(c.id)).flatMap(c => [c.start, c.end]),
        ...(project.native?.music?.markers || []).map((m: any) => m.time),
        ...(project.native?.music?.range || []).filter((v: any) => typeof v === 'number'),
        ...onsets.filter(v => Math.abs(v - candidate) < .12 || Math.abs(v - candidate - duration) < .12)];
    for (const target of points) {
        for (const edge of [0, duration]) {
            const value = target - edge, distance = Math.abs(value - candidate);
            if (value >= lo && value <= hi && distance < dist) {
                dist = distance;
                best = value;
                line = target;
            }
        }
    }
    return [best, line];
}
export function trimAt(cue:Cue, edge:'left'|'right', time:number):Cue {
    const result=clone(cue);
    if(edge==='left'){
        result.start=time;
        result.beats=(cue.beats||[]).map(v=>Math.round((cue.start+v-time)*1000)/1000);
    }else result.end=time;
    return result;
}
export function splitCue(source:Cue,cut:number,newId:string,splitEnd=source.end):[Cue,Cue] {
    const characters=[...source.text];
    if(!(cut>source.start+.05&&cut<splitEnd-.05)||characters.length<2)throw Error('请将播放头放在至少两个字的本句中间');
    const first=clone(source),second=clone(source),delta=Math.round((cut-source.start)*1000)/1000,beats=source.beats||[];
    let k=Math.max(1,Math.min(characters.length-1,Math.round(characters.length*delta/(splitEnd-source.start))));
    if(beats.length){
        const positions=characters.flatMap((c,i)=>c.trim()?[i]:[]);
        if(positions.length<2)throw Error('本句没有足够可拆分的字');
        const count=Math.min(positions.length-1,1+beats.filter(v=>v<delta).length);
        k=positions[count];
        first.beats=beats.slice(0,count-1);
        second.beats=beats.slice(count).filter(v=>v>delta).map(v=>Math.round((v-delta)*1000)/1000);
    }else{first.beats=[];second.beats=[];}
    first.text=characters.slice(0,k).join('').trimEnd();
    second.text=characters.slice(k).join('').trimStart();
    if(!first.text||!second.text)throw Error('拆分后字幕不能为空');
    first.end=cut;second.id=newId;delete second.line;second.start=cut;
    return [first,second];
}
export function pasteAt(cues: readonly Cue[], start: number, target: number, ratio: number, makeId: () => string): Cue[] {
    if (!Number.isFinite(target) || !Number.isFinite(ratio) || ratio <= 0)
        throw Error('Invalid paste range');
    return cues.map(c => {
        const item = clone(c);
        item.id = makeId();
        delete item.line;
        item.start = Math.round((target + (c.start - start) * ratio)*1000)/1000;
        item.end = Math.round((target + (c.end - start) * ratio)*1000)/1000;
        item.beats = c.beats?.map(v => Math.round(v * ratio * 1000) / 1000);
        if(item.end-item.start<.0009||item.beats?.some((v,i,a)=>v<.001||v>=item.end-item.start||i>0&&v<=a[i-1]))throw Error('区间太短，字幕或拍点没有可用时长');
        return item;
    });
}
