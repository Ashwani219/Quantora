'use strict';

const $ = id => document.getElementById(id);
const frames = ['1m','2m','3m','5m','10m','15m','30m','1h','2h','4h','1d','1w'];
const chartNames = { candle:'Candlesticks', renko:'Fixed Renko', atr_renko:'ATR Renko', heikin_ashi:'Heikin-Ashi', range:'Range Bars' };
const ind = {
  chandelier:['Chandelier Exit',{period:22,multiplier:3}],
  anchored_vwap:['Anchored VWAP',{anchor:null}],
  pivots:['Pivot Points',{period:'candle'}],
  ichimoku:['Ichimoku',{conversion:9,base:26,span_b:52,displacement:26}],
  keltner:['Keltner Channels',{period:20,atr_period:10,multiplier:2}],
  williams_r:['Williams %R',{period:14}],
  cci:['CCI',{period:20}],
  mfi:['MFI',{period:14}],
  obv:['OBV',{}],
  hma:['HMA',{period:20}],
  dema:['DEMA',{period:20}],
  tema:['TEMA',{period:20}]
};
const oscillators = new Set(['williams_r','cci','mfi','obv']);
const palette = ['#f9ca66','#98adff','#f3a6ff','#72dafa','#81ed9a','#ff989a','#c8a4ef'];
const defaults = {
  chart_type:'renko', source_timeframe:'3m', timeframe:'3m', brick_size:8, range_size:8,
  atr_period:14, atr_multiplier:1, session_open:'09:15',session_close:'15:30',timezone:'Asia/Kolkata',
  renko_options:false, enable_ce:true, enable_pe:true, weekly_expiries:[],
  strike_interval:50,lot_size:1,lots:1,indicators:[]
};
const numeric = ['brick_size','range_size','atr_period','atr_multiplier','strike_interval','lots','lot_size'];
const scalar = ['chart_type','source_timeframe','timeframe','timezone','session_open','session_close',...numeric];
const sizeLimit = 4 * 1024 * 1024;
let underlying = '', premiums = '', underlyingName = '', premiumsName = '', result, end = 0, runKind = '';
const count = 80;

function el(tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
}
function options(select, values, name = value => value) {
  select.replaceChildren(...values.map(key => new Option(name(key), key)));
}
const frameName = frame => ({'':'Same as chart','1d':'Daily','1w':'Weekly'}[frame] || frame);
const paramNames = {anchor:'Anchor timestamp (ISO with offset)',atr_period:'ATR period',span_b:'Span B',conversion:'Conversion',period:'Period'};
function addIndicator(spec) {
  const row = el('fieldset'), group = el('div'), remove = el('button','Remove');
  group.className = 'fields';
  row.dataset.indicator = spec.name;
  const timeframe = el('select');
  options(timeframe, ['', ...frames], frameName);
  timeframe.value = spec.timeframe ?? '';
  timeframe.dataset.frame = '';
  const label = el('label','Indicator timeframe');
  label.append(timeframe);
  group.append(label);
  Object.entries(ind[spec.name][1]).forEach(([key, fallback]) => {
    const value = spec.params?.[key] ?? fallback;
    const holder = el('label',paramNames[key] || key[0].toUpperCase() + key.slice(1));
    const field = el(fallback === 'candle' ? 'select' : 'input');
    if (fallback === 'candle') options(field,['candle','session']);
    else if (typeof fallback === 'number') {
      Object.assign(field,{type:'number',required:true,min:key==='multiplier'?'0.000001':key==='displacement'?'0':'1',step:key==='multiplier'?'any':'1'});
    } else field.placeholder = '2025-01-07T09:15:00+05:30';
    field.value = value ?? '';
    field.dataset.param = key;
    holder.append(field);
    group.append(holder);
  });
  remove.type = 'button';
  remove.className = 'secondary';
  remove.setAttribute('aria-label','Remove ' + ind[spec.name][0]);
  remove.onclick = () => { row.remove(); $('indicator-choice').focus(); };
  row.append(el('legend',ind[spec.name][0]),group,remove);
  $('indicators').append(row);
}

