/**
 * Reproducible real browser regression. Isolated generated silent media, local server,
 * native JSON downloads and file pickers; no personal paths, presets or recovery files.
 */
import { chromium } from 'playwright';
import * as fs from 'node:fs/promises';
import { existsSync } from 'node:fs';
import * as path from 'node:path';
import { tmpdir } from 'node:os';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { once } from 'node:events';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const dir=await fs.mkdtemp(path.join(tmpdir(),'subfx-v07-ui-'));
const python=process.env.SUBFX_PYTHON || (existsSync(path.join(root,'python','python.exe'))?path.join(root,'python','python.exe'):'python');
const ff=path.join(root,'ffmpeg.exe');
const env={...process.env,PYTHONUTF8:'1',SUBFX_V07_RECOVERY_DIR:path.join(dir,'recovery'),SUBFX_V07_PRESET_PATH:path.join(dir,'presets.json')};
let service=null,browser=null;
const serverCode=[
    'import sys,os,threading',
    'sys.path.insert(0,os.getcwd()); sys.path.insert(0,os.path.join(os.getcwd(),"frontend"))',
    'import server as S',
    'app=S.ThreadingHTTPServer(("127.0.0.1",0),S.Handler)',
    'worker=threading.Thread(target=app.serve_forever,daemon=True); worker.start()',
    'print("UI_TEST_URL=http://127.0.0.1:"+str(app.server_port)+"/",flush=True)',
    'try: sys.stdin.readline()',
    'finally: app.shutdown(); app.server_close(); S.clean_jobs(); worker.join(timeout=5)'
].join('\n');
function ffmpeg(args){const p=spawnSync(ff,['-hide_banner','-loglevel','error','-y',...args],{encoding:null,maxBuffer:64*1024*1024,cwd:root});if(p.status!==0)throw Error('FFmpeg: '+String(p.stderr));return p.stdout;}
async function startServer(){
    service=spawn(python,['-B','-u','-c',serverCode],{cwd:root,env,stdio:['pipe','pipe','inherit'],windowsHide:true});
    return new Promise((resolve,reject)=>{
        let out='';const timer=setTimeout(()=>reject(Error('Local test server did not start')),20000);
        service.once('error',e=>{clearTimeout(timer);reject(e)});
        service.once('exit',code=>{clearTimeout(timer);reject(Error('Local test server exited: '+code))});
        service.stdout.on('data',chunk=>{out+=chunk.toString();const m=out.match(/UI_TEST_URL=(http:\/\/127\.0\.0\.1:\d+\/)/);if(m){clearTimeout(timer);resolve(m[1])}});
    })
}
async function stopServer(){
    if(!service)return;
    const child=service;service=null;
    if(child.exitCode===null){
        child.stdin.end('\n');
        await new Promise(resolve=>{let timeout=setTimeout(resolve,12000);child.once('exit',()=>{clearTimeout(timeout);resolve()})});
        if(child.exitCode===null)child.kill();
    }
    const files=await fs.readdir(tmpdir());
    const stale=files.filter(n=>n.startsWith('subfx-v07-proxy-'+child.pid+'-')||n.startsWith('subfx-v07-result-'+child.pid+'-')||n.startsWith('subfx-v07-delivery-'+child.pid+'-'));
    if(stale.length)throw Error('Test service left temporary media: '+stale.join(', '));
}
function mkfixture(){
    ffmpeg(['-f','lavfi','-i','testsrc2=size=640x360:rate=25:duration=16','-f','lavfi','-i','anullsrc=r=48000:cl=mono','-t','16','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',path.join(dir,'fixture.mp4')]);
    ffmpeg(['-i',path.join(dir,'fixture.mp4'),'-t','5','-vf','scale=320:180,setsar=2/1','-c:v','prores_ks','-profile:v','2','-c:a','pcm_s16le',path.join(dir,'fixture-prores.mov')]);
}

const launch = channel => chromium.launch({headless:true, ...(process.env.SUBFX_CHROMIUM
    ? {executablePath:process.env.SUBFX_CHROMIUM} : channel==='bundled' ? {} : {channel})});

