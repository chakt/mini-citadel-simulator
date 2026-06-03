let activeTool = localStorage.getItem('financeDataExtractActiveTool') || 'stock';
let loadedOptionContracts = [];
let optionDownloadConditions = [];
let conditions = [];
let lastStatusData = null;
let lastPlanData = null;
let lastLoadedJob = null;
let selectedJobId = null;
let refreshTimerId = null;

function currentLang() {
  return localStorage.getItem('simpleStockScreenLang') || 'en';
}

function tr(en, hk) {
  return currentLang() === 'hk' ? hk : en;
}

function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('simpleStockScreenTheme', theme);
  const btn = document.getElementById('themeToggleBtn');
  if (btn) {
    btn.textContent = theme === 'dark' ? tr('Light Mode', '朝早Mode') : tr('Night Mode', '夜晚Mode');
  }
}

function toggleTheme() {
  const current = localStorage.getItem('simpleStockScreenTheme') || 'light';
  applyTheme(current === 'dark' ? 'light' : 'dark');
}

function setLanguage(lang) {
  localStorage.setItem('simpleStockScreenLang', lang);
  document.documentElement.setAttribute('data-lang', lang);

  document.querySelectorAll('[data-i18n-en]').forEach(el => {
    const text = el.getAttribute(`data-i18n-${lang}`);
    if (text !== null) {
      if (el.tagName === 'OPTION') {
        el.text = text;
        el.textContent = text;
      } else {
        el.textContent = text;
      }
    }
  });
  document.querySelectorAll('[data-i18n-placeholder-en]').forEach(el => {
    const text = el.getAttribute(`data-i18n-placeholder-${lang}`);
    if (text) el.setAttribute('placeholder', text);
  });
  document.querySelectorAll('[data-i18n-title-en]').forEach(el => {
    const text = el.getAttribute(`data-i18n-title-${lang}`);
    if (text) el.setAttribute('title', text);
  });

  updateHeaderCopy();
  applyTheme(localStorage.getItem('simpleStockScreenTheme') || 'light');
  rerenderDynamicSections();
}

function updateHeaderCopy() {
  const title = document.getElementById('appTitle');
  const subtitle = document.getElementById('appSubtitle');
  const lang = currentLang();
  if (title) title.textContent = title.getAttribute(`data-i18n-${activeTool}-${lang}`) || title.textContent;
  if (subtitle) subtitle.textContent = subtitle.getAttribute(`data-i18n-${activeTool}-${lang}`) || subtitle.textContent;
}

function opLabel(op){return {gt:'>',ge:'>=',lt:'<',le:'<=',eq:'=',ne:'!='}[op]||op;}
function statusLabel(s){return {queued:tr('queued','排隊中'),waiting_for_rate_limit:tr('waiting','等待限速'),running:tr('running','執行中'),completed:tr('completed','已完成'),failed:tr('failed','失敗'),cancelled:tr('cancelled','已取消')}[s]||s;}
function currentForm(){return document.getElementById(activeTool === 'stock' ? 'stockForm' : 'optionForm');}
function estimateUrl(){
  if (activeTool === 'stock') return '/api/stock/estimate';
  if (activeTool === 'option') return '/api/options/download_conditions_estimate';
  return '/api/options/estimate';
}


function isStockPriceOnlyMode(){
  return activeTool === 'stock'
    && document.getElementById('stockDataMode')?.value === 'ticker-range'
    && document.getElementById('downloadPriceOnly')?.checked;
}

function updateStockPriceOnlyUi(){
  const priceOnly = isStockPriceOnlyMode();
  const conditionPanel = document.querySelector('#stockTool details:nth-of-type(2)');
  if(conditionPanel){
    conditionPanel.classList.toggle('muted-disabled-panel', priceOnly);
  }
  const hintId = 'stockPriceOnlyHint';
  let hint = document.getElementById(hintId);
  if(priceOnly && !hint && conditionPanel){
    hint = document.createElement('div');
    hint.id = hintId;
    hint.className = 'hint-box';
    hint.textContent = tr('Download price only is on. Stock Condition Manager will be ignored for this run.', '已開啟只下載價格。今次執行會忽略正股條件管理。');
    conditionPanel.querySelector('.panel-body')?.prepend(hint);
  }
  if(!priceOnly && hint) hint.remove();
}

function syncSharedCacheControls(){
  const a=document.getElementById('useRawCacheStock'), b=document.getElementById('useRawCacheOption'), c=document.getElementById('forceRefreshStock'), d=document.getElementById('forceRefreshOption');
  if(a&&b)b.checked=a.checked;
  if(c&&d)d.checked=c.checked;
}

async function runCurrentTool(){
  if (activeTool === 'stock') {
    if(!isStockPriceOnlyMode()) ensureDefaultCondition();
    syncSharedCacheControls();
    const form = currentForm();
    const runBtn = document.getElementById('runBtn');
    const oldText = runBtn ? runBtn.textContent : '';
    if(runBtn) runBtn.textContent = tr('Creating job...','建立 job 中...');
    try{
      const response = await fetch('/stock/run', {
        method: 'POST',
        headers: {'X-Requested-With': 'fetch', 'Accept': 'application/json'},
        body: new FormData(form)
      });
      const data = await response.json();
      if(!response.ok) throw new Error(data.error || `Stock run HTTP ${response.status}`);
      await refreshStatus();
      if(data.job_id) await loadJob(data.job_id);
    }catch(e){
      const panel=document.getElementById('resultsPanel');
      if(panel) panel.innerHTML=`<p class="error">${e}</p>`;
    }finally{
      if(runBtn) runBtn.textContent = oldText || tr('Run Current Tool','執行目前工具');
    }
    return;
  }
  if (activeTool === 'option') {
    await runOptionDownloadConditions();
    return;
  }
}