function toggle() {
  const kind = $('chart_type').value;
  const strategy = $('strategy').checked;
  const enabled = {brick_size:kind==='renko',range_size:kind==='range',atr_period:kind==='atr_renko',
    atr_multiplier:kind==='atr_renko',strike_interval:strategy,lots:strategy,lot_size:strategy,weekly_expiries:strategy};
  Object.entries(enabled).forEach(([key,value]) => {
    $(key).disabled = !value;
    if (['brick_size','range_size','atr_period','atr_multiplier'].includes(key)) $(key).parentElement.hidden = !value;
  });
  $('strategy-fields').hidden = !strategy;
}

function collect() {
  const values = Object.fromEntries(scalar.map(key => [key,numeric.includes(key) ? $(key).valueAsNumber : $(key).value]));
  Object.assign(values,{renko_options:$('strategy').checked,enable_ce:$('ce').checked,enable_pe:$('pe').checked,
    weekly_expiries:$('weekly_expiries').value.split(/[\s,]+/).filter(Boolean)});
  values.indicators = [...$('indicators').children].map(row => {
    const timeframe = row.querySelector('[data-frame]').value;
    return {
      name:row.dataset.indicator, ...(timeframe ? {timeframe} : {}),
      params:Object.fromEntries([...row.querySelectorAll('[data-param]')].map(field => [
        field.dataset.param,field.type === 'number' ? field.valueAsNumber : field.value || null
      ]))
    };
  });
  return values;
}
function apply(config) {
  const data = {...defaults,...config};
  if (!Object.hasOwn(chartNames,data.chart_type) || !frames.includes(data.timeframe) ||
      !frames.slice(0,-1).includes(data.source_timeframe) ||
      !numeric.every(key => Number.isFinite(data[key]) && data[key] > 0) ||
      ![data.renko_options,data.enable_ce,data.enable_pe].every(value => typeof value === 'boolean') ||
      typeof data.timezone !== 'string' || !data.timezone.trim() ||
      ![data.session_open,data.session_close].every(value => typeof value === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(value)) ||
      !Array.isArray(data.weekly_expiries) || !data.weekly_expiries.every(value => typeof value === 'string' && /^\d{4}-\d\d-\d\d$/.test(value)) ||
      !Array.isArray(data.indicators) || data.indicators.length > 12 ||
      !data.indicators.every(spec => spec && Object.hasOwn(ind,spec.name) &&
        (spec.timeframe === undefined || frames.includes(spec.timeframe)) &&
        (spec.params === undefined || (spec.params && typeof spec.params === 'object' && !Array.isArray(spec.params))))) {
    throw new Error('Invalid Advanced Charts settings JSON.');
  }
  scalar.forEach(key => { $(key).value = data[key]; });
  $('strategy').checked = data.renko_options;
  $('ce').checked = data.enable_ce;
  $('pe').checked = data.enable_pe;
  $('weekly_expiries').value = data.weekly_expiries.join(', ');
  $('indicators').replaceChildren();
  data.indicators.forEach(addIndicator);
  toggle();
}

function showSource() {
  $('source').textContent = [underlyingName, premiumsName].filter(Boolean).join(' · ') || 'No data loaded.';
  $('results').hidden = true;
}

async function request(url, init) {
  const response = await fetch(url, init);
  if (!response.ok) {
    let message = 'Request failed (' + response.status + ').';
    try {
      const parsed = await response.json();
      if (typeof parsed.error === 'string') message = parsed.error;
    } catch {}
    throw new Error(message);
  }
  return response;
}

