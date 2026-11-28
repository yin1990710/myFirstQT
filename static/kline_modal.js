/* 统一 K 线浮层组件（以策略回测与分析-策略选股结果页为基准）
   依赖：echarts、/static/kline_chart.js（KlineChart.render）
   用法：
     KlineModal.open({ code, name, nav: { prevDisabled, nextDisabled, onPrev, onNext } });
     KlineModal.close();
     KlineModal.currentCode();
   nav 由页面按自身列表顺序计算；点上一只/下一只时回调页面重新 open。 */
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
    '        <button class="kline-modal-sr" type="button" id="addToPoolBtn" title="加入我的股票池">+我的股票池</button>' +
    '        <button class="kline-modal-sr" type="button" id="monitorAlertBtn" title="设置监控预警">+监控</button>' +
    '        <button class="kline-modal-sr" type="button" data-sr-add="res" title="新增压力线">+ 压力</button>' +
    '        <button class="kline-modal-sr" type="button" data-sr-add="sup" title="新增支撑线">+ 支撑</button>' +
    '        <button class="kline-modal-fs" type="button" title="全屏">⛶</button>' +
    '        <button class="kline-modal-close" type="button" data-close-kline title="关闭">×</button>' +
    '      </div>' +
    '    </div>' +
    '    <div class="kline-modal-body" id="klineModalBody"></div>' +
    '  </div>' +
    '</div>';

  var modal = null, body = null, titleEl = null, prevBtn = null, nextBtn = null, fsBtn = null;
  var state = { code: null, name: '', date: '', nav: null, srLoaded: false };
  var fullBox = null, baseW = 0, baseH = 0;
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
      fetch('/api/stock_sr_levels', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code, resistance: resistance, support: support })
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
  }

  async function load(code, name) {
    try {
      var d = await fetch('/api/kline?code=' + encodeURIComponent(code)).then(function (r) { return r.json(); });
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
      // 浮层已可见，延迟校正图表尺寸
      setTimeout(function () { if (body._echart) body._echart.resize(); }, 30);
    } catch (e) {
      if (state.code === code) body.innerHTML = '<div class="kline-loading">K线数据加载失败: ' + e + '</div>';
    }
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
    if (window.AddToPool) AddToPool.reset();
    applyNav(opts.nav);
    await load(code, name);
  }

  // ---- 全屏：整张图等比例缩放（不是拉伸重排） ----
  function applyScale() {
    var card = q('.kline-modal-card');
    if (!fullBox || !card || !card.classList.contains('is-full')) return;
    var head = q('.kline-modal-head');
    var hh = head ? head.getBoundingClientRect().height : 0;
    var s = Math.min(window.innerWidth / baseW, (window.innerHeight - hh) / baseH);
    fullBox.style.transform = 'scale(' + s + ')';
  }
  function enterFull() {
    fullBox = body.firstElementChild;
    if (!fullBox) return;
    baseW = fullBox.clientWidth || body.clientWidth || 1000;
    baseH = fullBox.clientHeight || body.clientHeight || 600;
    fullBox.style.width = baseW + 'px';
    fullBox.style.height = baseH + 'px';
    fullBox.style.flex = '0 0 auto';
    fullBox.style.transformOrigin = 'center center';
    body.style.display = 'flex';
    body.style.alignItems = 'center';
    body.style.justifyContent = 'center';
    applyScale();
  }
  function exitFull() {
    if (fullBox) {
      fullBox.style.transform = '';
      fullBox.style.width = '';
      fullBox.style.height = '';
      fullBox.style.flex = '';
      fullBox.style.transformOrigin = '';
    }
    fullBox = null;
    if (body) {
      body.style.display = '';
      body.style.alignItems = '';
      body.style.justifyContent = '';
    }
  }
  function resizeCharts() {
    if (!body) return;
    body.querySelectorAll('div').forEach(function (d) {
      var inst = (window.echarts && echarts.getInstanceByDom) ? echarts.getInstanceByDom(d) : null;
      if (inst) inst.resize();
    });
  }
  function toggleFull() {
    var card = q('.kline-modal-card');
    if (!card) return;
    var full = card.classList.toggle('is-full');
    fsBtn.textContent = full ? '❐' : '⛶';
    fsBtn.title = full ? '退出全屏' : '全屏';
    // 全屏时卡片铺满视口，左右切换按钮隐藏
    if (prevBtn) prevBtn.style.display = full ? 'none' : '';
    if (nextBtn) nextBtn.style.display = full ? 'none' : '';
    if (full) enterFull(); else exitFull();
    setTimeout(resizeCharts, 60);
    setTimeout(resizeCharts, 320);
  }

  function bind() {
    if (bound) return;
    bound = true;

    // 关闭：点遮罩 / 关闭按钮
    modal.addEventListener('click', function (e) {
      if (e.target.closest('[data-close-kline]')) { close(); return; }
      // 顶部「+ 压力 / + 支撑」
      var addBtn = e.target.closest('[data-sr-add]');
      if (addBtn) {
        var chart = body && body._echart;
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
