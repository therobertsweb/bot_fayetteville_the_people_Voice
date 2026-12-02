'use strict';
const $ = id => document.getElementById(id);
const csrf = document.querySelector('meta[name=csrf]').content;
let bots = [], selected = null, tab = 'activity', rows = [], articlePage = 1, deleteToken = null;
let loading = false, toastTimer, optionsLoadedFor = null;
let publicationLoading = false, publicationTimer;
let accountSettings=null, accountsFor=null;
function toast(message) { $('toast').textContent = message; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 6500); }
async function api(path, data) {
  const response = await fetch(path, data === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':csrf}, body:JSON.stringify(data)});
  if(response.status === 401) { location.href='/login'; throw new Error('Inicia sesión'); }
  const payload = await response.json();
  if(!response.ok) throw new Error(payload.error || 'La operación falló');
  return payload;
}
async function operation(path, data={}) {
  const {job} = await api(path,data);
  toast('Operación en curso…');
  for(;;) {
    await new Promise(resolve=>setTimeout(resolve,1000));
    const result = await api('/api/jobs/'+job);
    if(result.status==='error') throw new Error(result.error);
    if(result.status==='done') return result.result;
  }
}
function element(tag, text, className) { const e=document.createElement(tag); if(text!==undefined)e.textContent=text; if(className)e.className=className; return e; }
function showError(error) { toast(error.message || String(error)); }
function guarded(fn) { return async (...args) => { try { await fn(...args); } catch(error) { showError(error); } }; }
function current() { return bots.find(b=>b.id===selected); }
function renderList() {
  $('bot-list').replaceChildren();
  const query=$('search').value.toLowerCase(), group=$('group').value;
  for(const b of bots.filter(b=>(!group || b.group===group) && (b.name+' '+b.folder).toLowerCase().includes(query))) {
    const button=element('button',undefined,'bot-item'+(selected===b.id?' selected':''));
    button.append(element('span',b.group==='Publicadores'?'↗':b.group==='Respuestas'?'↩':'◈','avatar'));
    const text=element('span'); text.append(element('strong',b.name),element('small',b.status+' · '+(b.live?'Trabajo en el sitio':'Observación'))); button.append(text,element('span',undefined,'state-dot'+(b.active?' on':'')));
    button.onclick=guarded(()=>selectBot(b.id)); $('bot-list').append(button);
  }
}
function renderDetail() {
  const b=current(); if(!b) { $('empty').hidden=false; $('bot-detail').hidden=true; return; }
  $('empty').hidden=true; $('bot-detail').hidden=false;
  $('detail-name').textContent=b.name; $('detail-group').textContent=b.group;
  $('detail-folder').textContent=b.folder; $('detail-status').textContent=b.status;
  $('detail-status').className='pill'+(b.active?' on':'');
  $('start').disabled=b.active || b.status==='Sin configurar'; $('stop').disabled=!b.active; $('restart').disabled=!b.active;
  $('mode-label').textContent=b.kind==='service'?(b.active?'Servicio programado; consulta Actividad para el último ciclo.':'Servicio detenido.'):(b.live?'Modo de trabajo en el sitio':'Modo de observación / previsualización')+(b.active?' · PID '+b.pids.join(', '):' · Detenido');
  document.querySelectorAll('[data-tab]').forEach(button=>button.hidden=b.kind==='service' && button.dataset.tab!=='activity');
  $('warnings').replaceChildren(...b.warnings.map(w=>element('p',w,'notice')));
}
async function refresh() {
  if(loading)return; loading=true;
  try {
    const data=await api('/api/bots'); bots=data.bots;
    if(selected && !current()) { selected=null; optionsLoadedFor=null; }
    $('total').textContent=bots.length; $('nav-count').textContent=bots.length;
    $('running').textContent=bots.filter(b=>b.active).length;
    $('stopped').textContent=bots.filter(b=>!b.active&&b.status!=='Sin configurar').length;
    $('unconfigured').textContent=bots.filter(b=>b.status==='Sin configurar').length;
    $('updated').textContent='Actualizado '+new Date().toLocaleTimeString('es');
    $('connection-error').hidden=true; renderList(); renderDetail();
  } catch(error) { $('connection-error').textContent=error.message; $('connection-error').hidden=false; }
  finally { loading=false; }
}
async function selectBot(id) {
  if(bots.find(b=>b.id===id)?.kind==='service') { tab='activity'; document.querySelectorAll('[data-tab]').forEach(button=>button.classList.toggle('active',button.dataset.tab==='activity')); for(const name of ['activity','responses','options','accounts'])$(name+'-tab').hidden=name!=='activity'; }
  selected=id; optionsLoadedFor=null; accountSettings=null; accountsFor=null; renderList(); renderDetail(); await loadTab();
}
async function refreshPublications(force=false) {
  if(publicationLoading)return;
  publicationLoading=true;
  clearTimeout(publicationTimer);
  $('refresh-publications').disabled=true;
  let next=60000;
  try {
    const data=await api('/api/publication-stats',force?{}:undefined), daily=data.daily, drafts=data.drafts;
    $('published-today').textContent=daily.published_today??'—';
    $('publication-day').textContent=daily.date+' · '+daily.timezone;
    $('draft-count').textContent=drafts.count??'—';
    $('draft-status').textContent=drafts.refreshing?'Actualizando cola…':drafts.count===null?'Conteo no disponible':(drafts.stale?'Último conteo disponible · ':'Cola pendiente · ')+new Date(drafts.checked_at).toLocaleString('es');
    const notes=['Publicaciones confirmadas por el bot de cada 10 minutos, según la fecha de su registro.'];
    if(daily.uncertain)notes.push(daily.uncertain+' envíos sin confirmar, excluidos del conteo.');
    if(daily.error)notes.push(daily.error);
    if(drafts.error)notes.push(drafts.error);
    $('publication-status').textContent=notes.join(' ');
    if(drafts.refreshing)next=2000;
  } catch(error) {
    $('publication-status').textContent=error.message;
  } finally {
    publicationLoading=false;
    $('refresh-publications').disabled=false;
    publicationTimer=setTimeout(()=>refreshPublications(),next);
  }
}
async function loadTab() {
  if(!selected)return;
  if(tab==='activity') await loadLogs();
  if(tab==='responses') await loadResponses();
  if(tab==='options') await loadOptions();
  if(tab==='accounts') await loadAccounts();
}
function updateAccountButtons() {
  if(!accountSettings)return;
  const count=$('account-fields').children.length;
  $('add-account').hidden=accountSettings.maximum===1;
  $('add-account').disabled=accountSettings.active||count>=accountSettings.maximum;
  $('save-accounts').disabled=accountSettings.active;
  $('account-fields').querySelectorAll('button').forEach(button=>button.disabled=accountSettings.active||count<=accountSettings.minimum);
}
function addAccountRow(account={id:null,email:'',has_password:false}) {
  const row=element('div',undefined,'account-row');
  if(account.id!==null)row.dataset.accountId=account.id;
  const emailLabel=element('label','Correo / usuario'), email=element('input');
  email.type='email';email.value=account.email;email.required=true;email.autocomplete='off';email.dataset.accountEmail='';
  const passLabel=element('label','Contraseña'), password=element('input');
  password.type='password';password.autocomplete='new-password';password.dataset.accountPassword='';
  password.required=!account.has_password;password.placeholder=account.has_password?'Dejar vacío para conservar la actual':'Introduce la contraseña';
  email.disabled=password.disabled=accountSettings.active;
  emailLabel.append(email);passLabel.append(password);row.append(emailLabel,passLabel);
  const remove=element('button','Quitar cuenta','small');remove.type='button';remove.onclick=()=>{row.remove();updateAccountButtons();};
  if(accountSettings.maximum>1)row.append(remove);
  $('account-fields').append(row);updateAccountButtons();
}
async function loadAccounts() {
  const id=selected;
  $('accounts-form').hidden=true;
  const data=await api('/api/bots/'+id+'/accounts');
  if(selected!==id)return;
  accountSettings=data;accountsFor=id;$('account-fields').replaceChildren();
  const notes=[data.kind==='admin'?(data.persistent?'La cuenta administradora se guarda en account.txt privado para renovar la sesión automáticamente. Deja la contraseña vacía para conservarla.':'Guarda el correo y la contraseña administradores para renovar la sesión del bot. La contraseña no se guarda.'):'Las contraseñas existentes no se muestran. Deja el campo vacío para conservarlas.'];
  if(data.shared_with.length)notes.push('Estas cuentas también las utiliza: '+data.shared_with.join(', ')+'.');
  if(data.active)notes.push('Detén el bot y los que comparten sus cuentas antes de editarlas.');
  $('accounts-note').textContent=notes.join(' ');
  data.accounts.forEach(addAccountRow);
  if(!data.accounts.length)addAccountRow();
  $('accounts-form').hidden=false;updateAccountButtons();
}
async function loadLogs() {
  const id=selected, data=await api('/api/bots/'+id+'/logs');
  if(selected===id) { $('logs').textContent=data.text; $('logs').scrollTop=$('logs').scrollHeight; }
}
async function loadResponses() {
  const id=selected, data=await api('/api/bots/'+id+'/responses'); if(id!==selected)return;
  rows=data.responses; $('known-posts').replaceChildren(element('option','Artículos del historial…')); $('known-posts').firstChild.value='';
  for(const post of data.known_posts) { const option=element('option','Artículo #'+post); option.value=post; $('known-posts').append(option); }
  renderResponses();
}
function renderResponses() {
  const query=$('response-search').value.toLowerCase(), filter=$('response-filter').value;
  const shown=rows.filter(r=>(r.text+' '+r.account).toLowerCase().includes(query) && (filter==='all'||filter==='flagged'&&r.flags.length||filter==='bot'&&(r.attributed||r.source==='Historial local')||filter==='published'&&r.source==='Sitio'));
  $('response-summary').textContent=shown.length+' registros · '+rows.filter(r=>r.flags.length).length+' con observaciones. La atribución al bot usa su historial; otros autores se identifican por ID.';
  $('response-list').replaceChildren();
  if(!shown.length) $('response-list').append(element('p','No hay textos disponibles para este filtro. Carga un artículo del sitio para revisar sus comentarios.','notice'));
  for(const r of shown) {
    const card=element('article',undefined,'response-card'), meta=element('div',undefined,'meta');
    meta.append(element('strong',r.account),element('span',r.source),element('span',r.parent_id?'Respuesta a #'+r.parent_id:'Comentario'),element('span',r.status));
    if(r.attributed)meta.append(element('span','Atribuido al bot'));
    if(r.deletable) { const button=element('button','Eliminar'); button.onclick=guarded(()=>previewDelete(r)); meta.append(button); }
    card.append(meta,element('p',r.text));
    for(const flag of r.flags)card.append(element('span',flag,'tag'));
    if(r.article && r.article.startsWith('https://fayettevillethepeoplevoice.com/blog/')) { const link=element('a','Abrir artículo ↗'); link.href=r.article; link.target='_blank'; link.rel='noopener noreferrer'; card.append(element('br'),link); }
    $('response-list').append(card);
  }
}
async function loadOptions() {
  const id=selected; if(optionsLoadedFor===id)return;
  const data=await api('/api/bots/'+id+'/options'); if(id!==selected)return;
  optionsLoadedFor=id; document.querySelector('input[name=mode][value='+data.mode+']').checked=true;
  $('options-fields').replaceChildren();
  const managed=new Set(['--live','--send-drafts','--publish','--run','--scan-only']);
  for(const field of data.fields) {
    if(managed.has(field.flag))continue;
    const label=element('label',field.flag.replace(/^--/,'').replaceAll('-',' ')); let input;
    if(field.choices.length) { input=element('select'); for(const choice of field.choices) { const option=element('option',choice); option.value=choice; input.append(option); } input.value=field.value; }
    else { input=element('input'); input.type=field.type==='boolean'?'checkbox':field.type==='number'?'number':'text'; if(input.type==='checkbox')input.checked=Boolean(field.value); else input.value=field.value??''; if(input.type==='number')input.step='any'; }
    input.dataset.flag=field.flag; label.append(input);
    if(field.help)label.append(element('span',field.help,'help'));
    $('options-fields').append(label);
  }
  const config=await api('/api/bots/'+id+'/config'); if(id!==selected)return;
  $('config-editor').hidden=!Object.keys(config.fields).length; $('config-fields').replaceChildren();
  const titles={categories:'Categorías',reply_templates:'Plantillas de respuesta (una por línea)',article_urls:'Artículos permitidos (una URL por línea)',interval_seconds:'Segundos entre respuestas',login_interval_seconds:'Segundos entre accesos',watch_seconds:'Segundos entre ciclos',max_articles:'Máximo de artículos',max_replies_per_run:'Máximo de respuestas por ciclo',welcome_template:'Bienvenida',reply_template:'Respuesta de bienvenida',excerpt_length:'Caracteres del fragmento',comment_selector:'Selector de comentarios'};
  for(const [key,value] of Object.entries(config.fields)) {
    const label=element('label',titles[key]||key), input=element(Array.isArray(value)||typeof value==='string'?'textarea':'input');
    input.dataset.config=key; input.dataset.kind=Array.isArray(value)?'array':typeof value;
    if(input.tagName==='INPUT'){input.type='number';input.min=1;}else input.rows=3;
    input.value=Array.isArray(value)?value.join('\n'):value;label.append(input);$('config-fields').append(label);
  }
}
async function loadArticles(page=1) {
  const data=await operation('/api/articles',{page}); articlePage=data.page;
  $('article-browser').hidden=false; $('articles').replaceChildren();
  for(const article of data.articles) { const button=element('button','#'+article.id+' · '+article.title,'article-item'); button.onclick=()=>{ $('post-id').value=article.id; $('article-browser').hidden=true; }; $('articles').append(button); }
  $('article-page').textContent=data.page+' / '+data.pages; $('prev-articles').disabled=data.page<=1; $('next-articles').disabled=data.page>=data.pages;
  toast('Artículos cargados');
}
async function previewDelete(row) {
  const result=await operation('/api/bots/'+selected+'/delete-preview',{comment_id:row.comment_id});
  deleteToken=result.token; $('delete-text').textContent=result.text; $('confirm-dialog').showModal();
}
async function loadSettings() {
  const data=await api('/api/settings');
  $('moderation-status').textContent=data.moderation_configured?'Moderación configurada · se verifican los permisos antes de cada eliminación':'Configura una cuenta con permisos de moderación';
  $('moderation-form').elements.email.value=data.moderation_email;
  for(const [k,v] of Object.entries(data.welcome))if($('welcome-form').elements[k])$('welcome-form').elements[k].value=v;
}
for(const button of document.querySelectorAll('[data-page]'))button.onclick=guarded(async()=> {
  const settings=button.dataset.page==='settings'; $('settings-page').hidden=!settings; $('bots-page').hidden=settings;
  document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b===button)); if(settings)await loadSettings();
});
for(const button of document.querySelectorAll('[data-tab]'))button.onclick=guarded(async()=> {
  tab=button.dataset.tab; document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b===button));
  for(const name of ['activity','responses','options','accounts'])$(name+'-tab').hidden=name!==tab; await loadTab();
});
$('add-account').onclick=()=>addAccountRow();
$('reload-accounts').onclick=guarded(loadAccounts);
$('accounts-form').onsubmit=guarded(async event=>{
  event.preventDefault();
  if(!accountSettings||accountsFor!==selected)throw new Error('Recarga las cuentas antes de guardar');
  const id=selected, accounts=[...$('account-fields').children].map(row=>({id:row.dataset.accountId??null,email:row.querySelector('[data-account-email]').value,password:row.querySelector('[data-account-password]').value}));
  $('save-accounts').disabled=true;
  try {
    toast(await operation('/api/bots/'+id+'/accounts',{version:accountSettings.version,accounts}));
    await refresh();
    if(selected===id)await loadAccounts();
    if(id==='bot_publica_10min')await refreshPublications(true);
  } catch(error) {
    if(selected===id)$('accounts-note').textContent=error.message;
    throw error;
  } finally { if(accountsFor===id)updateAccountButtons(); }
});
for(const action of ['start','stop','restart'])$(action).onclick=guarded(async()=> {
  const b=current(); if(action!=='stop'&&b.live&&!confirm('¿Activar '+b.name+' en el sitio? Puede publicar o crear borradores según sus opciones.'))return;
  $(action).disabled=true;
  try { toast(await operation('/api/bots/'+selected+'/'+action)); }
  finally { await refresh(); if(tab==='activity')await loadLogs(); }
});
$('options-form').onsubmit=guarded(async e=> {
  e.preventDefault(); const values={};
  $('options-fields').querySelectorAll('[data-flag]').forEach(input=>values[input.dataset.flag]=input.type==='checkbox'?input.checked:input.value);
  const result=await api('/api/bots/'+selected+'/options',{mode:document.querySelector('input[name=mode]:checked').value,values});
  toast(result.message); optionsLoadedFor=null; await refresh(); await loadOptions();
});
$('config-form').onsubmit=guarded(async e=>{
  e.preventDefault();const fields={};$('config-fields').querySelectorAll('[data-config]').forEach(input=>{
    fields[input.dataset.config]=input.dataset.kind==='array'?input.value.split('\n').map(s=>s.trim()).filter(Boolean):input.dataset.kind==='number'?Number(input.value):input.value;
  });const result=await api('/api/bots/'+selected+'/config',{fields});toast(result.message);
});
$('confirm-delete').onclick=guarded(async()=> {
  $('confirm-delete').disabled=true;
  try { toast(await operation('/api/delete',{token:deleteToken})); $('confirm-dialog').close(); await loadResponses(); }
  finally { $('confirm-delete').disabled=false; }
});
$('cancel-delete').onclick=()=>$('confirm-dialog').close();
$('sync').onclick=guarded(async()=> { const result=await operation('/api/bots/'+selected+'/sync',{post_id:Number($('post-id').value)}); toast(result.count+' comentarios leídos'); await loadResponses(); });
$('known-posts').onchange=()=>{if($('known-posts').value)$('post-id').value=$('known-posts').value;};
$('load-articles').onclick=guarded(()=>loadArticles()); $('prev-articles').onclick=guarded(()=>loadArticles(articlePage-1)); $('next-articles').onclick=guarded(()=>loadArticles(articlePage+1));
$('search').oninput=renderList; $('group').onchange=renderList; $('response-search').oninput=renderResponses; $('response-filter').onchange=renderResponses;
$('refresh').onclick=guarded(async()=>{await Promise.all([refresh(),refreshPublications(true)]);await loadTab();}); $('refresh-logs').onclick=guarded(loadLogs);
$('refresh-publications').onclick=()=>refreshPublications(true);
$('logout').onclick=guarded(async()=>{await api('/api/logout',{});location.href='/login';});
$('logout-mobile').onclick=$('logout').onclick;
for(const kind of ['moderation','welcome','password'])$(kind+'-form').onsubmit=guarded(async e=> {
  e.preventDefault(); const values=Object.fromEntries(new FormData(e.target)); await api('/api/settings',{kind,...values}); e.target.elements.password.value=''; toast('Configuración guardada'); await loadSettings(); await refresh();
});
refresh(); refreshPublications(); setInterval(refresh,10000);