async function acceptDecisions(page, dialogs) {
    await page.exposeFunction('decisionOpened', async message => {
        dialogs.push(message);
        const dialog=page.locator('dialog.decision[open]');
        if(await dialog.locator('input').isVisible())
            await dialog.locator('input').fill(message.includes('新名称')?'回归预设更名':message.includes('添加字幕')?'新测试字幕':'回归段落');
        await dialog.locator('button[type=submit]').click();
    });
    await page.addInitScript(()=>{
        new MutationObserver(records => {
            for(const {target} of records)
                if(target.matches('dialog.decision[open]')) window.decisionOpened(target.querySelector('h2').textContent);
        }).observe(document,{subtree:true,attributes:true,attributeFilter:['open']});
    });
}
const execute=async (page) => {
    const assert = (ok, msg) => { if (!ok) throw Error(msg); };
    assert(path.basename(dir).startsWith('subfx-v07-ui-'), 'Test directory must be isolated: '+dir);
    const results = [];
    const errors = [];const external=[];page.on('request',r=>{const url=new URL(r.url());if(url.protocol==='http:'||url.protocol==='https:'){if(url.hostname!=='127.0.0.1')external.push(r.url())}});
    const log = (label) => { results.push(label); console.log('PASS '+label); };
    const click = async (id) => page.locator('#'+id).click();
    const wait = async (id, expression) => {try{await page.waitForFunction(([id,source])=>new RegExp(source).test(document.getElementById(id)?.textContent||''),[id,expression],{timeout:20000});}catch(e){console.error('WAIT',id,expression,await page.locator('#'+id).textContent(),await page.locator('video').evaluate(v=>({time:v.currentTime,paused:v.paused,ended:v.ended})));throw e}};
    const count = () => page.locator('#cue-track .clip').count();
    const choose = (name, mods=[]) => page.locator('#cue-list .cue').filter({hasText:name}).first().click({modifiers:mods});
    const op = async (name) => {await click('timeline-menu');await page.locator('#operation-dialog').getByRole('button',{name,exact:true}).click();};
    const value = (id) => page.locator('#'+id).evaluate(e=>String(e.value));
    const fill = async (id, val) => { const field=page.locator('#'+id+' input');await field.fill(String(val));await field.press('Tab');};
    const pick = async (id, option) => {
        await click(id);
        await page.locator('#'+id+' sp-menu-item[value="'+option+'"]').click();
        await page.waitForFunction(([id,v])=>{const field=document.getElementById(id);return !field.open&&field.value===v},[id,option]);
    };
    const selectCard = async (name, scope='cue') => { await click('gallery-open');await pick('gallery-scope',scope);await page.locator('.gallery-card').filter({hasText:name}).first().click();await click('gallery-apply');await wait('status','已套用'); };
    const saved = async () => {
        const pending=page.waitForEvent('download',{timeout:20000});const req=page.waitForRequest(r=>r.method()==='POST'&&r.url().endsWith('/api/project/save'));const response=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/api/project/save'))
        await click('save-project');const [dl,request,res]=await Promise.all([pending,req,response]);
        const out=dir+'/roundtrip.json';await dl.saveAs(out);
        await wait('save-state','已保存');return {file:await res.json(),state:request.postDataJSON().project};
    };
    const open = async (data) => { const pending=page.waitForEvent('filechooser',{timeout:10000});await click('open-project');const fc=await pending;await fc.setFiles(data);await wait('status','已打开'); };
    const openDetails = async (group) => {const d=page.locator('sp-accordion-item[data-group="'+group+'"]');if ((await d.getAttribute('open'))===null)await d.locator('button#header').click();};
    const ruler = async (t, total) => {const box=await page.locator('#ruler').boundingBox();await page.mouse.click(box.x+box.width*t/total,box.y+box.height/2);};
    const dialogs=[];
    await acceptDecisions(page,dialogs);
    page.on('pageerror', e=>errors.push(String(e)));
    await page.addInitScript(()=>{Object.defineProperty(window,'showOpenFilePicker',{value:undefined,configurable:true});Object.defineProperty(window,'showSaveFilePicker',{value:undefined,configurable:true});});
    await page.reload();await wait('status','本地引擎已连接');
    assert(await count()===3,'Demo cue count');
    const galleryCalls=[];
    page.on('request',r=>{if(r.url().includes('/api/gallery?')&&r.url().includes(encodeURIComponent('氛围')))galleryCalls.push(r.url());});
    await click('gallery-open');
    const card=page.locator('.gallery-card').filter({hasText:'氛围'}).first();await card.hover();
    await page.waitForFunction(()=>[...document.querySelectorAll('.gallery-card')].some(x=>x.textContent.includes('氛围')&&x.classList.contains('animating')));
    assert(await page.locator('.gallery-card').count()===12,'All style cards');
    await page.waitForFunction(()=>document.querySelector('.gallery-card.animating img')?.src.startsWith('blob:'));
    const firstFrame=await card.locator('img').getAttribute('src');
    await page.waitForFunction(src=>document.querySelector('.gallery-card.animating img')?.src!==src,firstFrame);
    await page.locator('#gallery-selected').hover();
    assert(await page.locator('.gallery-card.animating').count()===0,'Hover exit stops preview');
    await card.focus();
    await page.waitForFunction(()=>document.querySelector('.gallery-card.animating img')?.src.startsWith('blob:'));
    await page.keyboard.press('Tab');
    assert(!(await card.evaluate(e=>e.classList.contains('animating'))),'Blur stops previous preview');
    await card.click();
    assert(await page.locator('#gallery-dialog').isVisible() && await page.locator('#current-style').textContent()!=='氛围','Selection waits for confirmation');
    await click('gallery-apply');await wait('status','已套用');
    assert(await page.locator('#current-style').textContent()==='氛围','Gallery applied confirmed card');
    assert(new Set(galleryCalls).size>=2,'Real gallery hover requested multiple frames');
    await click('undo');assert(await page.locator('#current-style').textContent()==='夏日','Gallery undo');
    await click('redo');assert(await page.locator('#current-style').textContent()==='氛围','Gallery redo');log('12-style gallery hover renders real frames, confirm/undo/redo');
    const init=await (await page.request.get(new URL('/api/init',page.url()).href)).json();
    const fixture={format:'subtitle-studio/2',lyrics:'# 人工测试工程\n[00:00.50] さくら\n[00:03.00] あした\n[00:06.00] あおい @主歌\n[00:09.00] 空光星 @副歌\nまだ時間なし\n',video:dir+'/fixture.mp4',params:{...init.defaults,lead:'0'},live_profiles:{},output:{name:'ui-regression',out_dir:'',fmt_prores:true,fmt_webm:false,fmt_png:false,fmt_preview:false,fmt_burned:false}};
    await fs.writeFile(path.join(dir,'fixture.json'),JSON.stringify(fixture),'utf8');await open(dir+'/fixture.json');assert(await count()===4,'Native load count');assert(await page.locator('#cue-count').textContent().then(v=>v.includes('1 待点拍')),'Untimed preserved');
    let s=await saved();assert(s.file.lyrics===fixture.lyrics,'Exact raw native roundtrip');assert(s.file.video===fixture.video,'Original media path');log('Real open-file and save-download UI, exact native JSON/untimed/raw/path preservation');
    await open(dir+'/roundtrip.json');assert(await count()===4,'Reopen downloaded native file');
    await click('raw-editor');await page.locator('#raw-text').fill(fixture.lyrics+'# QA note\n');await click('raw-apply');await wait('status','已应用原文');
    let rawSaved=await saved();assert(rawSaved.file.lyrics.endsWith('# QA note\n'),'Real raw editor comment preserved');await click('undo');
    await click('scope-global');await selectCard('氛围','global');let globalSaved=await saved();assert(globalSaved.state.globalSettings.collection==='氛围','Global style library range');await click('undo');await click('scope-cue');log('Real raw editor and global style apply/undo');
    // Scope / multiselect / inheritance.
    await choose('さくら');await choose('あした',['Control']);assert((await page.locator('#selected-label').textContent()).includes('2 句'),'Ctrl mixed selection');
    await click('scope-global');await fill('param-size',110);await wait('status','工程默认');
    s=await saved();assert(s.state.cues[0].size===110&&s.state.cues[1].size===110,'Global inheritance both rows');
    await click('scope-cue');await choose('さくら');await choose('あした',['Control']);await openDetails('字体与字形');
    const group=page.locator('sp-accordion-item[data-group="字体与字形"]');
    await group.locator('button#header').click();
    await group.locator('.advanced-grid').waitFor({state:'hidden'});
    await openDetails('字体与字形');
    // Reproduce focus-induced ancestor scrolling under CI-like CPU pressure.
    const pickerCDP=await page.context().newCDPSession(page);
    await pickerCDP.send('Emulation.setCPUThrottlingRate',{rate:4});
    try {
        for(const [index,key] of ['Enter','Space','ArrowDown','ArrowUp','Enter'].entries()){
            if(index){
                await click('scope-global');await click('scope-cue');await openDetails('字体与字形');
            }
            await click('param-font_label');
            await page.locator('#param-font_label sp-menu-item').first().waitFor();
            await page.keyboard.press('Escape');
            await page.waitForFunction(()=>document.activeElement.id==='param-font_label' && !document.activeElement.open);
            await page.locator('#param-font_label').evaluate(e=>e.updateComplete);
            await page.locator('#param-font_label sp-menu-item').first().waitFor({state:'hidden'});
            if(index===1){
                // Real Tab traversal, not just programmatic focus.
                for(let n=0;n<5 && await page.evaluate(()=>document.activeElement.id)!=='param-thickness';n++)
                    await page.keyboard.press('Tab');
                assert(await page.evaluate(()=>document.activeElement.id)==='param-thickness','Tab reaches next picker');
            }else await page.locator('#param-thickness').focus();
            await page.keyboard.press(key);
            await page.waitForFunction(()=>{const p=document.querySelector('#param-thickness');return p.open && document.activeElement.tagName==='SP-MENU-ITEM' && p.contains(document.activeElement)},null,{polling:100,timeout:10000});
            if(index!==4){
                await page.keyboard.press('Escape');
                await page.waitForFunction(()=>document.activeElement.id==='param-thickness' && !document.activeElement.open);
                await page.locator('#param-thickness sp-menu-item').first().waitFor({state:'hidden'});
            }
        }
    } finally {await pickerCDP.send('Emulation.setCPUThrottlingRate',{rate:1});await pickerCDP.detach();}
    await page.keyboard.press('Home');
    await page.keyboard.press('Enter');
    await page.waitForFunction(()=>!document.querySelector('#param-thickness').open);
    await page.waitForFunction(()=>document.activeElement.id==='param-thickness');
    assert(await value('param-thickness')==='很细','Keyboard picker value after rerender');
    await pick('param-thickness','粗');await wait('status','已修改');s=await saved();
    assert(s.state.cues[0].settings.thickness==='粗'&&s.state.cues[1].settings.thickness==='粗','Bulk style change');
    await choose('あした',['Control']);assert((await page.locator('#selected-label').textContent()).includes('第 01'),'Ctrl deselect keeps remaining primary');
    await click('scope-verse');await fill('param-size',121);await wait('status','已修改共享主歌');
    s=await saved();assert(s.state.cues.find(c=>c.text==='あおい').size===121,'Verse inheritance');
    await click('scope-chorus');await fill('param-size',67);await wait('status','已修改共享副歌');
    s=await saved();assert(s.state.cues.find(c=>c.text==='空光星').size===67,'Chorus inheritance');
    await click('scope-cue');await choose('さくら');await selectCard('日记');await choose('あした');await selectCard('情绪');log('Global and per-cue scopes, Ctrl multiselect/deselect, both shared profiles, style switching');
    // Actual relink and waveform, then timeline operations.
    // Capture the real initial-decode watchdog so the test can place its
    // deadline deterministically inside a genuine later browser seek.
    await page.evaluate(()=>{
        const original=window.setTimeout;
        window.setTimeout=function(callback,delay,...args){
            const id=original.call(window,callback,delay,...args);
            if(delay===3500 && typeof callback==='function'){
                window.nativeDecodeWatchdog=()=>{clearTimeout(id);callback(...args)};
                window.setTimeout=original;
            }
            return id;
        };
    });
    const unexpectedProxies=[];
    const observeProxy=r=>{if(new URL(r.url()).pathname==='/api/media/proxy')unexpectedProxies.push(r.url());};
    page.on('request',observeProxy);
    await op('关联原素材');await wait('status','已关联');
    await page.waitForFunction(()=>{const v=document.querySelector('video');return v.readyState>=2&&v.duration>15},null,{timeout:20000});
    const seekDeadline=await page.evaluate(()=>{
        const v=document.querySelector('video');
        if(typeof window.nativeDecodeWatchdog!=='function')throw Error('Missing real media watchdog');
        v.currentTime=9;
        const result={seeking:v.seeking,ready:v.readyState};
        window.nativeDecodeWatchdog();
        delete window.nativeDecodeWatchdog;
        return result;
    });
    assert(seekDeadline.seeking&&seekDeadline.ready<2,'Decode watchdog runs during genuine pending seek');
    await page.waitForFunction(()=>{const v=document.querySelector('video');return !v.seeking&&v.readyState>=2},null,{timeout:10000});
    assert(!await page.locator('video').evaluate(v=>v.hidden),'Decoded native media remains visible during seek');
    assert(!await page.locator('video').evaluate(v=>v.src.includes('proxy=1')),'Native source kept after seek deadline');
    assert(unexpectedProxies.length===0,'No compatibility proxy for already-decoded native video');
    page.off('request',observeProxy);
    await page.waitForTimeout(250);s=await saved();assert(s.state.fps===25&&s.state.width===640&&s.state.height===360,'Media probe dimensions/rate');
    log('Real local-video relink, decoded browser frame, exact FFmpeg probe');
    const unshifted = s;
    await fill('project-offset', -.375);
    await wait('status', '提前 0.375');
    s = await saved();
    assert(s.file.lyrics === unshifted.file.lyrics, 'Offset preserves raw lyric timestamps');
    assert(s.file.params.offset === '-0.375' &&
        s.state.cues.every((c,i) => Math.abs(c.start - unshifted.state.cues[i].start + .375) < 1e-8), 'Offset shifts every cue');
    await click('reset-offset'); await wait('status', '已归零');
    await click('undo'); assert(Number(await value('project-offset')) === -.375, 'Undo offset reset');
    await click('redo'); assert(Number(await value('project-offset')) === 0, 'Redo offset reset');
    const movingClip = await page.locator('#cue-track .clip').first().boundingBox();
    await page.mouse.move(movingClip.x + movingClip.width / 2, movingClip.y + movingClip.height / 2);
    await page.mouse.down();
    await page.mouse.move(movingClip.x + movingClip.width / 2 + 30, movingClip.y + movingClip.height / 2, {steps: 4});
    await page.keyboard.press('Escape');
    await page.mouse.up();
    s = await saved();
    assert(s.file.lyrics === unshifted.file.lyrics, 'Escape cancels timeline drag');
    log('Project offset, native timestamps, reset history and cancelled timeline drag');
    await choose('さくら');await click('locate-cue');await page.waitForFunction(()=>!document.querySelector('#monitor-edit').hidden,null,{timeout:20000});
    let monitor=await page.locator('#monitor-edit').boundingBox(),before=s.state.cues.find(c=>c.text==='さくら');
    await page.mouse.move(monitor.x+monitor.width/2,monitor.y+monitor.height/2);await page.mouse.down();await page.mouse.move(monitor.x+monitor.width/2+32,monitor.y+monitor.height/2-12,{steps:5});await page.mouse.up();s=await saved();assert(Math.abs(s.state.cues.find(c=>c.text==='さくら').x-before.x)>.01,'Real alpha bounds drag position');
    await click('locate-cue');await page.waitForFunction(()=>!document.querySelector('#monitor-edit').hidden,null,{timeout:20000});
    const scale=await page.locator('#scale-handle').boundingBox();before=s.state.cues.find(c=>c.text==='さくら');await page.mouse.move(scale.x+scale.width/2,scale.y+scale.height/2);await page.mouse.down();await page.mouse.move(scale.x+scale.width/2+30,scale.y+scale.height/2+12,{steps:5});await page.mouse.up();s=await saved();assert(s.state.cues.find(c=>c.text==='さくら').size!==before.size,'Actual monitor corner scales text');
    log('Real monitor alpha control box position and corner scale');
    const c1=page.locator('#cue-track .clip').filter({hasText:'さくら'}).first();const h=await c1.locator('.trim-right').boundingBox();const lane=await page.locator('#cue-track').boundingBox();const b=s.state.cues.find(c=>c.text==='さくら');
    await page.mouse.move(h.x+h.width/2,h.y+h.height/2);await page.mouse.down();await page.mouse.move(h.x+h.width/2-lane.width*.025,h.y+h.height/2,{steps:5});await page.mouse.up();await wait('status','已修剪|已移动|边缘');s=await saved();
    assert(s.state.cues.find(c=>c.text==='さくら').end<b.end-.05,'Right edge trim');
    await choose('さくら');await click('locate-cue');const oldCount=await count();await click('split');await wait('status','已分割');assert(await count()===oldCount+1,'Split adds cue');let splitSaved=await saved();assert(splitSaved.state.cues[0].text+splitSaved.state.cues[1].text==='さくら','Split divides original text, not duplicate');assert((await page.locator('#selected-label').textContent()).includes('第 02'),'New split selected');
    await click('undo');assert(await count()===oldCount,'Undo split');await click('redo');assert(await count()===oldCount+1,'Redo split');await click('undo');
    await ruler(14,16);await click('add-cue');await wait('status','已新增字幕');assert(await count()===oldCount+1,'Insert at playhead');assert((await page.locator('#selected-label').textContent()).includes('第 05'),'Insert selects new cue');await click('delete-cue');assert(await count()===oldCount,'Delete new cue');
    await choose('さくら');await choose('あした',['Control']);await op('从选中句设置');assert(await page.locator('.work-range').count()===1,'Range created');
    await op('复制工作区间');await ruler(14,16);await op('粘贴到播放头 Ctrl+V');await wait('status','越界|已有字幕');assert(await count()===oldCount,'Out of media range paste refused');
    await ruler(12.1,16);await op('设入点 I');await ruler(15.7,16);await op('设出点 O');await op('拉伸粘贴到区间');await wait('status','已粘贴');assert(await count()===oldCount+2,'Stretched interval paste in free range');
    s=await saved();assert(Array.isArray(s.file.music?.range)&&s.file.music.range[0]!=null,'Native range persisted');assert(s.state.cues.every(c=>c.end<=16.001),'Stretched paste within media');await click('undo');
    await ruler(5,16);await op('添加段落 M');s=await saved();assert(s.file.music.markers.some(m=>m.label==='回归段落'),'Marker persisted');
    const laneBox=await page.locator('#cue-track').boundingBox();
    await page.mouse.move(laneBox.x+laneBox.width*.01,laneBox.y+2);await page.mouse.down();await page.mouse.move(laneBox.x+laneBox.width*.36,laneBox.y+2,{steps:6});await page.mouse.up();await wait('status','已框选');assert((await page.locator('#selected-label').textContent()).includes('2 句'),'Actual box selection');
    await click('snap');await wait('status','吸附已关闭');await click('snap');await wait('status','吸附已开启');
    log('Real timeline trim, split/undo/redo, insert/delete, interval/marker/copy-paste, box selection and snap toggle');

    await choose('空光星');await op('逐字点拍本句');await page.waitForFunction(()=>{const v=document.querySelector('video');return !v.paused&&!v.seeking&&v.readyState>=2},null,{timeout:15000});
    await page.keyboard.press('Space');await wait('status','已标记首字');let previousMediaTime=await page.locator('video').evaluate(v=>v.currentTime);await page.waitForFunction(t=>document.querySelector('video').currentTime>t+.18,previousMediaTime,{timeout:8000});
    await page.keyboard.press('Space');await wait('status','已记录');await page.keyboard.press('Backspace');await wait('status','撤销完成');
    previousMediaTime=await page.locator('video').evaluate(v=>v.currentTime);await page.waitForFunction(t=>document.querySelector('video').currentTime>t+.18,previousMediaTime,{timeout:8000});await page.keyboard.press('Space');await wait('status','已记录');previousMediaTime=await page.locator('video').evaluate(v=>v.currentTime);await page.waitForFunction(t=>document.querySelector('video').currentTime>t+.18,previousMediaTime,{timeout:8000});await page.keyboard.press('Space');await wait('status','逐字点拍完成');
    await page.keyboard.press('Escape');if(!(await page.locator('video').evaluate(v=>v.paused)))await click('play');
    s=await saved();const beat=s.state.cues.find(c=>c.text==='空光星');assert(beat.beats.length===2&&beat.beats[0]<beat.beats[1]&&beat.settings.cut_mode==='逐字打点','Actual character taps and backward undo');
    await ruler(12.1,16);await click('tap-mode');await page.waitForFunction(()=>{const v=document.querySelector('video');return !v.paused&&!v.seeking&&v.readyState>=2},null,{timeout:15000});
    await page.keyboard.press('Space');await wait('status','所有未定时字幕已点拍');assert(await page.locator('#cue-list .untimed').count()===0,'Actual pending-row tap');
    await page.keyboard.press('Backspace');await wait('status','撤销完成');assert(await page.locator('#cue-list .untimed').count()===1,'Tap backspace restores untimed row');
    await page.keyboard.press('Space');await wait('status','所有未定时字幕已点拍');await page.keyboard.press('Escape');
    if(!(await page.locator('video').evaluate(v=>v.paused)))await click('play');
    log('Actual video-clock Live per-character and per-row tapping, Backspace recovery');

    // Preset UI using isolated server PRESET_PATH.
    await choose('さくら');await op('我的预设');await page.locator('#preset-name input').fill('回归预设');await click('preset-save');await wait('preset-info','已保存');assert(await page.locator('#preset-list').getByText('回归预设',{exact:true}).count()===1,'Preset saved in UI');
    await page.locator('.preset-row').filter({hasText:'回归预设'}).getByRole('button',{name:'重命名'}).click();await wait('preset-list','回归预设更名');
    await page.locator('.preset-row').filter({hasText:'回归预设更名'}).getByRole('button',{name:'部分'}).click();await page.locator('#parts-fields input').first().uncheck();await click('parts-apply');await wait('status','已选择性粘贴');
    await op('我的预设');await page.locator('.preset-row').filter({hasText:'回归预设更名'}).getByRole('button',{name:'删除'}).click();await wait('preset-list','暂无');await click('preset-close');
    log('Real personal preset save, rename, selective paste and delete on isolated preset file');
    await click('scope-global');const originalGlobal=await value('param-size');await op('我的预设');await page.locator('#preset-name input').fill('全局回归');await click('preset-save');await wait('preset-info','已保存');await click('preset-close');
    await click('scope-global');await fill('param-size',Number(originalGlobal)+1);await op('我的预设');await pick('preset-scope','global');await page.locator('.preset-row').filter({hasText:'全局回归'}).getByRole('button',{name:'套用',exact:true}).click();await wait('status','已套用工程样式预设');assert(await value('param-size')===originalGlobal,'Global personal preset restores engineering defaults');
    await op('我的预设');await page.locator('.preset-row').filter({hasText:'全局回归'}).getByRole('button',{name:'删除'}).click();await wait('preset-list','暂无');await click('preset-close');await click('scope-cue');log('Actual global preset save, restore, delete');
    // Cancellation must stop both preflight and a start request delayed before the server.
    const exportDialog=page.locator('#export-dialog');
    let preflightArrived, releasePreflight;
    const preflightSeen=new Promise(r=>preflightArrived=r), preflightGate=new Promise(r=>releasePreflight=r);
    let prematureStarts=0;
    const detectStart=r=>{if(r.url().endsWith('/api/export/start'))prematureStarts++};
    page.on('request',detectStart);
    await page.route('**/api/preflight',async route=>{preflightArrived();await preflightGate;await route.continue()},{times:1});
    await page.keyboard.press('Control+e');await exportDialog.waitFor({state:'visible'});
    await fill('export-start',0);await fill('export-end',1);
    await click('export-go');await preflightSeen;
    try{await click('export-cancel');await wait('export-message','正在取消');}
    finally{releasePreflight()}
    await wait('export-message','已取消');
    assert(prematureStarts===0,'Cancelled preflight did not send a start request');
    page.off('request',detectStart);await click('export-cancel');

    let startArrived, releaseStart;
    const startSeen=new Promise(r=>startArrived=r), startGate=new Promise(r=>releaseStart=r);
    await page.route('**/api/export/start',async route=>{startArrived(route.request().postDataJSON());await startGate;await route.continue()},{times:1});
    await page.keyboard.press('Control+e');await exportDialog.waitFor({state:'visible'});
    await fill('export-start',0);await fill('export-end',1);await click('export-go');
    const delayedStart=await startSeen;
    try{
        const cancelled=page.waitForResponse(r=>r.url().endsWith('/api/export/cancel'));
        await click('export-cancel');
        const response=await cancelled;
        assert(response.ok()&&response.request().postDataJSON().id===delayedStart.id&&/^[0-9a-f]{32}$/.test(delayedStart.id),'Cancel uses same valid job id before server start');
    }finally{releaseStart()}
    await wait('export-message','已取消');
    const cancelledJob=await page.request.get(new URL('/api/export/status?id='+delayedStart.id,page.url()).href);
    assert(cancelledJob.ok()&&(await cancelledJob.json()).status==='cancelled','Early cancellation is retained by server; no render job starts');
    await click('export-cancel');
    log('Actual export cancellation during preflight and before delayed server startup');

    // Actual export from UI; short transparent render with downloaded file.
    await page.keyboard.press('Control+e');await page.locator('#export-dialog').waitFor({state:'visible'});assert((await page.locator('#export').textContent()).trim()==='导出','Neutral export entry');assert(await page.locator('#fmt-prores').isChecked()&&!await page.locator('#fmt-preview').isChecked()&&!await page.locator('#fmt-burned').isChecked(),'Alpha default, no source compositing');await fill('export-start',0);await fill('export-end',1);assert(await value('export-end')==='1','Export range entered');
    await click('preflight');await wait('inspection-info','项问题|未发现');await click('inspection-close');
    await click('export-go');await page.waitForFunction(()=>document.querySelector('#export-message').textContent.includes('导出已完成')||document.querySelector('#export-message').textContent.includes('失败'),null,{timeout:45000});
    assert((await page.locator('#export-message').textContent()).includes('导出已完成'),'UI ProRes export completed');
    const download=page.waitForEvent('download',{timeout:20000});await click('export-download');const artifact=await download;await artifact.saveAs(dir+'/ui-alpha.mov');
    assert((await fs.stat(path.join(dir,'ui-alpha.mov'))).size>1000,'Actual MOV downloaded');
    log('UI preflight, transparent ProRes export and real download');
    await wait('export-message','已发送导出文件下载');await click('export-cancel');

    await fs.writeFile(dir+'/input.txt','[00:00.2] 一行\n[00:02.4] 二行\n未定时测试','utf8');
    await click('import-txt');const pendingTxt=page.waitForEvent('filechooser');await click('txt-choose');await (await pendingTxt).setFiles(dir+'/input.txt');await wait('status','已导入');
    assert(await count()===3,'TXT import actual timecoded + automatically timed row');
    log('Actual TXT import file chooser and automatic subtitle generation');
    assert(await page.locator('#cue-list .cue.active').count()===1,'TXT import selects first timed cue');
    assert(!(await page.locator('#cue-text').evaluate(e=>e.disabled)),'TXT inspector editable immediately');
    const editText=async value=>{const input=page.locator('#cue-text textarea');await input.fill(value);await input.press('Tab');await page.waitForFunction(v=>document.querySelector('.cue.active .cue-text')?.textContent===v,value)};
    await editText('保存时序测试甲');
    let saveArrived, releaseSave;
    const saveSeen=new Promise(r=>saveArrived=r), saveGate=new Promise(r=>releaseSave=r);
    await page.route('**/api/project/save',async route=>{const response=await route.fetch();saveArrived(route.request().postDataJSON());await saveGate;await route.fulfill({response})},{times:1});
    const oldDownload=page.waitForEvent('download',{timeout:20000});
    await click('save-project');
    const oldState=await saveSeen;
    try{
        assert(oldState.project.cues[0].text==='保存时序测试甲','Original snapshot sent');
        await editText('保存时序测试乙');
        await click('save-project');await wait('status','正在保存');
    }finally{releaseSave()}
    const oldFile=await oldDownload;await oldFile.saveAs(dir+'/save-race.json');
    const oldJson=await fs.readFile(dir+'/save-race.json','utf8');
    assert(oldJson.includes('保存时序测试甲')&&!oldJson.includes('保存时序测试乙'),'Original download is consistent');
    await wait('status','后续修改仍未保存');
    assert((await page.locator('#save-state').textContent())==='未保存','Subsequent edit remains dirty');
    const secondSave=await saved();
    assert(secondSave.file.lyrics.includes('保存时序测试乙'),'Second save contains latest edit');
    log('Actual save snapshot race, overlapping save prevention and TXT inspector selection');


        const proxyFixture={...fixture,lyrics:'[00:00.2] さくら\n[00:02.0] あした',video:dir+'/fixture-prores.mov'};
    await fs.writeFile(dir+'/proxy-project.json',JSON.stringify(proxyFixture),'utf8');await open(dir+'/proxy-project.json');await op('关联原素材');
    try{await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('FFmpeg 兼容预览已就绪')||document.querySelector('#status').textContent.includes('兼容预览失败')||document.querySelector('video').videoWidth>0&&document.querySelector('video').readyState>=2,null,{timeout:45000});}catch(e){console.error('Compatibility preview diagnostic',await page.locator('video').evaluate(v=>({src:v.currentSrc,ready:v.readyState,width:v.videoWidth,error:v.error?.message,status:document.querySelector('#status').textContent})));throw e}
    assert(!(await page.locator('#status').textContent()).includes('兼容预览失败'),'Compatibility preview failed: '+await page.locator('#status').textContent());await page.waitForFunction(()=>document.querySelector('video').videoWidth>0&&document.querySelector('video').readyState>=2,null,{timeout:20000});
    const proxyState=await saved();assert(proxyState.state.width===640&&proxyState.state.height===180&&proxyState.file.video.endsWith('fixture-prores.mov'),'Proxy preserves original non-square display and source path');
    await click('play');await page.waitForFunction(()=>document.querySelector('video').currentTime>.3&&!document.querySelector('video').paused,null,{timeout:10000});await click('play');log('ProRes 422 source: native/FFmpeg compatible preview, SAR, original path, real playback');
    await page.setViewportSize({width:1080,height:700});await page.waitForTimeout(300);
    const header=await page.locator('.appbar').evaluate(e=>({client:e.clientWidth,scroll:e.scrollWidth}));
    assert(header.scroll<=header.client+2,'1080px header overflow '+JSON.stringify(header));await page.setViewportSize({width:1024,height:768});await page.waitForTimeout(300);const small=await page.locator('.appbar').evaluate(e=>({client:e.clientWidth,scroll:e.scrollWidth}));assert(small.scroll<=small.client+2,'1024px header overflow '+JSON.stringify(small));log('1440×900, 1080×700, 1024×768 layout');
        await click('scope-global');await fill('param-size',123);await wait('status','工程默认');
    const recoveryDeadline=Date.now()+18000;let recovered=null;while(Date.now()<recoveryDeadline){try{const files=await fs.readdir(dir+'/recovery');for(const name of files.filter(n=>n.endsWith('.json'))){const candidate=JSON.parse(await fs.readFile(dir+'/recovery/'+name,'utf8'));if(candidate.project?.params?.size==='123')recovered=candidate;}if(recovered)break}catch{}await page.waitForTimeout(300)}
    assert(recovered&&recovered.project.video.endsWith('fixture-prores.mov'),'Actual 12s recovery snapshot written');log('Real autosave snapshot after dirty UI edit');
    assert(errors.length===0,'Page errors '+errors.join('; '));assert(external.length===0,'Unexpected remote request: '+external.join('; '));
    return {results,dialogs,errors,external};
};