const format = value => Number.isFinite(value) ? new Intl.NumberFormat('en-IN',{maximumFractionDigits:4}).format(value) : '—';
const svgNS = 'http://www.w3.org/2000/svg';
function svg(tag, attrs = {}, label) {
  const item = document.createElementNS(svgNS,tag);
  Object.entries(attrs).forEach(([key,value]) => item.setAttribute(key,value));
  if (label !== undefined) item.textContent = label;
  return item;
}
function table(target, caption, headings, rows) {
  const master = el('table'), head = el('thead'), body = el('tbody'), header = el('tr');
  headings.forEach(label => {
    const th = el('th',label);
    th.scope = 'col';
    header.append(th);
  });
  master.append(el('caption',caption), head, body);
  head.append(header);
  body.append(...rows.map(values => {
    const tr = el('tr');
    tr.append(...values.map(value => el('td',value ?? '—')));
    return tr;
  }));
  target.replaceChildren(master);
}
function seriesGroups() {
  let color = 0;
  return result.indicators.map(group => ({
    name:group.name,
    timeframe:group.timeframe,
    curves:Object.entries(group.series).map(([label,values]) => ({
      label:(ind[group.name]?.[0] || group.name) + (group.timeframe ? ' (' + frameName(group.timeframe) + ')' : '') + ' · ' + label,
      values,color:palette[color++ % palette.length]
    }))
  }));
}
function draw(target, bars, curves, start, stop, fills) {
  const width = 780, height = bars ? 340 : 170;
  const left = 76, right = 19, top = 26, bottom = 22;
  const slots = Math.max(stop - start,1);
  const step = (width - left - right) / slots;
  const x = index => left + step * (index - start + .5);
  const values = curves.flatMap(curve => curve.values.slice(start,stop).filter(Number.isFinite));
  if (bars) bars.forEach(bar => values.push(bar.high,bar.low));
  target.setAttribute('viewBox','0 0 '+width+' '+height);
  target.replaceChildren();
  if (!values.length) {
    target.append(svg('text',{x:left,y:top},'No values in this window.'));
    return;
  }
  let low = Math.min(...values), high = Math.max(...values);
  const padding = (high-low)*.06 || Math.max(Math.abs(low)*.01,1);
  low -= padding;
  high += padding;
  const y = value => top + (high-value)/(high-low)*(height-top-bottom);
  for (let i=0; i<=4; i++) {
    const value = low + (high-low)*i/4;
    const dy = y(value);
    target.append(svg('line',{x1:left,y1:dy,x2:width-right,y2:dy,stroke:'#263649'}),
      svg('text',{x:left-5,y:dy+4,'text-anchor':'end'},format(value)));
  }
  if (bars) bars.forEach((bar,index) => {
    const px = x(start+index), color = bar.close >= bar.open ? '#57e5ca' : '#ff8c9c';
    const item = svg('g',{'data-bar':start+index});
    item.append(svg('title',{},bar.timestamp + ' O ' + bar.open + ' H ' + bar.high + ' L ' + bar.low + ' C ' + bar.close),
      svg('line',{x1:px,x2:px,y1:y(bar.low),y2:y(bar.high),stroke:color}),
      svg('rect',{x:px-step*.3,y:Math.min(y(bar.open),y(bar.close)),width:step*.6,height:Math.max(1.5,Math.abs(y(bar.open)-y(bar.close))),fill:color}));
    target.append(item);
  });
  curves.forEach(curve => {
    let active = false, path = '';
    for (let i=start; i<stop; i++) {
      const value = curve.values[i];
      if (!Number.isFinite(value)) { active=false; continue; }
      path += (active?' L ':' M ')+x(i)+' '+y(value);
      active = true;
    }
    if (path) {
      const line = svg('path',{d:path,fill:'none',stroke:curve.color,'stroke-width':1.6,'data-series':curve.label});
      line.append(svg('title',{},curve.label));
      target.append(line);
    }
  });
  for (const fill of fills || []) {
    const instant = Date.parse(fill.timestamp);
    const timestamps = result.bars;
    if (instant < Date.parse(timestamps[start].timestamp) ||
        (stop < timestamps.length && instant >= Date.parse(timestamps[stop].timestamp))) continue;
    let slot = stop - 1;
    while (slot > start && Date.parse(timestamps[slot].timestamp) > instant) slot--;
    const isBuy = String(fill.side).toLowerCase() === 'buy';
    const cx = x(slot) + (fill.right === 'PE' ? 4 : -4);
    const gy = isBuy ? height-11 : 12;
    const marker = svg('path',{d:isBuy?'M '+cx+' '+(gy-6)+' l -6 12 h 12 Z':'M '+cx+' '+(gy+6)+' l -6 -12 h 12 Z',
      'data-fill':fill.side,fill:isBuy?'#9afacb':'#ffb078',stroke:'#111c28','stroke-width':1.5});
    marker.append(svg('title',{},[fill.timestamp,fill.side,fill.right,fill.strike,'premium',fill.price].join(' ')));
    target.append(marker);
  }
}
function renderWindow() {
  const start = Math.max(0,end-count);
  const bars = result.bars.slice(start,end);
  const groups = seriesGroups();
  const overlays = groups.filter(group => !oscillators.has(group.name)).flatMap(group => group.curves);
  draw($('price-chart'),bars,overlays,start,end,result.strategy?.fills);
  $('chart-legend').replaceChildren(...overlays.map(curve => {
    const item = el('li'), chip = el('span');
    chip.className = 'swatch';
    chip.style.backgroundColor = curve.color;
    item.append(chip,curve.label);
    return item;
  }));
  $('window').textContent = bars.length ? 'Bars '+(start+1)+'–'+end+' of '+result.bars.length : 'No completed bars';
  $('older').disabled = start === 0;
  $('newer').disabled = end >= result.bars.length;
  $('oscillators').replaceChildren(...groups.filter(group => oscillators.has(group.name)).map(group => {
    const panel = el('section'), name = ind[group.name]?.[0] || group.name;
    const chart = svg('svg',{role:'img','aria-label':name});
    draw(chart,null,group.curves,start,end);
    panel.append(el('h2',name),chart);
    return panel;
  }));
  const displayed = groups.flatMap(group => group.curves);
  table($('bars-table'),'Values for the current chart window',
    ['Time','Open','High','Low','Close',...displayed.map(curve => curve.label)],
    bars.map((bar,index)=>[bar.timestamp, ...[bar.open,bar.high,bar.low,bar.close].map(format),
      ...displayed.map(curve=>format(curve.values[start+index]))]).reverse());
}
function render(data) {
  result = data;
  end = result.bars.length;
  $('chart-title').textContent = chartNames[runKind];
  $('result-summary').textContent = result.bars.length + ' completed chart bars.';
  $('execution').hidden = !result.strategy;
  if (result.strategy) {
    const strategy = result.strategy, metrics = strategy.summary;
    const pending = metrics.unresolved_positions;
    $('strategy-summary').textContent = strategy.fills.length + ' fills · ' + metrics.trade_count +
      ' closed trades · Realized P&L ₹' + format(metrics.realized_pnl) +
      (pending?.length ? ' · Unresolved positions: ' + pending.length : Number.isFinite(pending) && pending ? ' · Unresolved positions: ' + pending : '');
    table($('fills-table'),'Simulated option fills (latest 500)',
      ['Time','Side','Right','Expiry','Strike','Premium','Quantity','Reason'],strategy.fills.slice(-500).reverse().map(fill =>
        [fill.timestamp,fill.side,fill.right,fill.expiry,fill.strike,format(fill.price),fill.quantity,fill.reason]));
    table($('trades-table'),'Closed option trades (latest 500)',
      ['Entry','Exit','Right','Expiry','Strike','Entry premium','Exit premium','Quantity','P&L (₹)'],strategy.trades.slice(-500).reverse().map(trade =>
        [trade.entry_time,trade.exit_time,trade.right,trade.expiry,trade.strike,format(trade.entry_price),format(trade.exit_price),trade.quantity,format(trade.pnl)]));
  }
  const warnings = [...(result.warnings || []),...(result.strategy?.warnings || [])];
  $('warning-box').hidden = !warnings.length;
  $('warnings').replaceChildren(...warnings.map(warning => el('li',warning)));
  renderWindow();
  $('results').hidden = false;
}