function switchTool(tool){
  activeTool = tool || 'stock';
  localStorage.setItem('financeDataExtractActiveTool', activeTool);
  const toolSelect = document.getElementById('toolSelect');
  if (toolSelect && toolSelect.value !== activeTool) toolSelect.value = activeTool;
  document.getElementById('stockTool').classList.toggle('hidden', activeTool !== 'stock');
  document.getElementById('optionTool').classList.toggle('hidden', activeTool !== 'option');
  updateHeaderCopy();
  renderCalculationHelp(false);
  buildApiCallPlan();
}

function conditionLabel(c){return c.label || `${c.start_field||'open'} -> ${c.end_field||'close'} ${c.metric} ${opLabel(c.operator)} ${c.threshold}`;}
function addConditionObject(c){conditions.push(c);renderConditions();renderCalculationHelp(false);buildApiCallPlan();}
function selectedConditionFields(){return {start_field:document.getElementById('conditionStartField').value,end_field:document.getElementById('conditionEndField').value};}
function conditionFromPreset(){
  const preset=document.getElementById('conditionPreset').value;
  const {start_field,end_field}=selectedConditionFields();
  const xRaw=document.getElementById('presetX').value;
  const x=xRaw===''?null:Math.abs(parseFloat(xRaw));
  const yRaw=document.getElementById('presetY')?.value || '';
  const y=yRaw===''?null:Math.abs(parseFloat(yRaw));

  function c(metric,operator,threshold,label=null){
    return {metric,operator,threshold,start_field,end_field,label:label || `${start_field} -> ${end_field} ${metric} ${opLabel(operator)} ${threshold}`};
  }

  if(preset !== 'custom' && x === null){
    alert(tr('Please enter X first.', '請先輸入 X。'));
    return [];
  }

  if(preset==='custom'){
    const metric=document.getElementById('customMetric').value;
    const operator=document.getElementById('customOperator').value;
    const threshold=parseFloat(document.getElementById('customThreshold').value);
    if(Number.isNaN(threshold)) throw new Error(tr('Custom threshold is required.','Custom threshold 必須填。'));
    return [c(metric,operator,threshold)];
  }

  if(Number.isNaN(x)) throw new Error('X is required.');
  if(preset==='volume-over') return [c('volume','ge',x,`window_volume >= ${x}`)];
  if(preset==='up-over') return [c('pct_change','ge',x)];
  if(preset==='down-over') return [c('pct_change','le',-x)];
  if(preset==='within-abs') return [c('abs_pct_change','le',x)];
  if(preset==='either-over') return [c('abs_pct_change','ge',x)];

  if((preset==='up-between'||preset==='down-between') && y===null){
    throw new Error('Y is required for between condition.');
  }
  if(preset==='up-between'){
    const low=Math.min(x,y), high=Math.max(x,y);
    return [c('pct_change','ge',low), c('pct_change','le',high)];
  }
  if(preset==='down-between'){
    const low=Math.min(x,y), high=Math.max(x,y);
    return [c('pct_change','ge',-high), c('pct_change','le',-low)];
  }
  throw new Error('Unknown preset.');
}

function renderConditions(){
  const list=document.getElementById('conditionList'); const hidden=document.getElementById('conditionsJson'); if(!list||!hidden)return;
  const logic=document.getElementById('conditionLogic').value||'AND';
  if(!conditions.length){
    list.innerHTML=`<p class="muted">${tr('No conditions added yet.','暫時未有 condition。')}</p>`;
  } else {
    list.innerHTML=conditions.map((c,i)=>`<div class="condition-item"><div><strong>${i+1}. ${conditionLabel(c)}</strong><div class="muted">${tr('metric','metric')} ${c.metric} · ${tr('operator','operator')} ${opLabel(c.operator)} · ${tr('threshold','threshold')} ${c.threshold}</div></div><button type="button" class="danger small" onclick="removeCondition(${i})">${tr('Remove','Remove')}</button></div>`).join('');
  }
  hidden.value=JSON.stringify({logic,conditions});
}
function removeCondition(i){conditions.splice(i,1);renderConditions();renderCalculationHelp(false);buildApiCallPlan();}
function ensureDefaultCondition(){
  // v18.7.1: no default stock condition. User must explicitly add conditions.
  return;
}

function updateConditionInputs(){
  const preset=document.getElementById('conditionPreset')?.value || 'within-abs';
  const isBetween = preset === 'up-between' || preset === 'down-between';
  document.getElementById('customInputs')?.classList.toggle('hidden', preset !== 'custom');
  document.getElementById('presetYBox')?.classList.toggle('inactive-field', !isBetween);
  const presetY=document.getElementById('presetY');
  if(presetY) presetY.disabled = !isBetween;
  const hideFieldPair = preset === 'volume-over';
  document.querySelectorAll('.field-pair-input').forEach(el => el.classList.toggle('inactive-field', hideFieldPair));
  renderCalculationHelp(false);
}

