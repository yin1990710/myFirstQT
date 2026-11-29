/* 统一 K 线浮层组件（以策略回测与分析-策略选股结果页为基准）
   依赖：echarts、/static/kline_chart.js（KlineChart.render）
   用法：
     KlineModal.open({ code, name, nav: { prevDisabled, nextDisabled, onPrev, onNext }, dataUrl });
     KlineModal.close();
     KlineModal.currentCode();
   nav 由页面按自身列表顺序计算；点上一只/下一只时回调页面重新 open。
   dataUrl：自定义 K 线数据接口（默认 /api/kline?code=xxx），ETF 场景传 /api/etf_kline?code=xxx。 */
(function () {
  'use strict';

  var MODAL_HTML =
    '<div class="kline-modal" id="klineModal">' +
    '  <div class="kline-modal-mask" data-close-kline></div>' +
    '  <button class="kline-nav kline-nav-prev" type="button" id="klinePrevBtn" title="上一只" aria-label="上一只"></button>' +
    '  <button class="kline-nav kline-nav-next" type="button" id="klineNextBtn" title="下一只" aria-label="下一只"></button>' +
    '  <div class="kline-modal-card">' +
    '    <div class="kline-modal-head">' +
    '      <span class="kline-modal-title" id="klineModalTitle">K线</span>' +
    '      <div class="kline-modal-actions">' +
    '        <button class="kline-modal-sr kline-idx-btn" type="button" data-index-overlay="kc50" title="叠加科创50 MA5">科创50MA5</button>' +
    '        <button class="kline-modal-sr kline-idx-btn" type="button" data-index-overlay="zzqz" title="叠加中证全指 MA5">中证全指MA5</button>' +
    '        <button class="kline-modal-sr kline-idx-btn" type="button" data-index-overlay="cyb" title="叠加创业板指数 MA5">创业板MA5</button>' +
    '        <button class="kline-modal-sr" type="button" id="addToPoolBtn" title="加入我的股票池">+我的股票池</button>' +
    '        <button class="kline-modal-sr" type="button" id="monitorAlertBtn" title="设置监控预警">+监控</button>' +
    '        <button class="kline-modal-sr" type="button" data-sr-add="res" title="新增压力线">+ 压力</button>' +
    '        <button class="kline-modal-sr" type="button" data-sr-add="sup" title="新增支撑线">+ 支撑</button>' +
    '        <button class="kline-modal-sr" type="button" data-trend-add="1" title="新增趋势线">+趋势</button>' +
    '        <button class="kline-modal-fs" type="button" title="全屏">⛶</button>' +
    '        <button class="kline-modal-close" type="button" data-close-kline title="关闭">×</button>' +
    '      </div>' +
    '    </div>' +
    '    <div class="kline-modal-body" id="klineModalBody"></div>' +
    '  </div>' +
    '</div>';

  var modal = null, body = null, titleEl = null, prevBtn = null, nextBtn = null, fsBtn = null;
  var state = { code: null, name: '', date: '', nav: null, srLoaded: false, dataUrl: '', stockActions: true };
  var bound = false;

  function q(sel) { return modal ? modal.querySelector(sel) : null; }

  function ensureDom() {
    if (modal) return;
    modal = document.getElementById('klineModal');
    if (!modal) {
      var wrap = document.createElement('div');
      wrap.innerHTML = MODAL_HTML;
      modal = wrap.firstElementChild;
      document.body.appendChild(modal);
    }
    body = document.getElementById('klineModalBody');
    titleEl = document.getElementById('klineModalTitle');
    prevBtn = document.getElementById('klinePrevBtn');
    nextBtn = document.getElementById('klineNextBtn');
    fsBtn = q('.kline-modal-fs');
    bind();
  }

  // 关闭浮层：把当前压力/支撑线保存到数据库（失败仅 console 警告）
  function saveSrLevels() {
    var chart = body && body._echart;
    var code = state.code;
    // srLoaded=false 说明数据库里的旧线没读到，此时保存会误清空，直接跳过
    if (!chart || !code || !state.srLoaded) return;
    try {
      var opt = chart.getOption();
      var data = (opt.series && opt.series[0] && opt.series[0].markLine &&
                  opt.series[0].markLine.data) || [];
      var resistance = [], support = [];
      data.forEach(function (d) {
        var v = d && d.yAxis;
        if (Array.isArray(v)) v = v[1];
        if (typeof v !== 'number' || !isFinite(v)) return;
        var color = (d.lineStyle && d.lineStyle.color) || '';
        if (color === '#e11d48') resistance.push(+v.toFixed(2));
        else if (color === '#2f81f7') support.push(+v.toFixed(2));
      });
      // 即使两条线都被删光也要保存空数组，否则下次打开被删的线会重新出现
      var trendLines = (typeof chart.__trendLines === 'function') ? chart.__trendLines() : [];
      fetch('/api/stock_sr_levels', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code, resistance: resistance, support: support,
                               trend_lines: trendLines })
      }).then(function (r) { if (!r.ok) console.warn('[sr-levels] 保存失败 HTTP ' + r.status); })
        .catch(function (err) { console.warn('[sr-levels] 保存失败', err); });
    } catch (err) {
      console.warn('[sr-levels] 保存失败', err);
    }
  }

  function applyNav(nav) {
    state.nav = nav || {};
    if (prevBtn) prevBtn.disabled = !!state.nav.prevDisabled;
    if (nextBtn) nextBtn.disabled = !!state.nav.nextDisabled;
  }

  function close() {
    if (!modal) return;
    saveSrLevels();
    var card = q('.kline-modal-card');
    if (card) card.classList.remove('is-full');
    if (fsBtn) { fsBtn.textContent = '⛶'; fsBtn.title = '全屏'; }
    if (prevBtn) prevBtn.style.display = '';
    if (nextBtn) nextBtn.style.display = '';
    exitFull();
    if (body) {
      if (body._echart) { try { body._echart.dispose(); } catch (e) {} body._echart = null; }
      if (body._resizeHandler) {
        window.removeEventListener('resize', body._resizeHandler);
        body._resizeHandler = null;
      }
      body.innerHTML = '';
    }
    modal.style.display = 'none';
    state.code = null;
    state.name = '';
    state.date = '';
    state.nav = null;
    state.srLoaded = false;
    state.dataUrl = '';
  }

  // ---- 叠加指数 MA5 ----
  var INDEX_DEFS = {
    kc50: { label: '科创50MA5', color: '#22d3ee' },
    zzqz: { label: '中证全指MA5', color: '#f472b6' },
    cyb: { label: '创业板MA5', color: '#a3e635' }
  };
  var activeIndexes = {};      // 当前开启的指数 key
  var indexCache = {};         // key -> {dates, ma5}
  function markIndexButtons() {
    if (!modal) return;
    modal.querySelectorAll('[data-index-overlay]').forEach(function (b) {
      b.classList.toggle('active', !!activeIndexes[b.getAttribute('data-index-overlay')]);
    });
  }
  async function applyIndex(key) {
    var def = INDEX_DEFS[key];
    var inst = body && body._echart;
    if (!def || !inst || !inst.__setIndexOverlay) return;
    var data = indexCache[key];
    if (!data) {
      try {
        var d = await fetch('/api/index_ma5?key=' + encodeURIComponent(key)).then(function (r) { return r.json(); });
        if (!d || !d.ok) return;
        data = d;
        indexCache[key] = data;
      } catch (e) { return; }
    }
    inst = body && body._echart;
    if (!inst || !activeIndexes[key]) return;
    inst.__setIndexOverlay(key, { label: def.label, color: def.color,
                                  dates: data.dates, ma5: data.ma5 });
  }
  function toggleIndex(key) {
    var inst = body && body._echart;
    if (!inst || !inst.__setIndexOverlay) return;
    if (activeIndexes[key]) {
      delete activeIndexes[key];
      inst.__setIndexOverlay(key, null);
    } else {
      activeIndexes[key] = true;
      applyIndex(key);
    }
    markIndexButtons();
  }
  function reapplyIndexes() {
    Object.keys(activeIndexes).forEach(function (k) { applyIndex(k); });
    markIndexButtons();
  }

  async function load(code, name) {
    try {
      var url = state.dataUrl || ('/api/kline?code=' + encodeURIComponent(code));
      var d = await fetch(url).then(function (r) { return r.json(); });
      if (state.code !== code) return;
      if (d.error) {
        body.innerHTML = '<div class="kline-loading">' + d.error + '</div>';
        return;
      }
      var klines = (d.klines || []).slice(-400);
      state.date = klines.length ? klines[klines.length - 1].date : '';
      // 优先读取数据库保存的压力/支撑位（读取成功才允许关闭时回写，避免误清空）
      var sr = null, srLoaded = false;
      try {
        var r = await fetch('/api/stock_sr_levels?code=' + encodeURIComponent(code));
        if (r.ok) { sr = await r.json(); srLoaded = true; }
      } catch (e) { srLoaded = false; }
      if (state.code !== code) return;
      state.srLoaded = srLoaded;
      var vols = (d.vols || []).slice(-400);
      var amounts = (d.amounts || []).slice(-400);
      if (!window.KlineChart) {
        body.innerHTML = '<div class="kline-loading">K线组件未加载</div>';
        return;
      }
      KlineChart.render(body, klines, vols, amounts, d.marks || [], code,
                        d.stock_name || name, sr, d.basic);
      reapplyIndexes();   // 恢复已开启的指数 MA5 叠加
      // 浮层已可见，延迟校正图表尺寸
      setTimeout(function () { if (body._echart) body._echart.resize(); }, 30);
    } catch (e) {
      if (state.code === code) body.innerHTML = '<div class="kline-loading">K线数据加载失败: ' + e + '</div>';
    }
  }

  // 非个股（如 ETF）场景隐藏股票专属操作：+我的股票池 / +监控 / 压力支撑趋势线
  function setStockActions(on) {
    if (!modal) return;
    ['addToPoolBtn', 'monitorAlertBtn'].forEach(function (id) {
      var b = document.getElementById(id);
      if (b) b.style.display = on ? '' : 'none';
    });
    modal.querySelectorAll('[data-sr-add], [data-trend-add]').forEach(function (b) {
      b.style.display = on ? '' : 'none';
    });
  }

  async function open(opts) {
    ensureDom();
    var code = (opts && opts.code) || '';
    if (!code) return;
    var name = opts.name || '';
    // 同一只股票且浮层已打开时不重复加载
    if (modal.style.display === 'flex' && state.code === code) {
      applyNav(opts.nav);
      return;
    }
    close();
    titleEl.textContent = (name ? name + ' ' : '') + code + ' 近400日K线';
    body.innerHTML = '<div class="kline-loading">加载K线数据中…</div>';
    modal.style.display = 'flex';
    state.code = code;
    state.name = name;
    state.date = '';
    state.dataUrl = (opts && opts.dataUrl) || '';
    state.stockActions = !(opts && opts.stockActions === false);
    setStockActions(state.stockActions);
    if (window.AddToPool) AddToPool.reset();
    applyNav(opts.nav);
    markIndexButtons();
    await load(code, name);
  }

  // ---- 全屏：整块图表区（含K线、压力/支撑线、趋势线及手柄）等比例缩放 ----
  var baseW = 0, baseH = 0;
  function applyScale() {
    var card = q('.kline-modal-card');
    if (!body || !card || !card.classList.contains('is-full')) return;
    var head = q('.kline-modal-head');
    var hh = head ? head.getBoundingClientRect().height : 0;
    var s = Math.min(window.innerWidth / baseW, (window.innerHeight - hh) / baseH);
    body.style.transform = 'scale(' + s + ')';
  }
  function enterFull(w, h) {
    baseW = w; baseH = h;
    body.style.width = baseW + 'px';
    body.style.height = baseH + 'px';
    body.style.flex = '0 0 auto';
    body.style.margin = 'auto';
    body.style.transformOrigin = 'center center';
    applyScale();
  }
  function exitFull() {
    if (!body) return;
    body.style.transform = '';
    body.style.width = '';
    body.style.height = '';
    body.style.flex = '';
    body.style.margin = '';
    body.style.transformOrigin = '';
  }
  function toggleFull() {
    var card = q('.kline-modal-card');
    if (!card || !body) return;
    var full = !card.classList.contains('is-full');
    if (full) {
      // 先按非全屏时的尺寸锁定基准，再进入全屏按比例放大
      var w = body.clientWidth || 1000;
      var h = body.clientHeight || 600;
      card.classList.add('is-full');
      fsBtn.textContent = '❐';
      fsBtn.title = '退出全屏';
      if (prevBtn) prevBtn.style.display = 'none';
      if (nextBtn) nextBtn.style.display = 'none';
      enterFull(w, h);
    } else {
      exitFull();
      card.classList.remove('is-full');
      fsBtn.textContent = '⛶';
      fsBtn.title = '全屏';
      if (prevBtn) prevBtn.style.display = '';
      if (nextBtn) nextBtn.style.display = '';
    }
  }

  function bind() {
    if (bound) return;
    bound = true;

    // 关闭：点遮罩 / 关闭按钮
    modal.addEventListener('click', function (e) {
      if (e.target.closest('[data-close-kline]')) { close(); return; }
      // 叠加指数 MA5 开关
      var idxBtn = e.target.closest('[data-index-overlay]');
      if (idxBtn) { toggleIndex(idxBtn.getAttribute('data-index-overlay')); return; }
      var chart = body && body._echart;
      // 顶部「+趋势」：进入趋势线绘制模式（点两次K线成线）
      if (e.target.closest('[data-trend-add]')) {
        if (chart && chart.__trendBegin) chart.__trendBegin();
        return;
      }
      // 顶部「+ 压力 / + 支撑」
      var addBtn = e.target.closest('[data-sr-add]');
      if (addBtn) {
        if (chart && chart.__srAdd) chart.__srAdd(addBtn.getAttribute('data-sr-add'));
      }
    });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });

    if (prevBtn) prevBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (state.nav && typeof state.nav.onPrev === 'function') state.nav.onPrev();
    });
    if (nextBtn) nextBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (state.nav && typeof state.nav.onNext === 'function') state.nav.onNext();
    });

    // 加入我的股票池
    var poolBtn = document.getElementById('addToPoolBtn');
    if (poolBtn) poolBtn.addEventListener('click', function () {
      if (!state.code || !window.AddToPool) return;
      AddToPool.add({ ts_code: state.code, stock_name: state.name,
                      trade_date: state.date, button: this });
    });
    // 监控预警
    var alertBtn = document.getElementById('monitorAlertBtn');
    if (alertBtn) alertBtn.addEventListener('click', function () {
      if (!state.code || !window.MonitorAlert) return;
      MonitorAlert.open({ ts_code: state.code, stock_name: state.name });
    });

    if (fsBtn) fsBtn.addEventListener('click', toggleFull);
    window.addEventListener('resize', function () {
      var card = q('.kline-modal-card');
      if (card && card.classList.contains('is-full')) applyScale();
    });
  }

  window.KlineModal = {
    open: open,
    close: close,
    currentCode: function () { return state.code; },
    isOpen: function () { return !!modal && modal.style.display === 'flex'; }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', ensureDom);
  } else {
    ensureDom();
  }
})();