async function restoredWorkflow(url,channel){
    const b=await launch(channel);
    try{
        const p=await b.newPage({acceptDownloads:true,viewport:{width:1440,height:900}}),dialogs=[];
        await acceptDecisions(p,dialogs);
        await p.addInitScript(()=>{Object.defineProperty(window,'showSaveFilePicker',{value:undefined,configurable:true});});
        await p.goto(url);
        await p.waitForFunction(()=>document.querySelector('#project-name').textContent.includes('已恢复'),null,{timeout:20000});
        await p.locator('#scope-global').click();
        if(await p.locator('#param-size').evaluate(e=>e.value)!==123||!dialogs.some(d=>d.includes('恢复快照')))throw Error('Recovery not restored');
        const response=p.waitForResponse(r=>r.url().endsWith('/api/project/save')&&r.request().method()==='POST'),download=p.waitForEvent('download');
        await p.locator('#save-project').click();
        const body=await(await response).json();
        await(await download).saveAs(path.join(dir,'recovered.json'));
        if(!body.video.endsWith('fixture-prores.mov')||body.params.size!=='123')throw Error('Recovered data mismatch');
        console.log('PASS actual server restart recovery and native save');
    }finally{await b.close()}
}
try{
    mkfixture();
    const url=await startServer(), channel=process.env.SUBFX_BROWSER_CHANNEL||'chrome';
    browser=await launch(channel);
    const page=await browser.newPage({viewport:{width:1440,height:900},acceptDownloads:true});
    await page.goto(url);
    const result=await execute(page);
    console.log(JSON.stringify({groups:result.results.length,errors:result.errors,remoteRequests:result.external}));
    const raw=ffmpeg(['-ss','0.650','-i',path.join(dir,'ui-alpha.mov'),'-frames:v','1','-f','rawvideo','-pix_fmt','rgba','-']);
    let low=255,high=0;for(let i=3;i<raw.length;i+=4){low=Math.min(low,raw[i]);high=Math.max(high,raw[i]);}
    if(!raw.length||low!==0||high===0)throw Error('UI export did not decode to genuine nonempty alpha');
    console.log('PASS actual UI-exported MOV alpha min/max '+low+'/'+high);
    await browser.close();browser=null;
    await stopServer();
    const restart=await startServer();await restoredWorkflow(restart,channel);
    await stopServer();
    console.log('PASS all isolated end-to-end workbench regression and cleanup');
}catch(e){console.error(e);process.exitCode=1}
finally{
    if(browser)await browser.close().catch(()=>{});
    await stopServer().catch(e=>{console.error(e);process.exitCode=1});
    const resolved=await fs.realpath(dir),parent=await fs.realpath(tmpdir());
    if(path.dirname(resolved)===parent&&path.basename(resolved).startsWith('subfx-v07-ui-'))await fs.rm(resolved,{recursive:true,force:true});
}