function updateStockFields(){
  const mode=document.getElementById('stockDataMode').value;
  document.getElementById('stockDailyFields').classList.toggle('hidden',mode!=='daily-universe');
  document.getElementById('stockTickerFields').classList.toggle('hidden',mode!=='ticker-range');
  updateStockPriceOnlyUi();
  renderCalculationHelp(false);
}
function updateDailyRange(){document.getElementById('dailyRangeFields').classList.toggle('hidden',!document.getElementById('dailyRangeToggle').checked);renderCalculationHelp(false); renderOptionConditions();}

function updateOptionFilterFields(){
  const exp = document.getElementById('expirationMode')?.value || 'any';
  document.getElementById('expirationExactBox')?.classList.toggle('hidden', exp !== 'exact');
  document.getElementById('expirationRangeBox')?.classList.toggle('hidden', exp !== 'range');
  const strike = document.getElementById('strikeMode')?.value || 'any';
  document.getElementById('strikeExactBox')?.classList.toggle('hidden', strike !== 'exact');
  document.getElementById('strikeRangeBox')?.classList.toggle('hidden', strike !== 'range');
  renderCalculationHelp(false);
}

function calculationHelpHtml(){
  if(activeTool==='option'){
    return `<div class="help-card"><strong>${tr('Option extract method','期權抽取方法')}</strong><p>${tr('Step A loads option contracts from','步驟 A 會從')} <code>/v3/reference/options/contracts</code> ${tr('using the selected underlying, contract type, expiry filter, strike filter, and max contract cap.','按正股代號、合約類型、到期日、行使價同最多合約數載入合約。')}</p><p>${tr('Step B adds selected contracts plus price-bar settings into the Option Download Condition Manager. Build API Call Plan then estimates one aggregate-bars call per option ticker.','步驟 B 會將已選合約同價格 bar 設定加入期權下載條件管理。建立 API Call 計劃時，通常每個 option ticker 會對應一個 aggregate-bars call。')}</p><p><code>/v2/aggs/ticker/{optionsTicker}/range/{multiplier}/{timespan}/{from}/{to}</code></p></div>`;
  }
  if(isStockPriceOnlyMode()){
    return `<div class="help-card"><strong>${tr('Stock price download method','正股價格下載方法')}</strong><p>${tr('Ticker Range + Download price only will call the stock aggregate bars endpoint once per ticker. Stock Condition Manager is ignored.','Ticker Range + 只下載價格會每隻 ticker call 一次 stock aggregate bars endpoint。正股條件管理會被忽略。')}</p><p><code>/v2/aggs/ticker/{stocksTicker}/range/{multiplier}/{timespan}/{from}/{to}</code></p></div>`;
  }
  return `<div class="help-card"><strong>${tr('Stock calculation method','正股計算方法')}</strong><pre>value_change = end_value - start_value
pct_change = (end_value / start_value - 1) * 100
abs_pct_change = abs(pct_change)</pre><p>${tr('Endpoint compares start and end points. Window OHLC compresses a selected range into one OHLC summary. Any-day mode checks each daily bar separately.','Endpoint 會比較開始及結束點。Window OHLC 會將所選範圍壓縮成一組 OHLC summary。Any-day mode 會逐日檢查每條 daily bar。')}</p><p>${tr('Note: low -> high measures range distance, not necessarily chronological tradable return.','注意：low -> high 只量度區間最低價至最高價距離，不一定代表時間上可交易的先低後高回報。')}</p></div>`;
}
function renderCalculationHelp(forceOpen=false){const p=document.getElementById('calculationHelpPanel'); if(!p)return; if(forceOpen)p.classList.remove('hidden'); if(!p.classList.contains('hidden'))p.innerHTML=calculationHelpHtml();}
function resetResultsTableScroll(){document.querySelectorAll('.results-table').forEach(w=>w.scrollLeft=0);}

