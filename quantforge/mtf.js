'use strict';

const byId = id => document.getElementById(id);
const frames = ['1m', '2m', '3m', '5m', '10m', '15m', '30m', '1h', '2h', '4h', '1d', '1w'];
const sourceFrames = frames.filter(frame => frame !== '1w');
const names = { supertrend: 'SuperTrend', sma: 'SMA', ema: 'EMA' };
const frameLabel = frame => ({ '1d': 'Daily', '1w': 'Weekly' }[frame] || frame);
const silver = {
  rules: ['5m', '10m', '15m', '30m', '1h'].map(timeframe => (
    { timeframe, indicator: 'supertrend', period: 10, multiplier: 3 }
  )),
  mode: 'majority', min_confirmations: 3, source_timeframe: '1m', lot_size: 1,
  lots: 1, session_open: '09:00', session_close: '23:30', timezone: 'Asia/Kolkata'
};
const fields = ['mode', 'min_confirmations', 'source_timeframe', 'lot_size', 'lots', 'session_open', 'session_close', 'timezone'];
const numeric = new Set(['min_confirmations', 'lot_size', 'lots']);
const maxBytes = 2 * 1024 * 1024;
let csvText = '';
let signals = [];

function node(tag, value) {
  const el = document.createElement(tag);
  if (value !== undefined) el.textContent = value;
  return el;
}

function populate(select, values, label = value => value) {
  select.replaceChildren(...values.map(value => new Option(label(value), value)));
}

function numberInput(value, min, step) {
  const input = node('input');
  Object.assign(input, { type: 'number', required: true, min, step, value });
  return input;
}

function addRule(rule = { timeframe: '5m', indicator: 'supertrend', period: 10, multiplier: 3 }) {
  const row = node('fieldset');
  row.className = 'mtf-rule';
  const legend = node('legend');
  const group = node('div');
  group.className = 'fields';
  const frame = node('select');
  populate(frame, frames, frameLabel);
  frame.value = rule.timeframe;
  frame.dataset.key = 'timeframe';
  const indicator = node('select');
  populate(indicator, Object.keys(names), key => names[key]);
  indicator.value = rule.indicator;
  indicator.dataset.key = 'indicator';
  const period = numberInput(rule.period, '1', '1');
  period.dataset.key = 'period';
  const multiplier = numberInput(rule.multiplier ?? 3, '0.000001', 'any');
  multiplier.dataset.key = 'multiplier';
  [['Timeframe', frame], ['Indicator', indicator], ['Period', period], ['Multiplier', multiplier]].forEach(([name, input]) => {
    const label = node('label', name);
    label.append(input);
    group.append(label);
  });
  const toggleMultiplier = () => {
    multiplier.disabled = indicator.value !== 'supertrend';
    multiplier.parentElement.hidden = multiplier.disabled;
  };
  indicator.addEventListener('change', toggleMultiplier);
  const remove = node('button', 'Remove rule');
  remove.type = 'button';
  remove.className = 'secondary';
  remove.addEventListener('click', () => {
    const next = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    updateRuleControls();
    next?.querySelector('select').focus();
  });
  row.append(legend, group, remove);
  byId('rules').append(row);
  toggleMultiplier();
  updateRuleControls();
  return frame;
}

function updateRuleControls() {
  const rows = [...byId('rules').children];
  rows.forEach((row, i) => {
    row.firstElementChild.textContent = 'Rule ' + (i + 1);
    row.lastElementChild.disabled = rows.length <= 1;
    row.lastElementChild.setAttribute('aria-label', 'Remove rule ' + (i + 1));
  });
  byId('min_confirmations').max = rows.length;
  byId('add').disabled = rows.length >= 32;
  byId('threshold').hidden = byId('mode').value !== 'majority';
  byId('min_confirmations').disabled = byId('threshold').hidden;
}

function collectSettings() {
  const settings = Object.fromEntries(fields.map(key => [key, numeric.has(key) ? byId(key).valueAsNumber : byId(key).value]));
  if (settings.mode !== 'majority') delete settings.min_confirmations;
  settings.rules = [...byId('rules').querySelectorAll('.mtf-rule')].map(row =>
    Object.fromEntries([...row.querySelectorAll('[data-key]:not(:disabled)')].map(input => (
      [input.dataset.key, input.type === 'number' ? input.valueAsNumber : input.value]
    )))
  );
  return settings;
}

function applySettings(settings) {
  const validInt = value => Number.isSafeInteger(value) && value >= 1;
  if (!settings || !Array.isArray(settings.rules) || !settings.rules.length || settings.rules.length > 32 ||
      !settings.rules.every(rule => rule && frames.includes(rule.timeframe) &&
        Object.hasOwn(names, rule.indicator) && validInt(rule.period) &&
        (rule.indicator !== 'supertrend' || (Number.isFinite(rule.multiplier) && rule.multiplier > 0))) ||
      !['majority', 'and', 'or'].includes(settings.mode) ||
      !sourceFrames.includes(settings.source_timeframe) ||
      !validInt(settings.lots) || !validInt(settings.lot_size) ||
      (settings.mode === 'majority' && (!validInt(settings.min_confirmations) || settings.min_confirmations > settings.rules.length)) ||
      typeof settings.timezone !== 'string' || !settings.timezone.trim() ||
      ![settings.session_open, settings.session_close].every(value => typeof value === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(value))) {
    throw new Error('Invalid settings JSON. Use a Quantora Multi-Timeframe settings export.');
  }
  fields.forEach(key => { byId(key).value = settings[key] ?? (key === 'min_confirmations' ? 1 : silver[key]); });
  byId('rules').replaceChildren();
  settings.rules.forEach(addRule);
  updateRuleControls();
}

