let catalog = window.__INITIAL_CATALOG__ || {records: [], summary: {}};
let selectedRecordIds = new Set();
let loadedSummary = null;

let latestChartUrl = null;

function currentTheme(){
  return localStorage.getItem('simpleStockScreenTheme') || 'light';
}

function applyGrapherTheme(theme){
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('simpleStockScreenTheme', theme);
  const btn = byId('grapherThemeToggleBtn');
  if(btn) btn.textContent = theme === 'dark' ? 'Light Mode' : 'Night Mode';
}

async function toggleGrapherTheme(){
  applyGrapherTheme(currentTheme() === 'dark' ? 'light' : 'dark');
  if(loadedSummary && loadedSummary.row_count){
    byId('grapherChartStatus').textContent = 'Theme changed. Re-rendering chart...';
    await renderChart();
  }
}

function updateOpenChartButton(url){
  latestChartUrl = url || latestChartUrl;
  const btn = byId('openChartTopBtn');
  if(!btn) return;
  if(latestChartUrl){
    btn.href = latestChartUrl;
    btn.classList.remove('disabled-link');
    btn.setAttribute('aria-disabled','false');
  }else{
    btn.href = '#';
    btn.classList.add('disabled-link');
    btn.setAttribute('aria-disabled','true');
  }
}

function prefillParams(){
  const params = new URLSearchParams(window.location.search);
  return {
    instrument_id: params.get('instrument_id') || '',
    source_job_id: params.get('source_job_id') || '',
    autorender: params.get('autorender') === '1' || params.get('autorender') === 'true'
  };
}

function applyPrefillSelection(){
  const prefill = prefillParams();
  if(!prefill.instrument_id) return false;
  const records = catalog.records || [];
  let matches = records.filter(r => String(r.instrument_id) === prefill.instrument_id);
  if(prefill.source_job_id){
    const jobPrefix = `job_${prefill.source_job_id}_`;
    const jobMatches = matches.filter(r => String(r.file_path || r.file_name || '').includes(jobPrefix));
    if(jobMatches.length) matches = jobMatches;
  }
  if(!matches.length) return false;
  selectedRecordIds.clear();
  selectedRecordIds.add(matches[0].record_id);
  byId('filterSearch').value = matches[0].display_name || matches[0].ticker || matches[0].option_ticker || '';
  renderInstrumentList();
  return true;
}

async function maybeAutorenderPrefill(){
  const prefill = prefillParams();
  if(!prefill.instrument_id) return;
  const found = applyPrefillSelection();
  if(!found){
    byId('loadedSummary').innerHTML = '<span class="error">Prefilled instrument was not found in catalog. Try Refresh Catalog.</span>';
    return;
  }
  if(prefill.autorender){
    await loadSelected();
    await renderChart();
  }
}


function byId(id){ return document.getElementById(id); }

function uniq(values){
  return [...new Set(values.filter(v => v !== null && v !== undefined && String(v).trim() !== '').map(v => String(v)))].sort();
}

function fillSelect(select, values){
  const current = select.value;
  select.innerHTML = '<option value="">All</option>' + values.map(v => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
  if(values.includes(current)) select.value = current;
}

function escapeHtml(value){
  return String(value ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[m]));
}

function refreshFilterOptions(){
  const records = catalog.records || [];
  fillSelect(byId('filterUnderlying'), uniq(records.map(r => r.underlying_ticker)));
  fillSelect(byId('filterTimespan'), uniq(records.map(r => r.time_span)));
}

function filteredRecords(){
  const type = byId('filterType').value;
  const underlying = byId('filterUnderlying').value;
  const timespan = byId('filterTimespan').value;
  const search = byId('filterSearch').value.trim().toLowerCase();

  return (catalog.records || []).filter(r => {
    if(type && r.instrument_type !== type) return false;
    if(underlying && String(r.underlying_ticker) !== underlying) return false;
    if(timespan && String(r.time_span) !== timespan) return false;
    if(search){
      const hay = [
        r.display_name, r.ticker, r.option_ticker, r.underlying_ticker,
        r.contract_type, r.strike_price, r.expiration_date, r.file_name
      ].map(x => String(x ?? '').toLowerCase()).join(' ');
      if(!hay.includes(search)) return false;
    }
    return true;
  });
}

function renderCatalogSummary(){
  const records = catalog.records || [];
  const summary = catalog.summary || {};
  byId('catalogSummary').innerHTML = `
    <div><strong>Records:</strong> ${records.length}</div>
    <div><strong>Stocks:</strong> ${(summary.stocks || []).join(', ') || '-'}</div>
    <div><strong>Underlyings:</strong> ${(summary.underlyings || []).join(', ') || '-'}</div>
    <div><strong>Options:</strong> ${(summary.options || []).length}</div>
  `;
}

function recordMetaLine(r){
  const range = `${r.start_datetime || '?'} → ${r.end_datetime || '?'}`;
  const bar = `${r.multiplier ?? ''} ${r.time_span ?? ''}`.trim();
  if(r.instrument_type === 'option'){
    return `${r.underlying_ticker || ''} · ${r.contract_type || ''} · strike ${r.strike_price ?? '-'} · exp ${r.expiration_date || '-'} · ${bar} · rows ${r.row_count} · ${range}`;
  }
  return `${r.ticker || ''} · ${bar} · rows ${r.row_count} · ${range}`;
}