function formatQueueStatus(data){
  const q=data.api_queue||{}, summary=q.summary||{}, rate=q.rate_limit||{}, tasks=(q.tasks||[]).filter(t => (t.age_seconds ?? 0) <= 600);
  const top=`<div class="status-grid"><div><strong>${tr('Queued','排隊中')}:</strong> ${summary.queued??0}</div><div><strong>${tr('Waiting','等待中')}:</strong> ${summary.waiting_for_rate_limit??0}</div><div><strong>${tr('Running','執行中')}:</strong> ${summary.running??0}</div><div><strong>${tr('Failed','失敗')}:</strong> ${summary.failed??0}</div><div><strong>${tr('Used','已用')}:</strong> ${rate.calls_used_in_window??'-'}</div><div><strong>${tr('Available','可用')}:</strong> ${rate.calls_available_now??'-'}</div><div><strong>${tr('Next','下一個')}:</strong> ${rate.seconds_until_next_slot??'-'}s</div><div><strong>429:</strong> ${rate.paused_due_to_429?tr('yes','是'):tr('no','否')}</div></div>`;
  const taskHtml=tasks.length?`<div class="api-task-list">${tasks.map(task=>`<div class="api-task"><div class="api-task-main"><strong>${tr('Task','Task')} #${task.task_id}</strong><span class="badge">${statusLabel(task.status)}</span><span>${task.name}</span></div><div class="muted">${tr('Actual queue task ID is global and may not match planned call number. Age','Actual queue task ID 係全局序號，未必等於 planned call number。Age')} ${task.age_seconds}s ${task.error||''}</div>${['queued','waiting_for_rate_limit'].includes(task.status) ? `<button class="danger small" onclick="cancelTask(${task.task_id})">${tr('Cancel','取消')}</button>` : ''}</div>`).join('')}</div>`:`<p class="muted pad">${tr('No active API tasks.','暫時沒有 active API task。')}</p>`;
  return top+'<hr>'+taskHtml;
}
function formatJobs(data){
  const jobs=data.screener_jobs||[];
  return jobs.length?jobs.map(job=>{
    const selected = String(job.job_id) === String(selectedJobId);
    const rows = job.row_count ?? 0;
    return `<button class="job-item ${job.status} ${selected?'selected':''}" data-job-id="${job.job_id}" type="button" title="${tr('Click to load result','撳入去載入 result')}"><span>#${job.job_id}</span><strong>${statusLabel(job.status)}</strong><small>${rows} ${tr('rows','行')}</small><em>[${job.job_type}] ${job.job_description||''}</em></button>`;
  }).join(''):`<p class="muted">${tr('No jobs yet.','暫時未有工作。')}</p>`;
}
function renderStatus(data){
  lastStatusData=data;
  const queueBox=document.getElementById('queueBox');
  const jobsBox=document.getElementById('jobsBox');
  if(queueBox) queueBox.innerHTML=formatQueueStatus(data);
  if(jobsBox) jobsBox.innerHTML=formatJobs(data);

  const jobs=data.screener_jobs||[];
  if(jobs.length){
    const selectedExists = selectedJobId && jobs.some(j => String(j.job_id) === String(selectedJobId));
    if(!selectedExists && !lastLoadedJob){
      selectedJobId = jobs[0].job_id;
      loadJob(selectedJobId, {silent:true});
    } else if(selectedJobId){
      const current = jobs.find(j => String(j.job_id) === String(selectedJobId));
      const loadedStatus = lastLoadedJob?.status;
      const loadedRows = lastLoadedJob?.row_count;
      const loadedCsv = lastLoadedJob?.result_csv_path;
      if(current && (current.status !== loadedStatus || current.row_count !== loadedRows || current.result_csv_path !== loadedCsv)){
        loadJob(selectedJobId, {silent:true});
      }
    }
  }
}
async function refreshStatus(){
  try{
    const r=await fetch('/api/status');
    const data=await r.json();
    if(!r.ok) throw new Error(data.error || `Status HTTP ${r.status}`);
    renderStatus(data);
  }catch(e){
    const queueBox=document.getElementById('queueBox');
    if(queueBox) queueBox.innerHTML=`<p class="error">${e}</p>`;
  }
}
async function cancelTask(id){
  await fetch(`/api/queue/cancel/${id}`,{method:'POST'});
  if(lastStatusData?.api_queue?.tasks){
    lastStatusData.api_queue.tasks = lastStatusData.api_queue.tasks.filter(t => String(t.task_id) !== String(id));
    renderStatus(lastStatusData);
  }
  await refreshStatus();
}
async function cancelAllQueued(){
  const response = await fetch('/api/queue/cancel_all',{method:'POST'});
  const data = await response.json().catch(()=>({}));
  await refreshStatus();
  const box = document.getElementById('estimateBox');
  if (box) box.innerHTML = `${tr('Cancelled queued/waiting API tasks','已取消排隊 / 等待中的 API tasks')}: ${data.cancelled ?? 0}`;
}
function renderApiPlan(data){
  lastPlanData=data;
  const est=data.estimate||{}, calls=data.api_call_plan||[];
  const totalPlanned = est.max_possible_calls ?? calls.length ?? 0;
  const apiNeeded = est.base_calls ?? 0;
  const cacheHits = est.cache_hits ?? 0;
  document.getElementById('estimateBox').innerHTML=`
    <div><strong>${tr('Planned calls','Planned calls')}:</strong> ${totalPlanned}</div>
    <div><strong>${tr('API needed after cache','扣除 cache 後要 call API')}:</strong> ${apiNeeded} · <strong>${tr('Cache hits','Cache hits')}:</strong> ${cacheHits}</div>
    <div class="muted">${tr('Note: planned call numbers are per current plan only. Actual API task IDs may include older/running tasks in the shared queue, so they do not need to match.','注意：Planned call # 只係今次 plan 入面嘅序號。Actual API task ID 係 shared queue 全局編號，可能包含之前未完成/正在跑嘅 task，所以唔一定同 planned number 對齊。')}</div>
    ${est.warning?`<div class="muted">${est.warning}</div>`:''}
  `;
  document.getElementById('plannedCallsBox').innerHTML=calls.length?`
    <table>
      <thead><tr><th>${tr('Plan #','Plan #')}</th><th>${tr('Source','來源')}</th><th>${tr('Ticker','Ticker')}</th><th>${tr('Endpoint / Purpose','Endpoint / Purpose')}</th></tr></thead>
      <tbody>${calls.map((call,idx)=>`
        <tr>
          <td>${idx+1}</td>
          <td><span class="source-badge ${call.cache_hit?'cache-hit':'api-needed'}">${call.cache_hit?'CACHE':'API'}</span></td>
          <td>${call.ticker||''}</td>
          <td><code>${call.endpoint}</code><div class="muted">${call.purpose||''}</div><div class="muted">${call.cache_path||''}</div></td>
        </tr>`).join('')}
      </tbody>
    </table>`:`<p class="muted">${tr('No planned calls. Add conditions or load contracts first.','暫時未有 planned calls。請先加入 condition 或 load contracts。')}</p>`;
}
async function buildApiCallPlan(){
  if(activeTool==='stock' && !isStockPriceOnlyMode()) ensureDefaultCondition();
  syncSharedCacheControls();
  const estimateBox=document.getElementById('estimateBox');
  estimateBox.innerHTML=tr('Building plan...','建立計劃中...');
  let response;
  if(activeTool==='option'){
    const payload = {conditions: optionDownloadConditions};
    response = await fetch('/api/options/download_conditions_estimate', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload)
    });
  } else {
    const form=new FormData(currentForm());
    response = await fetch(estimateUrl(),{method:'POST',body:form});
  }
  const data=await response.json();
  if(!response.ok){
    estimateBox.innerHTML=`<span class="error">${data.error}</span>`;
    return;
  }
  renderApiPlan(data);
}
function etDateTimeToMillis(dateValue, timeValue, fallbackTime){
  if(!dateValue) return '';
  const time = timeValue || fallbackTime || '00:00';
  // Browser parses this as local time. For Toronto/ET users this is OK.
  // Backend/chart still stores both UTC and ET. A future backend helper can make this fully timezone-independent.
  const dt = new Date(`${dateValue}T${time}:00`);
  if(Number.isNaN(dt.getTime())) return dateValue;
  return String(dt.getTime());
}