const plain = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 4 });
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });
const format = (value, formatter = plain) => Number.isFinite(value) ? formatter.format(value) : '—';
const voteLabel = direction => ({ long: 'Buy', short: 'Sell', neutral: 'Neutral', buy: 'Buy', sell: 'Sell' }[direction] || 'Neutral');

function table(id, rows) {
  byId(id).replaceChildren(...rows.map(values => {
    const tr = node('tr');
    tr.append(...values.map(value => node('td', value ?? '—')));
    return tr;
  }));
}

function renderSignal() {
  const signal = signals[Number(byId('signal').value)];
  byId('signal-summary').textContent = signal
    ? voteLabel(signal.direction) + ' · Buy: ' + signal.buy_votes + ' · Sell: ' + signal.sell_votes +
      ' · Neutral: ' + signal.votes.filter(vote => voteLabel(vote.direction) === 'Neutral').length
    : 'No decisions available.';
  table('votes', signal ? signal.votes.map(vote => (
    [frameLabel(vote.timeframe), names[vote.indicator] || vote.indicator, voteLabel(vote.direction)]
  )) : []);
}

function render(result) {
  const summary = result.summary;
  const cards = [
    ['Realized P&L', format(summary.realized_pnl, money)],
    ['Unrealized P&L', format(summary.unrealized_pnl, money)],
    ['Total P&L', format(summary.total_pnl, money)],
    ['Maximum drawdown', format(summary.max_drawdown, money)],
    ['Closed trades', format(summary.trade_count)],
    ['Current position', summary.position ?? '—']
  ];
  byId('metrics').replaceChildren(...cards.map(([label, value]) => {
    const card = node('div');
    card.append(node('dt', label), node('dd', value));
    return card;
  }));
  byId('warnings').replaceChildren(...(result.warnings || []).map(warning => node('li', warning)));
  signals = [...result.signals].reverse();
  populate(byId('signal'), signals.map((_, index) => index), index => signals[index].timestamp);
  byId('signal').disabled = !signals.length;
  renderSignal();
  const limit = 500;
  byId('fill-count').textContent = result.fills.length + ' fills' + (result.fills.length > limit ? ' · latest 500 shown' : '');
  table('fills', result.fills.slice(-limit).reverse().map(fill =>
    [fill.timestamp, fill.side, format(fill.price), fill.quantity, fill.reason]
  ));
  byId('trade-count').textContent = result.trades.length + ' closed trades' + (result.trades.length > limit ? ' · latest 500 shown' : '');
  table('trades', result.trades.slice(-limit).reverse().map(trade =>
    [trade.entry_time, trade.exit_time, trade.direction, format(trade.entry_price), format(trade.exit_price), trade.quantity, format(trade.pnl, money)]
  ));
  byId('results').hidden = false;
}

function sourceLoaded(text, label) {
  csvText = text;
  byId('source').textContent = label;
  byId('results').hidden = true;
}

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let message = 'Request failed (' + response.status + ').';
    try {
      const result = await response.json();
      if (typeof result.error === 'string') message = result.error;
    } catch {}
    throw new Error(message);
  }
  return response;
}

populate(byId('source_timeframe'), sourceFrames, frameLabel);
applySettings(silver);
byId('preset').addEventListener('click', () => {
  applySettings(silver);
  byId('status').textContent = 'Silver MCX settings applied. Price data was not changed.';
});
byId('add').addEventListener('click', () => addRule().focus());
byId('mode').addEventListener('change', updateRuleControls);
byId('signal').addEventListener('change', renderSignal);
byId('csv').addEventListener('change', async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > maxBytes) throw new Error('CSV exceeds the 2 MiB upload limit.');
    sourceLoaded(await file.text(), file.name);
    byId('status').textContent = '';
  } catch (error) {
    sourceLoaded('', 'No data loaded');
    byId('status').textContent = error.message;
  }
});
byId('sample').addEventListener('click', async () => {
  const button = byId('sample');
  button.disabled = true;
  try {
    const response = await request('/api/multi-timeframe/sample');
    byId('csv').value = '';
    sourceLoaded(await response.text(), 'Synthetic Silver MCX sample (not market data)');
    byId('status').textContent = '';
  } catch (error) { byId('status').textContent = error.message; }
  finally { button.disabled = false; }
});
byId('save').addEventListener('click', () => {
  if (!byId('settings').reportValidity()) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(collectSettings(), null, 2)], { type: 'application/json' }));
  const anchor = node('a');
  anchor.href = url;
  anchor.download = 'quantora-multi-timeframe.json';
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
byId('open-settings').addEventListener('click', () => byId('load').click());
byId('load').addEventListener('change', async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 128 * 1024) throw new Error('Settings file exceeds 128 KiB.');
    applySettings(JSON.parse(await file.text()));
    byId('status').textContent = 'Settings imported. Run the backtest to apply them.';
  } catch (error) { byId('status').textContent = error.message; }
  finally { event.target.value = ''; }
});
byId('settings').addEventListener('submit', async event => {
  event.preventDefault();
  if (!csvText.trim()) {
    byId('status').textContent = 'Upload a CSV or load the synthetic sample first.';
    return;
  }
  byId('run').disabled = true;
  byId('results').hidden = true;
  byId('status').textContent = 'Running…';
  try {
    const body = JSON.stringify({ csv_text: csvText, settings: collectSettings() });
    if (new TextEncoder().encode(body).length > maxBytes) {
      throw new Error('CSV and settings exceed the 2 MiB request limit. Use a smaller file.');
    }
    const response = await request('/api/multi-timeframe', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body
    });
    render(await response.json());
    byId('status').textContent = 'Backtest complete.';
  } catch (error) { byId('status').textContent = error.message; }
  finally { byId('run').disabled = false; }
});