options($('source_timeframe'),frames.slice(0,-1),frameName);
options($('timeframe'),frames,frameName);
options($('indicator-choice'),Object.keys(ind),key=>ind[key][0]);
apply(defaults);
$('chart_type').addEventListener('change',toggle);
$('strategy').addEventListener('change',toggle);
$('add-indicator').onclick = () => {
  if ($('indicators').children.length >= 12) {
    $('status').textContent = 'A maximum of 12 indicators can be added.';
    return;
  }
  addIndicator({name:$('indicator-choice').value});
};
for (const id of ['csv','premium']) {
  $(id).addEventListener('change',async event => {
    const file = event.target.files[0];
    if (!file) return;
    let data='', name='';
    try {
      if (file.size > sizeLimit) throw new Error('File exceeds the 4 MiB request limit.');
      data = await file.text();
      name = file.name;
      $('status').textContent = '';
    } catch(error) { $('status').textContent = error.message; }
    if (id==='csv') { underlying=data; underlyingName=name; }
    else { premiums=data; premiumsName=name; }
    showSource();
  });
}
$('example').onclick = async () => {
  $('example').disabled = true;
  try {
    const [price,quotes] = await Promise.all([
      request('/api/advanced-charts/sample/underlying'),request('/api/advanced-charts/sample/premiums')
    ]);
    [underlying,premiums] = await Promise.all([price.text(),quotes.text()]);
    underlyingName='Synthetic NIFTY underlying';
    premiumsName='Synthetic option premiums';
    $('csv').value='';
    $('premium').value='';
    apply({...defaults,renko_options:true,weekly_expiries:['2026-01-06','2026-01-13'],indicators:[{name:'dema',params:{period:2}},{name:'williams_r',params:{period:2}}]});
    showSource();
    $('status').textContent='Synthetic example loaded. Select Run chart.';
  } catch(error) { $('status').textContent=error.message; }
  finally { $('example').disabled=false; }
};
$('save').onclick = () => {
  if (!$('settings').reportValidity()) return;
  const url=URL.createObjectURL(new Blob([JSON.stringify(collect(),null,2)],{type:'application/json'}));
  const anchor=el('a');
  anchor.href=url;
  anchor.download='quantora-advanced-charts.json';
  anchor.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
};
$('load').onclick = () => $('settings-file').click();
$('settings-file').onchange = async event => {
  const file=event.target.files[0];
  if (!file) return;
  try {
    if(file.size>128*1024) throw new Error('Settings file exceeds 128 KiB.');
    const config=JSON.parse(await file.text());
    if (!config || typeof config!=='object' || !Object.hasOwn(config,'chart_type')) throw new Error('Invalid Advanced Charts settings JSON.');
    apply(config);
    $('results').hidden=true;
    $('status').textContent='Settings imported. Run chart to apply them.';
  } catch(error) { $('status').textContent=error.message; }
  finally { event.target.value=''; }
};
$('older').onclick = () => { end=Math.max(count,end-count); renderWindow(); };
$('newer').onclick = () => { end=Math.min(result.bars.length,end+count); renderWindow(); };
$('settings').addEventListener('submit', async event => {
  event.preventDefault();
  const settings=collect();
  try {
    if (!underlying.trim()) throw new Error('Upload an underlying CSV or load the synthetic example.');
    if (settings.renko_options) {
      if (!premiums.trim()) throw new Error('The options strategy requires a separate option premiums CSV.');
      if (settings.chart_type!=='renko' || settings.timeframe!=='3m') throw new Error('Options replay requires Fixed Renko and a 3-minute chart.');
      if (!settings.enable_ce&&!settings.enable_pe) throw new Error('Enable CE, PE, or both for replay.');
    }
    const body=JSON.stringify({csv_text:underlying,settings,...(settings.renko_options?{premium_csv:premiums}:{})});
    if (new TextEncoder().encode(body).length>sizeLimit) throw new Error('Combined data and settings exceed the 4 MiB request limit.');
    $('run').disabled=true;
    $('results').hidden=true;
    $('status').textContent='Running…';
    const response=await request('/api/advanced-charts',{method:'POST',headers:{'Content-Type':'application/json'},body});
    runKind=settings.chart_type;
    render(await response.json());
    $('status').textContent='Chart complete.';
  } catch(error) { $('status').textContent=error.message; }
  finally { $('run').disabled=false; }
});