function priceRangePayloadValues(){
  const timespan = document.getElementById('priceTimespan')?.value || 'day';
  const fromDate = document.getElementById('priceFromDate')?.value;
  const toDate = document.getElementById('priceToDate')?.value;
  const fromTime = document.getElementById('priceFromTime')?.value || '09:30';
  const toTime = document.getElementById('priceToTime')?.value || '16:00';
  if(timespan === 'day' || timespan === 'week' || timespan === 'month'){
    return {price_from: fromDate, price_to: toDate, price_from_display: `${fromDate} ${fromTime} ET`, price_to_display: `${toDate} ${toTime} ET`};
  }
  return {
    price_from: etDateTimeToMillis(fromDate, fromTime, '09:30'),
    price_to: etDateTimeToMillis(toDate, toTime, '16:00'),
    price_from_display: `${fromDate} ${fromTime} ET`,
    price_to_display: `${toDate} ${toTime} ET`
  };
}

function selectedLoadedContractTickers(){
  return Array.from(document.querySelectorAll('.loaded-contract-select:checked'))
    .map(el => el.dataset.optionTicker)
    .filter(Boolean);
}

function optionDiscoveryFormPayload(){
  const form = document.getElementById('optionForm');
  return new FormData(form);
}

async function loadOptionContracts(){
  syncSharedCacheControls();
  const box = document.getElementById('loadedContractsBox');
  box.innerHTML = `<p class="muted">${tr('Loading contracts...','Loading contracts...')}</p>`;
  try {
    const response = await fetch('/api/options/load_contracts', {method:'POST', body: optionDiscoveryFormPayload()});
    const data = await response.json();
    if(!response.ok){
      box.innerHTML = `<p class="error">${data.error}</p>`;
      return;
    }
    loadedOptionContracts = data.contracts || [];
    renderLoadedContracts(data);
    defaultOptionPriceDatesFromSpec(data.spec || {});
  } catch (err) {
    box.innerHTML = `<p class="error">${err}</p>`;
  }
}

function defaultOptionPriceDatesFromSpec(spec){
  let fromDate = spec.expiration_from || spec.expiration_date || spec.as_of || document.querySelector('[name="as_of"]')?.value || '';
  let toDate = spec.expiration_to || spec.expiration_date || spec.as_of || document.querySelector('[name="as_of"]')?.value || fromDate;
  if(fromDate && document.getElementById('priceFromDate')) document.getElementById('priceFromDate').value = fromDate;
  if(toDate && document.getElementById('priceToDate')) document.getElementById('priceToDate').value = toDate;
  if(document.getElementById('priceFromTime') && !document.getElementById('priceFromTime').value) document.getElementById('priceFromTime').value = '09:30';
  if(document.getElementById('priceToTime') && !document.getElementById('priceToTime').value) document.getElementById('priceToTime').value = '16:00';
}

function renderLoadedContracts(data){
  const box = document.getElementById('loadedContractsBox');
  const contracts = data.contracts || [];
  if(!contracts.length){
    box.innerHTML = `<p class="muted">${tr('No contracts returned.','No contracts returned.')}</p>`;
    return;
  }
  const cols = ['option_ticker','contract_type','expiration_date','strike_price','exercise_style','shares_per_contract'];
  box.innerHTML = `
    <div class="loaded-contract-meta">
      <strong>${tr('Loaded contracts','Loaded contracts')}:</strong> ${contracts.length}
      ${data.meta?.truncated_by_max_contracts ? `<span class="warning">${tr('truncated by max contracts','已按最多合約數截斷')}</span>` : ''}
    </div>
    <div class="loaded-contract-toolbar">
      <button type="button" class="primary small" onclick="setLoadedContractSelection(true)">${tr('Select All','全選')}</button>
      <button type="button" class="secondary small" onclick="setLoadedContractSelection(false)">${tr('Unselect All','取消全選')}</button>
      <span class="muted">${tr('Use checkboxes to decide which option tickers go into the download condition.','用 checkbox 選擇邊啲 option tickers 會加入 download condition。')}</span>
    </div>
    <div class="table-wrap mini-table">
      <table>
        <thead><tr><th>${tr('Select','選擇')}</th>${cols.map(c=>`<th>${c}</th>`).join('')}</tr></thead>
        <tbody>${contracts.slice(0,200).map((row,i)=>`
          <tr>
            <td><input type="checkbox" class="loaded-contract-select" data-option-ticker="${row.option_ticker}" checked></td>
            ${cols.map(c=>`<td>${row[c]??''}</td>`).join('')}
          </tr>`).join('')}
        </tbody>
      </table>
    </div>
    <p class="muted" data-dynamic-i18n="loaded-contract-note">
      <span>${tr(`Preview shows up to ${data.spec?.max_contracts ?? contracts.length} contracts. Selected tickers are added to download conditions.`,`Preview 最多顯示 ${data.spec?.max_contracts ?? contracts.length} contracts；已 tick 的 ticker 會加入 download condition。`)}</span>
    </p>
  `;
  setLanguage(currentLang());
}