function renderInstrumentList(){
  const records = filteredRecords();
  const box = byId('instrumentList');
  if(!records.length){
    box.innerHTML = '<p class="muted pad">No matching data.</p>';
    return;
  }
  box.innerHTML = records.map(r => {
    const checked = selectedRecordIds.has(r.record_id) ? 'checked' : '';
    return `
      <label class="grapher-instrument-card">
        <input type="checkbox" data-record-id="${escapeHtml(r.record_id)}" ${checked}>
        <span>
          <strong>${escapeHtml(r.display_name || r.instrument_id)}</strong>
          <small>${escapeHtml(recordMetaLine(r))}</small>
        </span>
      </label>
    `;
  }).join('');

  box.querySelectorAll('input[type="checkbox"]').forEach(cb => {
    cb.addEventListener('change', () => {
      if(cb.checked) selectedRecordIds.add(cb.dataset.recordId);
      else selectedRecordIds.delete(cb.dataset.recordId);
    });
  });
}

async function refreshCatalog(force=false){
  const r = await fetch(`/api/grapher/catalog${force ? '?refresh=1' : ''}`);
  const data = await r.json();
  if(!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  catalog = data;
  refreshFilterOptions();
  renderCatalogSummary();
  renderInstrumentList();
}

async function loadSelected(){
  const ids = [...selectedRecordIds];
  if(!ids.length){
    byId('loadedSummary').innerHTML = '<span class="error">Select at least one instrument.</span>';
    return;
  }
  byId('loadedSummary').textContent = 'Loading selected CSV data into memory...';
  const r = await fetch('/api/grapher/load', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({record_ids: ids})
  });
  const data = await r.json();
  if(!r.ok){
    byId('loadedSummary').innerHTML = `<span class="error">${escapeHtml(data.error || `HTTP ${r.status}`)}</span>`;
    return;
  }
  loadedSummary = data.loaded;
  const instruments = loadedSummary.instruments || [];
  byId('loadedSummary').innerHTML = `
    <div><strong>Loaded rows:</strong> ${loadedSummary.row_count}</div>
    <div><strong>Loaded instruments:</strong> ${instruments.map(x => escapeHtml(x.display_name)).join(', ')}</div>
  `;

  if(instruments.length){
    const start = instruments.map(x => x.start_datetime).sort()[0];
    const end = instruments.map(x => x.end_datetime).sort().slice(-1)[0];
    if(start && !byId('chartStart').value) byId('chartStart').value = start.slice(0,16);
    if(end && !byId('chartEnd').value) byId('chartEnd').value = end.slice(0,16);
  }
}

async function renderChart(){
  if(!loadedSummary || !loadedSummary.row_count){
    byId('grapherChartStatus').innerHTML = '<span class="error">Load selected data first.</span>';
    return;
  }
  const config = {
    start_datetime: byId('chartStart').value || null,
    end_datetime: byId('chartEnd').value || null,
    price_field: byId('priceField').value || 'close',
    market_hours: byId('marketHours').value || 'all',
    show_stock_price: byId('showStockPrice').checked,
    show_stock_volume: byId('showStockVolume').checked,
    show_option_price: byId('showOptionPrice').checked,
    show_option_volume: byId('showOptionVolume').checked,
    theme: currentTheme(),
  };
  byId('grapherChartStatus').textContent = 'Rendering chart...';
  const r = await fetch('/api/grapher/render', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(config)
  });
  const data = await r.json();
  if(!r.ok){
    byId('grapherChartStatus').innerHTML = `<span class="error">${escapeHtml(data.error || `HTTP ${r.status}`)}</span>`;
    return;
  }
  updateOpenChartButton(data.chart_url);
  byId('grapherChartStatus').textContent = 'Chart rendered.';
  byId('grapherChartFrame').src = data.chart_url;
}

document.addEventListener('DOMContentLoaded', async () => {
  applyGrapherTheme(currentTheme());
  updateOpenChartButton(null);

  refreshFilterOptions();
  renderCatalogSummary();
  renderInstrumentList();

  ['filterType','filterUnderlying','filterTimespan'].forEach(id => byId(id).addEventListener('change', renderInstrumentList));
  byId('filterSearch').addEventListener('input', renderInstrumentList);
  byId('grapherThemeToggleBtn')?.addEventListener('click', toggleGrapherTheme);

  byId('refreshCatalogBtn').addEventListener('click', async () => {
    byId('catalogSummary').textContent = 'Refreshing catalog...';
    try{
      await refreshCatalog(true);
      applyPrefillSelection();
    }
    catch(e){ byId('catalogSummary').innerHTML = `<span class="error">${escapeHtml(e.message || e)}</span>`; }
  });

  byId('selectAllVisibleBtn').addEventListener('click', () => {
    filteredRecords().forEach(r => selectedRecordIds.add(r.record_id));
    renderInstrumentList();
  });

  byId('clearSelectionBtn').addEventListener('click', () => {
    selectedRecordIds.clear();
    renderInstrumentList();
  });

  byId('loadSelectedBtn').addEventListener('click', loadSelected);
  byId('renderChartBtn').addEventListener('click', renderChart);

  await maybeAutorenderPrefill();
});
