'use strict';
import {chatHeading} from './chat-heading.mjs';
const $ = (s) => document.querySelector(s);
const state = {chat: null, lastSeq: 0, busy: false, approvalKey: '', watchKey: '', chatsKey: '', fetching: false};
const drafts = new Map();
let uploading = false;
function draft(chat = state.chat) { if (!drafts.has(chat)) drafts.set(chat, []); return drafts.get(chat); }
function attachmentCard(a, removable = false) {
  const card = el('div', 'attachment-card');
  if (a.asset) {
    const preview = el(a.kind === 'audio' ? 'audio' : 'img');
    preview.src = a.asset.url;
    if (a.kind === 'audio') { preview.controls = true; preview.preload = 'none'; }
    else preview.alt = a.name;
    card.append(preview);
  }
  card.append(el('div', '', a.name), el('div', 'small', `${a.kind === 'audio' ? '音楽' : '画像'} · Studio ID: ${a.media_id}`));
  if (removable) {
    const remove = el('button', '', '添付から外す');
    remove.type = 'button';
    remove.onclick = () => { const items = draft(); const i = items.indexOf(a); if (i >= 0) items.splice(i, 1); renderAttachments(); };
    card.append(remove);
  }
  return card;
}
function renderAttachments() {
  $('#attachments').replaceChildren(...draft().map(a => attachmentCard(a, true)));
}
async function uploadFiles(files) {
  if (uploading || !state.chat) return;
  const chat = state.chat;
  if (draft(chat).length + files.length > 12) throw new Error('一度に添付できる素材は12件までです。');
  uploading = true; $('#attach').disabled = true; $('#send').disabled = true;
  try {
    for (const file of files) {
      if (file.size > 100 * 1024 * 1024) throw new Error(file.name + ': 100MB以内にしてください。');
      $('#upload-status').textContent = file.name + ' をStudioへ取り込み中…';
      const body = new FormData(); body.append('file', file);
      const r = await fetch(`/api/chats/${chat}/attachments`, {method: 'POST', headers: {'X-Yuzu-Request': '1'}, body});
      const data = await r.json();
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '取込に失敗しました。');
      draft(chat).push(data);
      if (state.chat === chat) renderAttachments();
    }
  } finally {
    uploading = false; $('#attach').disabled = false; $('#send').disabled = state.busy;
    $('#upload-status').textContent = 'ここにドロップ · 取込素材はStudioにも保存されます';
    $('#files').value = '';
  }
}
const labels = {idle: '待機中', thinking: '考えています…', running: 'MCPを実行中…', approval: '承認をお待ちしています'};
function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }
// A deliberately small Markdown subset, built with DOM text nodes, never HTML.
function inline(parent, text) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  for (const part of parts) {
    if (part.startsWith('**') && part.endsWith('**')) parent.append(el('strong', '', part.slice(2, -2)));
    else if (part.startsWith('`') && part.endsWith('`')) parent.append(el('code', '', part.slice(1, -1)));
    else parent.append(document.createTextNode(part));
  }
}
function prose(text) {
  const root = el('div', 'prose markdown'), lines = text.split('\n');
  const cells = line => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(s => s.trim());
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) continue;
    if (line.startsWith('```')) {
      const code = [];
      while (++i < lines.length && !lines[i].startsWith('```')) code.push(lines[i]);
      root.append(el('pre', '', code.join('\n'))); continue;
    }
    if (line.includes('|') && i + 1 < lines.length && cells(lines[i + 1]).every(s => /^:?-{3,}:?$/.test(s))) {
      const wrap = el('div', 'table-wrap'), table = el('table'), head = el('tr');
      for (const cell of cells(line)) { const th = el('th'); inline(th, cell); head.append(th); }
      const thead = el('thead'); thead.append(head); table.append(thead); i++;
      const body = el('tbody');
      while (i + 1 < lines.length && lines[i + 1].includes('|') && lines[i + 1].trim()) {
        const row = el('tr');
        for (const cell of cells(lines[++i])) { const td = el('td'); inline(td, cell); row.append(td); }
        body.append(row);
      }
      table.append(body); wrap.append(table); root.append(wrap); continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.+)$/);
    if (heading) { const h = el('h3'); inline(h, heading[2]); root.append(h); continue; }
    const list = line.match(/^\s*(?:[-*]|\d+\.)\s+(.+)$/);
    if (list) { const p = el('div', 'list-line'); p.append(document.createTextNode('• ')); inline(p, list[1]); root.append(p); continue; }
    const p = el('p'); inline(p, line); root.append(p);
  }
  return root;
}
function showError(message) { $('#alert').textContent = message; $('#alert').hidden = !message; }
async function api(path, options = {}) {
  const r = await fetch('/api' + path, {...options, headers: {'X-Yuzu-Request': '1', 'Content-Type': 'application/json'}});
  const d = await r.json();
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'リクエストに失敗しました。');
  return d;
}
async function post(path, body = {}) { return api(path, {method: 'POST', body: JSON.stringify(body)}); }
function act(fn) { return async (...args) => { try { showError(''); await fn(...args); } catch (e) { showError(e.message); } }; }
function renderEvent(e) {
  const article = el('article', 'event ' + e.kind);
  if (e.kind === 'user' || e.kind === 'assistant') {
    article.append(el('div', 'speaker', e.kind === 'user' ? 'YOU' : 'YUZU'), e.kind === 'user' ? el('div', 'prose', e.text) : prose(e.text));
    if (e.attachments?.length) { const assets = el('div', 'attached-history'); for (const a of e.attachments) assets.append(attachmentCard(a)); article.append(assets); }
  } else if (e.kind === 'tool_start' || e.kind === 'tool_result') {
    const details = el('details', 'tool-details');
    details.append(el('summary', '', (e.kind === 'tool_start' ? '↗ ' : '↳ ') + e.name + (e.kind === 'tool_start' ? ' · 実行' : ' · 結果')));
    details.append(el('pre', '', e.text || JSON.stringify(e.args, null, 2)));
    article.append(details);
    const grid = el('div', 'assets');
    for (const a of e.assets || []) {
      const card = el('div', 'asset');
      let media;
      if (a.mime.startsWith('image/')) { media = el('img'); media.alt = a.name; media.loading = 'lazy'; }
      else if (a.mime.startsWith('video/')) { media = el('video'); media.controls = true; media.preload = 'none'; }
      else if (a.mime.startsWith('audio/')) { media = el('audio'); media.controls = true; media.preload = 'none'; }
      if (!a.url.startsWith('/media/')) continue;
      if (media) { media.src = a.url; card.append(media); }
      const link = el('a', '', a.name); link.href = a.url; link.target = '_blank'; link.rel = 'noopener'; card.append(link); grid.append(card);
    }
    if (['get_project','get_job','preview_scenes','進捗監視'].includes(e.name)) details.append(grid);
    else article.append(grid);
  } else article.append(el('div', 'prose', e.text));
  const finished = $('#finished');
  if (finished) $('#timeline').insertBefore(article,$('#take-comparisons') || finished);
  else $('#timeline').append(article);
}
function emptyState() {
  const box = el('div', 'empty'); box.id = 'empty';
  box.append(el('div', 'empty-symbol', '✳'), el('h2', '', 'アイデアから、制作の続きまで。'), el('p', '', 'Studioの素材や進捗を確認しながら、一緒に制作を進めます。'));
  const choices = ['Studioの状態と、実行中の生成を確認してください', '最近の画像を5枚見せてください', '30秒の縦型動画を作りたい。まず企画を相談したい'];
  for (const text of choices) { const b = el('button', 'suggestion', text + ' →'); b.onclick = () => { $('#message').value = text; $('#message').focus(); }; box.append(b); }
  $('#timeline').append(box);
}
async function selectChat(id) {
  state.chat = id; state.lastSeq = 0; state.approvalKey = ''; state.watchKey = ''; state.chatsKey = '';
  localStorage.setItem('yuzu-chat', id); $('#timeline').replaceChildren(); $('#approvals').replaceChildren(); $('#watches').replaceChildren();
  await refresh();
  renderAttachments();
}
async function renderChats() {
  const chats = await api('/chats');
  const key = JSON.stringify(chats) + state.chat;
  if (key !== state.chatsKey) {
    state.chatsKey = key; $('#chats').replaceChildren();
    for (const c of chats) { const b = el('button', 'chat-link' + (c.id === state.chat ? ' selected' : ''), c.title); b.onclick = act(() => selectChat(c.id)); $('#chats').append(b); }
  }
  return chats;
}
async function refresh() {
  const id = state.chat; if (!id) return;
  const chat = await api('/chats/' + id); if (state.chat !== id) return;
  renderProduction(chat);
  const heading = chatHeading(chat);
  const characters = Array.from(heading.replace(/\s+/g, ' '));
  $('#title').textContent = characters.length > 80 ? characters.slice(0, 80).join('') + '…' : characters.join('');
  $('#title').title = heading;
  $('#state').textContent = labels[chat.status] || chat.status;
  if (document.activeElement !== $('#auto')) $('#auto').checked = !!chat.auto;
  state.busy = chat.status !== 'idle'; $('#send').disabled = state.busy || uploading; $('#stop').hidden = !state.busy;
  if (chat.events.length && $('#empty')) $('#empty').remove();
  let added = false;
  const nearBottom = $('#timeline').scrollHeight - $('#timeline').scrollTop - $('#timeline').clientHeight < 180;
  for (const e of chat.events) if (e.seq > state.lastSeq) { renderEvent(e); state.lastSeq = e.seq; added = true; }
  if (!chat.events.length && !$('#empty')) emptyState();
  renderFinished(chat);
  renderComparisons(chat);
  if (added && nearBottom) $('#timeline').scrollTop = $('#timeline').scrollHeight;
  const approvalKey = JSON.stringify(chat.approvals);
  if (approvalKey !== state.approvalKey) {
    state.approvalKey = approvalKey; $('#approvals').replaceChildren();
    for (const a of chat.approvals) {
      const card = el('div', 'approval');
      card.append(el('h3', '', a.name === 'delete_media' ? '永久削除の確認' : (a.summary?.title || 'この操作を実行しますか？')));
      card.append(el('p', 'prose', a.summary?.text || a.name));
      const params = el('details'); params.append(el('summary','','詳しい設定'), el('pre', '', JSON.stringify(a.args, null, 2))); card.append(params);
      card.append(el('p', 'small', a.name === 'delete_media' ? '指定した素材は元に戻せません。IDを確認してください。' : '生成・解析ではGPUやメモリを使用する場合があります。'));
      const yes = el('button', a.name === 'delete_media' ? 'danger' : 'primary', '承認して実行');
      const no = el('button', '', '実行しない');
      const decide = (v) => act(async () => { yes.disabled = no.disabled = true; try { await post(`/chats/${id}/approvals/${a.id}`, {approved: v}); await refresh(); } finally { yes.disabled = no.disabled = false; } });
      yes.onclick = decide(true); no.onclick = decide(false); card.append(yes, no); $('#approvals').append(card);
    }
  }
  const watchKey = JSON.stringify(chat.watches);
  if (watchKey !== state.watchKey) {
    state.watchKey = watchKey; $('#watches').replaceChildren();
    for (const w of chat.watches) {
      const status = w.data.status || w.data.state || '不明';
      const box = el('div', 'watch'); box.append(el('strong', '', (w.type === 'job' ? '生成' : '制作') + ' · ' + status), el('span', '', w.id), el('span', '', w.data.message || ''));
      if (w.active) box.append(el('span', 'small', '15秒ごとに確認中'));
      $('#watches').append(box);
    }
  }
}
let finishedKey = '';
let comparisonKey = '';
function renderComparisons(chat) {
  const key=JSON.stringify([chat.id,chat.status,chat.comparisons]);
  if($('#take-comparisons')&&comparisonKey===key)return;
  comparisonKey=key;
  let section=$('#take-comparisons');
  if(!section){section=el('section','take-comparisons');section.id='take-comparisons';$('#timeline').insertBefore(section,$('#finished'));}
  section.replaceChildren();section.hidden=!(chat.comparisons||[]).length;
  if(section.hidden)return;
  section.append(el('h2','','修正前後・テイク比較'));
  for(const comparison of chat.comparisons){
    section.append(el('h3','',`シーン ${comparison.index} (${comparison.project})`));
    if(comparison.takes.length<2)section.append(el('p','small','保存されているテイクはまだ1つです。再生成後は元のテイクと並べて比較できます。'));
    const grid=el('div','comparison-grid');
    for(const [index,take] of comparison.takes.entries()){
      if(!take.url.startsWith('/media/'))continue;
      const card=el('article','finished-card');
      card.append(el('strong','',`${index===0?'A':'B'} · ${take.take_id}${take.active?'（現在採用中）':''}`));
      const player=el('video');player.src=take.url;player.controls=true;player.preload='none';card.append(player);
      const choose=el('button','',take.active?'採用中':'このテイクの採用を依頼');choose.disabled=take.active||chat.status!=='idle';choose.type='button';
      choose.onclick=act(async()=>{await post(`/chats/${chat.id}/messages`,{text:`${comparison.kind}プロジェクト ${comparison.project} のシーン${comparison.index}は、テイク ${take.take_id} を採用してください。`});await refresh();});
      card.append(choose);grid.append(card);
    }
    section.append(grid);
  }
}
let latestFinished = null;    // [chat.id, 最新の完成品の url]。新しい完成品が増えたときだけ、そこへスクロールして目立たせる
function renderFinished(chat) {
  const waiting = (chat.watches || []).some(w => w.active);
  const key = JSON.stringify([chat.id,chat.finished,waiting]);
  if ($('#finished') && key === finishedKey) return;
  finishedKey = key;
  let section = $('#finished');
  if (!section) { section = el('section','finished'); section.id='finished'; section.setAttribute('aria-label','完成品'); $('#timeline').append(section); }
  section.replaceChildren();
  const items = chat.finished || [];
  $('#jump-finished').hidden = !items.length;
  section.hidden = !items.length;
  section.classList.toggle('stale', waiting);
  if (!items.length) { latestFinished = [chat.id, null]; return; }
  const latest = items[0]?.url || null;
  const isNew = latestFinished && latestFinished[0] === chat.id && latestFinished[1] !== latest;     // 同じ会話で、最新が入れ替わった
  latestFinished = [chat.id, latest];
  section.append(el('div','eyebrow','FINISHED OUTPUTS'),el('h2','', waiting ? '前回までの完成品(新しい生成を待っています…)' : '完成品'));
  section.append(el('p','small','生成・結合が完了した原本です。品質検査の結果とは別に表示しています。'));
  for (const [index,a] of items.entries()) {
    if (!a.url.startsWith('/media/')) continue;
    const card = el('article','finished-card');
    const type = a.mime.startsWith('video/') ? 'video' : a.mime.startsWith('audio/') ? 'audio' : 'img';
    const player = el(type);
    player.src = a.url;
    if (type === 'img') { player.alt = a.title; player.loading='lazy'; }
    else { player.controls=true; player.preload='metadata'; }
    card.append(el('h3','', (index===0 ? '最新 · ' : '') + (a.assembled ? '完成動画' : type==='video' ? '生成動画' : type==='audio' ? '生成音楽' : '生成画像')),player);
    const links = el('div','finished-links');
    const open = el('a','','原本を開く'); open.href=a.url; open.target='_blank'; open.rel='noopener';
    const download = el('a','','ダウンロード'); download.href=a.url; download.download=a.name;
    links.append(open,download); card.append(links,el('div','small',a.title));
    if (a.prompt) card.append(el('div','small finished-prompt','指示: ' + (a.prompt.length > 160 ? a.prompt.slice(0,160) + '…' : a.prompt)));
    if (index === 0 && isNew) card.classList.add('flash');
    section.append(card);
  }
  if (isNew) requestAnimationFrame(() => section.scrollIntoView({behavior:'smooth', block:'start'}));
}
let productionKey = '';
$('#jump-finished').onclick = () => $('#finished')?.scrollIntoView({behavior:'smooth',block:'start'});
function renderProduction(chat) {
  const key = JSON.stringify([chat.id,chat.status,chat.production,chat.scene_checks,chat.budgets,chat.watches]);
  if (productionKey === key) return;
  productionKey = key;
  const root = $('#production-content'); root.replaceChildren();
  const p = chat.production || {};
  const stage = {planning:'企画',trial:'試作',production:'本制作',review:'確認',revision:'部分修正',finished:'完成'};
  root.append(el('div','',`${stage[p.stage] || '企画'} · ${p.aspect || '16:9'} · ${p.quality || 'fast'} · ${p.workflow === 'full' ? '本制作から' : '短い試作から'}`));
  for (const [k,label] of [['purpose','目的'],['concept','世界観'],['character','人物'],['next_action','次の作業']]) if (p[k]) root.append(el('p','',`${label}: ${p[k]}`));
  if (p.last_error) root.append(el('p','error','前回の問題: '+p.last_error));
  for (const item of p.decisions || []) root.append(el('div','', '決定: ' + item));
  for (const item of p.avoid || []) root.append(el('div','', '避けること: ' + item));
  for (const a of p.materials || []) root.append(el('div','small',`${a.kind === 'audio' ? '曲' : '画像'}: ${a.name}`));
  const verdicts = {unchecked:'未確認',pass:'フレーム確認済み',revise:'要修正',uncertain:'判定保留'};
  for (const s of chat.scene_checks || []) {
    const card = el('div','scene-check');
    card.append(el('strong','',`${s.kind} / シーン${s.idx}: ${verdicts[s.verdict] || s.verdict}`));
    for (const issue of s.data.issues || []) card.append(el('div','',issue));
    if (s.data.fix) card.append(el('div','','修正案: '+s.data.fix));
    root.append(card);
  }
  const buttons = el('div','production-actions');
  const actions = [['制作案をまとめる','制作メモと添付素材を確認し、決まったことは聞き直さず、足りない設定はおすすめで制作案をまとめてください。今回は新規生成せず提案だけお願いします。'],['試作を提案','制作メモに沿って5秒の代表シーンの試作を提案してください。'],['続き・復旧を確認','制作メモとStudioの進捗を確認し、完了した部分を残して次の作業や復旧方法を提案してください。']];
  if (p.stage === 'trial') actions.push(['試作を採用して本制作へ','最新の試作を採用します。制作メモの素材と決定済み設定を引き継いで本制作を提案してください。'],['試作の修正を相談','最新の試作の確認結果をもとに修正案をまとめてください。本制作はまだ始めないでください。']);
  for (const [label,text] of actions) {
    const b = el('button','',label); b.type='button'; b.onclick=()=>{ $('#message').value=text; $('#message').focus(); }; buttons.append(b);
  }
  root.append(buttons);
  for (const w of chat.watches || []) if (w.type==='project') {
    const box=el('div','automation-budget');
    box.append(el('strong','',`${w.kind} / ${w.id} のおまかせ回数`));
    const existing=(chat.budgets || []).find(b=>b.project===w.id&&b.kind===w.kind);
    if(existing) box.append(el('p','small',`残り: 再生成${existing.retries}回・復旧${existing.recoveries}回（24時間以内）`));
    const retries=el('select'), recovery=el('select');
    retries.setAttribute('aria-label','許可するシーン再生成回数'); recovery.setAttribute('aria-label','許可する復旧回数');
    for(let n=0;n<=3;n++){const o=el('option','',`再生成 ${n}回`);o.value=String(n);retries.append(o);}
    for(let n=0;n<=2;n++){const o=el('option','',`復旧 ${n}回`);o.value=String(n);recovery.append(o);}
    const save=el('button','','この範囲で許可・更新');save.type='button';save.disabled=chat.status!=='idle';
    save.onclick=act(async()=>{await post(`/chats/${chat.id}/budget`,{project_id:w.id,kind:w.kind,retries:Number(retries.value),recoveries:Number(recovery.value)});await refresh();});
    box.append(retries,recovery,save);root.append(box);
    const compareBox=el('div','automation-budget'), scene=el('input');scene.type='number';scene.min='1';scene.max='1000';scene.value='1';scene.setAttribute('aria-label','比較するシーン番号');
    const compare=el('button','','テイク比較を開く');compare.type='button';
    compare.onclick=act(async()=>{compare.disabled=true;try{await post(`/chats/${chat.id}/compare`,{project_id:w.id,kind:w.kind,index:Number(scene.value)});await refresh();$('#take-comparisons')?.scrollIntoView({behavior:'smooth',block:'start'});}finally{compare.disabled=false;}});
    compareBox.append(el('span','','シーン'),scene,compare);root.append(compareBox);
    const review=el('button','','品質確認を続ける');review.type='button';review.disabled=chat.status!=='idle';
    review.onclick=act(async()=>{await post(`/chats/${chat.id}/messages`,{text:`${w.kind}プロジェクト ${w.id} の品質確認を続けてください。保存済みの判定を維持し、未確認シーンだけフレームを確認してrecord_scene_checkへ短く保存してください。今回は検査と記録だけ行い、生成・再生成・テイク変更は行わないでください。`});await refresh();});
    root.append(review);
  }
}
$('#new-chat').onclick = act(async () => { const c = await post('/chats'); await selectChat(c.id); await renderChats(); $('#message').focus(); });
$('#composer').onsubmit = act(async (e) => { e.preventDefault(); const chat = state.chat; const attachments = [...draft(chat)]; const text = $('#message').value.trim() || (attachments.length ? '添付した素材を使いたいです。用途を相談させてください。' : ''); if (!text || state.busy || uploading) return; $('#send').disabled = true; await post(`/chats/${chat}/messages`, {text, attachment_ids: attachments.map(a => a.attachment_id)}); drafts.set(chat, []); if (state.chat === chat) { $('#message').value = ''; renderAttachments(); } await refresh(); await renderChats(); });
$('#attach').onclick = () => $('#files').click();
$('#files').onchange = act(() => uploadFiles([...$('#files').files]));
let dragDepth = 0;
document.addEventListener('dragenter', e => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); dragDepth++; $('#drop-zone').classList.add('dragover'); } });
document.addEventListener('dragover', e => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
document.addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; $('#drop-zone').classList.remove('dragover'); } });
document.addEventListener('drop', act(async e => { e.preventDefault(); dragDepth = 0; $('#drop-zone').classList.remove('dragover'); await uploadFiles([...e.dataTransfer.files]); }));
$('#message').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!state.busy) $('#composer').requestSubmit(); } });
$('#stop').onclick = act(async () => { await post(`/chats/${state.chat}/stop`); await refresh(); });
$('#auto').onchange = act(async () => { if (!state.chat) return; await post(`/chats/${state.chat}/auto`, {enabled: $('#auto').checked}); await refresh(); });
$('#test-connection').onclick = act(async () => { const b = $('#test-connection'); b.disabled = true; b.textContent = '画像入力も確認中…'; try { const r = await post('/connection-test'); showError(r.ok ? 'LLM接続OK · 画像認識: ' + (r.vision_status || '未確認') : '指定のモデルが見つかりません'); await connectionStatus(); } finally { b.disabled = false; b.textContent = 'LLM 接続を確認'; } });
async function connectionStatus() {
  const status = await api('/status');
  const llmLine = status.provider === 'studio'
    ? `同梱 LLM: ${status.model_label || '(起動待ち)'}` + (status.context_tokens ? ` · 文脈 ${status.context_tokens}` : '') + (status.thinking ? ' · 思考 ON' : '')
    : `${status.model_label || status.model}\n${status.base_url}` + (status.thinking ? ' · 思考 ON' : '');
  $('#connection').textContent = `${llmLine}\nMCP ${status.mcp_connected ? '接続済み' : '未接続'} · ${status.tools} tools${status.tools_mode === 'core' ? '(絞り込み)' : ''}\n画像認識: ${status.vision_status || '未確認'}`;
  $('#vision-note').textContent = status.vision ? '生成完了後、画像・動画フレームを自動確認します。修正・再生成は承認後に実行。画像入力は直近4枚・長辺1024pxまで。連続動作・音声は直接確認できません。' : '生成・変更・削除は承認後に実行。画像認識: ' + (status.vision_status || '未確認') + '。自動品質確認は判定保留になります。';
  return status;
}
async function init() {
  const status = await connectionStatus();
  if (status.mcp_error) showError(status.mcp_error);
  const chats = await renderChats(); const saved = localStorage.getItem('yuzu-chat');
  await selectChat(chats.find(c => c.id === saved)?.id || chats[0]?.id || (await post('/chats')).id);
  await renderChats();
}
act(init)();
setInterval(async () => { if (state.fetching) return; state.fetching = true; try { await refresh(); await renderChats(); await connectionStatus(); } catch (e) { showError(e.message); } finally { state.fetching = false; } }, 1500);