function setLoadedContractSelection(selected){
  document.querySelectorAll('.loaded-contract-select').forEach(el => { el.checked = selected; });
}

function addOptionDownloadCondition(){
  if(!loadedOptionContracts.length){
    alert(tr('Load contracts first.', '請先 Load contracts。'));
    return;
  }
  const selected = selectedLoadedContractTickers();
  const tickers = selected.length ? selected : loadedOptionContracts.map(r=>r.option_ticker).filter(Boolean);
  const selectedSet = new Set(tickers);
  const contracts = loadedOptionContracts.filter(r => selectedSet.has(r.option_ticker));
  const condition = {
    id: Date.now(),
    underlying_ticker: document.querySelector('[name="underlying_ticker"]')?.value?.toUpperCase() || '',
    option_tickers: tickers,
    contracts: contracts,
    contract_count: tickers.length,
    ...priceRangePayloadValues(),
    timespan: document.getElementById('priceTimespan')?.value || 'day',
    multiplier: parseInt(document.getElementById('priceMultiplier')?.value || '1'),
    adjusted: document.getElementById('priceAdjusted')?.value || 'true',
    limit: parseInt(document.getElementById('priceLimit')?.value || '50000'),
    discovery: {
      contract_type: document.querySelector('[name="contract_type"]')?.value || 'both',
      expiration_mode: document.querySelector('[name="expiration_mode"]')?.value || 'any',
      expiration_date: document.querySelector('[name="expiration_date"]')?.value || '',
      expiration_from: document.querySelector('[name="expiration_from"]')?.value || '',
      expiration_to: document.querySelector('[name="expiration_to"]')?.value || '',
      strike_mode: document.querySelector('[name="strike_mode"]')?.value || 'any',
      strike_price: document.querySelector('[name="strike_price"]')?.value || '',
      strike_from: document.querySelector('[name="strike_from"]')?.value || '',
      strike_to: document.querySelector('[name="strike_to"]')?.value || ''
    }
  };
  optionDownloadConditions.push(condition);
  renderOptionConditions();
  buildApiCallPlan();
}

function removeOptionCondition(id){
  optionDownloadConditions = optionDownloadConditions.filter(c => String(c.id) !== String(id));
  renderOptionConditions();
  buildApiCallPlan();
}

function renderOptionConditions(){
  const box = document.getElementById('optionConditionList');
  if(!box) return;
  if(!optionDownloadConditions.length){
    box.innerHTML = `<p class="muted">${tr('No option download conditions added yet.','暫時未有 option download condition。')}</p>`;
    return;
  }
  box.innerHTML = optionDownloadConditions.map((c,idx)=>`
    <div class="condition-item">
      <div>
        <strong>${idx+1}. ${c.underlying_ticker} ${tr('option price download','option price download')}</strong>
        <div class="muted">${c.contract_count} ${tr('contracts','contracts')} · ${(c.price_from_display||c.price_from)} -> ${(c.price_to_display||c.price_to)} · ${c.multiplier} ${c.timespan} · adjusted=${c.adjusted}</div>
      </div>
      <button type="button" class="danger small" onclick="removeOptionCondition(${c.id})">${tr('Remove','Remove')}</button>
    </div>
  `).join('');
}

async function runOptionDownloadConditions(){
  if(!optionDownloadConditions.length){
    alert(tr('Add at least one option download condition first.', '請先加入至少一條 option download condition。'));
    return;
  }
  const runBtn = document.getElementById('runBtn');
  const oldText = runBtn ? runBtn.textContent : '';
  if(runBtn) runBtn.textContent = tr('Creating job...','建立 job 中...');
  try{
    const response = await fetch('/options/run_download_conditions', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({conditions: optionDownloadConditions})
    });
    const data = await response.json();
    if(!response.ok){
      throw new Error(data.error || tr('Failed to create option download job.','未能建立期權下載 job。'));
    }
    await refreshStatus();
    if(data.job_id) await loadJob(data.job_id);
  }catch(e){
    const panel=document.getElementById('resultsPanel');
    if(panel) panel.innerHTML=`<p class="error">${e}</p>`;
    alert(e.message || e);
  }finally{
    if(runBtn) runBtn.textContent = oldText || tr('Run Current Tool','執行目前工具');
  }
}

function renderResults(job){
  lastLoadedJob=job;
  const p=document.getElementById('resultsPanel');
  const rows=job.result_preview||[];
  let cols=(job.result_columns&&job.result_columns.length)?job.result_columns:(rows.length?Object.keys(rows[0]):[]);
  let table=`<p class="muted">${tr('No result preview yet.','暫時未有結果預覽。')}</p>`;
  const isOptionDiscovery = job.job_type === 'option';
  if(rows.length){
    const showChart = job.job_type === 'option_price_download' || job.job_type === 'stock_price_download';
    let displayCols = cols.slice();
    if(showChart){
      displayCols = cols.filter(c => c !== 'chart_available');
      if(displayCols.includes('option_ticker')){
        const idx = displayCols.indexOf('option_ticker') + 1;
        displayCols.splice(idx, 0, '__chart__');
      } else {
        displayCols.unshift('__chart__');
      }
    }
    table=`<div class="table-wrap results-table"><table><thead><tr>${displayCols.map(c=>`<th>${c==='__chart__'?tr('Chart','圖表'):c}</th>`).join('')}</tr></thead><tbody>${rows.map((row,i)=>{
      const optTicker = row.option_ticker || row.ticker || '';
      return `<tr>${displayCols.map(c=>{
        if(c==='__chart__'){
          const instrumentType = row.option_ticker ? 'option' : 'stock';
          const instrumentId = `${instrumentType}:${optTicker}`;
          const grapherUrl = `/grapher?source_job_id=${encodeURIComponent(job.job_id)}&instrument_id=${encodeURIComponent(instrumentId)}&autorender=1`;
          return `<td>${row.chart_available ? `<a class="action-link" target="_blank" href="${grapherUrl}">${tr('View Chart','查看圖表')}</a>` : ''}</td>`;
        }
        return `<td>${row[c]??''}</td>`;
      }).join('')}</tr>`;
    }).join('')}</tbody></table></div>`;
  }
  const dl=job.result_csv_path?`<a class="action-link" href="/jobs/${job.job_id}/download">${tr('Download CSV','下載 CSV')}</a>`:'';
  const spec=job.spec_json_path?`<a class="action-link" href="/jobs/${job.job_id}/spec">${tr('Download Spec JSON','下載 Spec JSON')}</a>`:'';
  const barsDownload = job.price_bars_csv_path ? `<a class="action-link" href="/jobs/${job.job_id}/download_price_bars">${tr('Download Full Price Bars CSV','下載完整價格 Bars CSV')}</a>` : '';
  const batchButton = barsDownload;
  const summaryCards = job.job_type === 'option_price_download' && job.meta ? `
    <div class="result-summary-grid">
      <div class="result-summary-card"><strong>${job.meta.selected_contracts ?? job.meta.contract_count ?? '-'}</strong><span>${tr('selected contracts','selected contracts')}</span></div>
      <div class="result-summary-card"><strong>${job.meta.contracts_with_bars ?? '-'}</strong><span>${tr('contracts with bars','contracts with bars')}</span></div>
      <div class="result-summary-card"><strong>${job.meta.contracts_with_no_data ?? '-'}</strong><span>${tr('no data contracts','no data contracts')}</span></div>
      <div class="result-summary-card"><strong>${job.meta.failed_calls ?? '-'}</strong><span>${tr('failed calls','failed calls')}</span></div>
    </div>` : (job.job_type === 'stock_price_download' && job.meta ? `
    <div class="result-summary-grid">
      <div class="result-summary-card"><strong>${job.meta.selected_tickers ?? '-'}</strong><span>${tr('selected tickers','selected tickers')}</span></div>
      <div class="result-summary-card"><strong>${job.meta.tickers_with_bars ?? '-'}</strong><span>${tr('tickers with bars','tickers with bars')}</span></div>
      <div class="result-summary-card"><strong>${job.meta.tickers_with_no_data ?? '-'}</strong><span>${tr('no data tickers','no data tickers')}</span></div>
      <div class="result-summary-card"><strong>${job.meta.total_bars ?? '-'}</strong><span>${tr('total bars','total bars')}</span></div>
    </div>` : '');
  const metaHtml = job.meta ? `<div><strong>${tr('Meta','資訊')}:</strong> ${Object.entries(job.meta).filter(([k,v])=>!Array.isArray(v)&&typeof v!=='object'&&k!=='price_bars_csv_path').map(([k,v])=>`${k}=${v}`).join(', ')}</div>` : '';
  p.innerHTML=`<div class="result-meta"><div><strong>${tr('Job','工作')}:</strong> #${job.job_id}</div><div><strong>${tr('Type','類型')}:</strong> ${job.job_type}</div><div><strong>${tr('Status','狀態')}:</strong> ${statusLabel(job.status)}</div><div><strong>${tr('Rows','行數')}:</strong> ${job.row_count}</div><div>${dl}</div><div>${spec}</div><div>${batchButton}</div>${summaryCards}${metaHtml}<div><strong>${tr('Cache','快取')}:</strong> hits ${job.cache_stats?.cache_hits??0}, misses ${job.cache_stats?.cache_misses??0}, writes ${job.cache_stats?.cache_writes??0}</div>${job.error?`<div class="error">${job.error}</div>`:''}</div>${table}`;
  resetResultsTableScroll();
}
async function loadJob(id, opts={}){
  selectedJobId = id;
  const panel=document.getElementById('resultsPanel');
  if(panel && !opts.silent) panel.innerHTML=`<p class="results-loading">${tr('Loading result...','載入 result 中...')}</p>`;
  try{
    const r=await fetch(`/api/jobs/${id}`);
    const data=await r.json();
    if(!r.ok) throw new Error(data.error || `Job HTTP ${r.status}`);
    renderResults(data);
    if(lastStatusData){
      const jobsBox=document.getElementById('jobsBox');
      if(jobsBox) jobsBox.innerHTML=formatJobs(lastStatusData);
    }
  }catch(e){
    if(panel) panel.innerHTML=`<p class="error">${e}</p>`;
  }
}
function rerenderDynamicSections(){renderConditions(); if(lastStatusData)renderStatus(lastStatusData); if(lastPlanData)renderApiPlan(lastPlanData); if(lastLoadedJob)renderResults(lastLoadedJob); renderCalculationHelp(false); renderOptionConditions();}



function setupAutoRefresh(){
  const select=document.getElementById('autoRefreshSelect');
  if(!select) return;
  const saved=localStorage.getItem('financeDataExtractRefreshMs') || '3000';
  select.value=saved;
  if(refreshTimerId){
    clearInterval(refreshTimerId);
    refreshTimerId=null;
  }
  const ms=parseInt(select.value || '0');
  if(ms>0){
    refreshTimerId=setInterval(refreshStatus, ms);
  }
  select.onchange=()=>{
    localStorage.setItem('financeDataExtractRefreshMs', select.value);
    setupAutoRefresh();
  };
}

document.addEventListener('click',e=>{
  const b=e.target.closest('[data-job-id]');
  if(b){
    e.preventDefault();
    loadJob(b.dataset.jobId);
  }
});
document.addEventListener('DOMContentLoaded',()=>{
  const savedTheme = localStorage.getItem('simpleStockScreenTheme') || 'light';
  applyTheme(savedTheme);
  const languageSelect = document.getElementById('languageSelect');
  languageSelect.value = currentLang();
  languageSelect.addEventListener('change',()=>setLanguage(languageSelect.value));
  document.getElementById('themeToggleBtn').addEventListener('click',toggleTheme);
  const toolSelect=document.getElementById('toolSelect');
  if(toolSelect){
    toolSelect.value=activeTool;
    toolSelect.addEventListener('change',()=>{
      const value = toolSelect.value;
      if(value === '__open_grapher__'){
        window.open('/grapher', '_blank');
        toolSelect.value = activeTool;
        return;
      }
      if(value === '__portfolio__' || value === '__solver__'){
        alert(value === '__portfolio__' ? 'Portfolio is coming soon.' : 'Solver is coming soon.');
        toolSelect.value = activeTool;
        return;
      }
      switchTool(value);
    });
  }
  document.getElementById('stockDataMode').addEventListener('change',()=>{updateStockFields();buildApiCallPlan();});
  document.getElementById('downloadPriceOnly')?.addEventListener('change',()=>{updateStockPriceOnlyUi();renderCalculationHelp(false);buildApiCallPlan();});
  document.getElementById('dailyRangeToggle').addEventListener('change',()=>{updateDailyRange();buildApiCallPlan();});
  document.querySelectorAll('[name="daily_range_method"], #rangeMethod, #conditionStartField, #conditionEndField, #presetX, #presetY, #customMetric, #customOperator, #customThreshold').forEach(el=>el.addEventListener('change',()=>{renderCalculationHelp(false);buildApiCallPlan();}));
  document.getElementById('conditionPreset').addEventListener('change',()=>{updateConditionInputs();buildApiCallPlan();});
  document.getElementById('expirationMode').addEventListener('change',()=>{updateOptionFilterFields();buildApiCallPlan();});
  document.getElementById('strikeMode').addEventListener('change',()=>{updateOptionFilterFields();buildApiCallPlan();});
  document.querySelectorAll('#optionForm input, #optionForm select').forEach(el=>el.addEventListener('change',()=>{renderCalculationHelp(false);buildApiCallPlan();}));
  document.getElementById('loadContractsBtn')?.addEventListener('click', loadOptionContracts);
  document.getElementById('addOptionConditionBtn')?.addEventListener('click', addOptionDownloadCondition);
  document.getElementById('addConditionBtn').addEventListener('click',()=>conditionFromPreset().forEach(addConditionObject));
  document.getElementById('conditionLogic').addEventListener('change',()=>{renderConditions();buildApiCallPlan();});
  document.getElementById('estimateBtn').addEventListener('click',buildApiCallPlan);
  document.getElementById('runBtn').addEventListener('click',runCurrentTool);
  document.getElementById('cancelAllBtn').addEventListener('click',cancelAllQueued);
  document.getElementById('refreshStatusBtn').addEventListener('click',refreshStatus);
  document.getElementById('calculationHelpBtn').addEventListener('click',(event)=>{
    event.preventDefault();
    event.stopPropagation();
    const panel=document.getElementById('calculationHelpPanel');
    panel.classList.toggle('hidden');
    renderCalculationHelp(!panel.classList.contains('hidden'));
    renderOptionConditions();
  });
  updateStockFields(); updateDailyRange(); updateOptionFilterFields(); updateConditionInputs(); ensureDefaultCondition(); renderOptionConditions(); setLanguage(currentLang()); switchTool(activeTool); setupAutoRefresh(); refreshStatus();
});
window.removeCondition=removeCondition;window.removeOptionCondition=removeOptionCondition;window.cancelTask=cancelTask;window.setLoadedContractSelection=setLoadedContractSelection;
