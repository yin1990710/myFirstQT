/* 统一 K 线渲染组件（与策略回测与分析-策略选股结果页保持一致）
   用法：KlineChart.render(container, klines, vols, amounts, marks, code, stockName, srLevels, basic) */
(function () {
function setupDraggableMarkLines(chart, seriesIdx) {
  if (!chart) return;
  var RES = '#e11d48', SUP = '#2f81f7';
  var BAND = 28;              // 抓取带高度（像素）
  var dom = chart.getDom();
  var layer = null, items = [], drag = null;

  function axis() { return chart.getModel().getComponent('yAxis', 0).axis; }
  function gridRect() {
    var g = chart.getModel().getComponent('grid', 0);
    return (g && g.coordinateSystem && g.coordinateSystem.getRect) ? g.coordinateSystem.getRect() : null;
  }
  function markData() {
    var s = chart.getOption().series[seriesIdx || 0];
    return (s && s.markLine && s.markLine.data) ? s.markLine.data : null;
  }
  function kindOf(d) {
    var c = (d.lineStyle && d.lineStyle.color) || '';
    return c === RES ? 'res' : (c === SUP ? 'sup' : null);
  }
  function _num(x) {
    if (Object.prototype.toString.call(x) === '[object Array]') x = x[1];
    return (typeof x === 'number' && isFinite(x)) ? x : null;
  }
  // 值 → 屏幕像素（与 markLine 实际渲染位置一致）
  function yOfValue(v) { return _num(chart.convertToPixel({ yAxisIndex: 0 }, v)); }
  // 屏幕像素 → 值
  function pxToVal(py) { return _num(chart.convertFromPixel({ yAxisIndex: 0 }, py)); }
  function applyValue(dataIdx, kind, v) {
    var data = markData();
    if (!data || !data[dataIdx]) return;
    var d = data[dataIdx];
    d.yAxis = +Number(v).toFixed(2);
    d.label = {
      formatter: (kind === 'res' ? '压力 ' : '支撑 ') + d.yAxis.toFixed(2),
      color: kind === 'res' ? RES : SUP, fontSize: 9,
      position: kind === 'res' ? 'insideEndTop' : 'insideEndBottom'
    };
    chart.setOption({ series: [{ markLine: { symbol: ['none', 'none'], data: data } }] });
  }
  function setWidth(dataIdx, w) {
    var data = markData();
    if (!data || !data[dataIdx]) return;
    data[dataIdx].lineStyle = data[dataIdx].lineStyle || {};
    data[dataIdx].lineStyle.width = w;
    chart.setOption({ series: [{ markLine: { symbol: ['none', 'none'], data: data } }] });
  }

  function build() {
    if (chart.isDisposed && chart.isDisposed()) return;   // 浮层关闭后图表已销毁
    dom.style.position = 'relative';
    if (!layer) {
      layer = document.createElement('div');
      layer.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%;z-index:9;pointer-events:none;';
      dom.appendChild(layer);
    }
    layer.innerHTML = '';
    items = [];
    var g = gridRect(), a = axis(), data = markData();
    if (!g || !a || !data) return;
    for (var i = 0; i < data.length; i++) {
      var d = data[i], kind = kindOf(d);
      if (d.yAxis == null || !kind) continue;
      var py = yOfValue(d.yAxis);
      if (typeof py !== 'number' || !isFinite(py)) continue;
      var el = document.createElement('div');
      el.style.cssText = 'position:absolute;left:' + g.x + 'px;top:' + (py - BAND / 2) + 'px;width:' + g.width +
                         'px;height:' + BAND + 'px;cursor:ns-resize;pointer-events:auto;';
      el._sr = { dataIdx: i, kind: kind };
      // 右键呼出「删除这条线」菜单
      (function (idx) {
        el.addEventListener('contextmenu', function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          showLineMenu(ev, idx);
        });
      })(i);
      el.addEventListener('pointerdown', onDown);
      el.addEventListener('pointerenter', function () { setWidth(this._sr.dataIdx, 3); });
      el.addEventListener('pointerleave', function () { if (!drag) setWidth(this._sr.dataIdx, 1.6); });
      layer.appendChild(el);
      items.push({ el: el, dataIdx: i, kind: kind });
    }
    console.log('[sr-drag] 覆盖层=' + items.length);
  }

  // 找到离鼠标最近的那条线（用于窗口捕获兜底）
  function nearest(py) {
    var a = axis(), data = markData();
    if (!a || !data) return null;
    var best = null, bestDist = Infinity;
    for (var i = 0; i < data.length; i++) {
      var d = data[i], kind = kindOf(d);
      if (d.yAxis == null || !kind) continue;
      var y = yOfValue(d.yAxis);
      if (typeof y !== 'number' || !isFinite(y)) continue;
      var dist = Math.abs(py - y);
      if (dist <= BAND / 2 + 8 && dist < bestDist) { bestDist = dist; best = { dataIdx: i, kind: kind }; }
    }
    return best;
  }

  function startDrag(it) {
    drag = { dataIdx: it.dataIdx, kind: it.kind, el: null };
    for (var k = 0; k < items.length; k++) {
      if (items[k].dataIdx === it.dataIdx) drag.el = items[k].el;
    }
    console.log('[sr-drag] 开始拖拽 idx=' + it.dataIdx);
  }

  function onDown(ev) {
    ev.preventDefault();
    ev.stopPropagation();
    var it = ev.currentTarget._sr;
    if (!it) return;
    startDrag(it);
  }

  function onMove(ev) {
    if (!drag) return;
    if (chart.isDisposed && chart.isDisposed()) { drag = null; return; }
    var r = dom.getBoundingClientRect();
    var __k = r.width ? (r.width / (dom.clientWidth || r.width)) : 1;   // 全屏缩放补偿
    var py = (ev.clientY - r.top) / __k;
    var v = pxToVal(py);
    if (v == null) return;
    if (drag.el) drag.el.style.top = (py - BAND / 2) + 'px';
    applyValue(drag.dataIdx, drag.kind, v);
    ev.preventDefault();
  }
  function onUp() {
    if (!drag) return;
    var idx = drag.dataIdx;
    drag = null;
    setWidth(idx, 1.6);
    build();
  }

  // 新增一条压力/支撑线（默认放在最近收盘价上下 5%）
  function addLine(kind) {
    var data = markData();
    if (!data) return;
    var opt = chart.getOption();
    var kd = (opt.series && opt.series[seriesIdx || 0] && opt.series[seriesIdx || 0].data) || [];
    var last = kd.length ? kd[kd.length - 1] : null;
    var base = Array.isArray(last) ? Number(last[1]) : NaN;
    if (!isFinite(base)) {
      for (var k = 0; k < data.length; k++) {
        if (typeof data[k].yAxis === 'number' && isFinite(data[k].yAxis)) { base = data[k].yAxis; break; }
      }
    }
    if (!isFinite(base)) return;
    var v = +(kind === 'res' ? base * 1.05 : base * 0.95).toFixed(2);
    // 避免与已有线完全重合：重合时沿外侧按 0.6% 递移（否则视觉上像“无响应”，右键也只能删到最上面一条）
    var used = {};
    data.forEach(function (x) { if (typeof x.yAxis === 'number' && isFinite(x.yAxis)) used[x.yAxis.toFixed(2)] = 1; });
    var stepDir = (kind === 'res' ? 0.006 : -0.006), tries = 0;
    while (used[v.toFixed(2)] && tries < 12) { v = +(v * (1 + stepDir)).toFixed(2); tries++; }
    data.push({
      yAxis: v, symbol: 'none', silent: true,
      lineStyle: { color: kind === 'res' ? RES : SUP, type: 'solid', width: 1.6 },
      label: { formatter: (kind === 'res' ? '压力 ' : '支撑 ') + v.toFixed(2),
               color: kind === 'res' ? RES : SUP, fontSize: 9,
               position: kind === 'res' ? 'insideEndTop' : 'insideEndBottom' }
    });
    applyMarkData(data);
    build();
  }

  // 删除指定索引的线（先清空再写入，避免 ECharts 按索引合并导致线残留）
  function removeLine(idx) {
    var data = markData();
    if (!data || !data[idx]) return;
    data.splice(idx, 1);
    applyMarkData(data);
    build();
  }
  // 用 replaceMerge 整体替换 series，确保被删的线彻底从图中移除
  // （ECharts 默认按索引合并 markLine.data，删掉末尾项会残留图元）
  function applyMarkData(data) {
    var opt = chart.getOption();
    var idx0 = seriesIdx || 0;
    var series = (opt.series || []).map(function (s, i) {
      if (i !== idx0) return s;
      var c = {};
      for (var k in s) { if (Object.prototype.hasOwnProperty.call(s, k)) c[k] = s[k]; }
      c.markLine = { symbol: ['none', 'none'], data: data };
      return c;
    });
    chart.setOption({ series: series }, { replaceMerge: ['series'] });
  }

  chart.__srAdd = addLine;
  chart.__srRemove = removeLine;

  // 右键菜单（删除当前线）
  var lineMenu = null;
  function hideLineMenu() {
    if (lineMenu && lineMenu.parentNode) lineMenu.parentNode.removeChild(lineMenu);
    lineMenu = null;
  }
  function showLineMenu(ev, idx) {
    hideLineMenu();
    lineMenu = document.createElement('div');
    lineMenu.style.cssText = 'position:fixed;z-index:3000;background:#1b2430;border:1px solid #2f3a48;' +
                             'border-radius:6px;padding:4px 0;box-shadow:0 6px 18px rgba(0,0,0,.55);' +
                             'font-size:12px;color:#e6e9ef;';
    lineMenu.style.left = ev.clientX + 'px';
    lineMenu.style.top = ev.clientY + 'px';
    var item = document.createElement('div');
    item.textContent = '删除这条线';
    item.style.cssText = 'padding:6px 16px;cursor:pointer;white-space:nowrap;';
    item.addEventListener('mouseenter', function () { item.style.background = '#243141'; });
    item.addEventListener('mouseleave', function () { item.style.background = ''; });
    // 用 pointerdown 触发删除：click 可能因菜单被移除而丢失
    item.addEventListener('pointerdown', function (e2) {
      e2.stopPropagation(); e2.preventDefault();
      hideLineMenu();
      removeLine(idx);
    });
    lineMenu.appendChild(item);
    document.body.appendChild(lineMenu);
    // 点菜单以外的地方才关闭（延迟注册，避免被本次右键立即关掉）
    setTimeout(function () {
      document.addEventListener('pointerdown', function onDoc(ev) {
        if (lineMenu && lineMenu.contains(ev.target)) return;   // 点菜单本身不关
        hideLineMenu();
        document.removeEventListener('pointerdown', onDoc, true);
      }, true);
    }, 0);
  }

  hideLineMenu();
  chart.__srHideMenu = hideLineMenu;

  // 兜底：window 捕获阶段监听按下，元素级 stopPropagation 也挡不住
  window.addEventListener('pointerdown', function (ev) {
    if (chart.isDisposed && chart.isDisposed()) return;   // 浮层关闭后图表已销毁
    if (!ev.target || !dom.contains(ev.target)) return;   // 只处理本图表内的事件
    var r = dom.getBoundingClientRect();
    var __k = r.width ? (r.width / (dom.clientWidth || r.width)) : 1;   // 全屏缩放补偿
    var py = (ev.clientY - r.top) / __k;
    var hit = nearest(py);
    console.log('[sr-drag] 指针按下 target=' + ev.target.tagName + ' py=' + py.toFixed(1) +
                ' hit=' + (hit ? hit.dataIdx : 'null') + ' dragNow=' + (!!drag));
    if (drag || ev.button !== 0 || !hit) return;
    startDrag(hit);
    ev.preventDefault();
    ev.stopPropagation();
  }, true);
  window.addEventListener('pointermove', onMove, true);
  window.addEventListener('pointerup', onUp, true);
  window.addEventListener('pointercancel', onUp, true);

  build();
  console.log('[sr-drag] 就绪：覆盖层 + window捕获兜底');
  chart.on('dataZoom', function () { setTimeout(build, 0); });
  window.addEventListener('resize', function () { setTimeout(build, 60); });
}

function renderInlineChart(container, klines, vols, amounts, marks, code, stockName, srLevels, basic) {
  container.innerHTML = '';
  const chart = echarts.init(container, 'dark');
  const rows = klines.map((k, i) => ({
    ...k, vol: vols[i],
    amount: amounts ? amounts[i] : null,   // 千元
  }));
  const dates = rows.map(k => k.date);
  const candle = rows.map(k => k.ohlc);
  // MA5 / MA30：收盘价简单移动平均（不足周期前置 null）
  function calcMA(period) {
    return candle.map((k, i) => {
      if (i < period - 1) return null;
      let sum = 0;
      for (let j = 0; j < period; j++) {
        const cj = candle[i - j];
        if (!cj || cj[1] == null) return null;
        sum += cj[1];
      }
      return +(sum / period).toFixed(3);
    });
  }
  const ma5 = calcMA(5), ma30 = calcMA(30);
  // 只保留 120 日窗口内的策略选中标记
  const startDate = dates.length ? dates[0] : null;
  const winMarks = startDate ? marks.filter(m => m.date >= startDate) : marks;
  const markMap = {};
  winMarks.forEach(m => { markMap[m.date] = m.strategy; });
  const amountBars = rows.map(k => {
    const up = k.ohlc[1] >= k.ohlc[0];
    return { value: k.amount, itemStyle: { color: up ? '#d93025' : '#0f9d58' } };
  });

  // 400日最高/最低点标注：向左箭头 + 交易日与价格
  const extremeMarks = (function () {
    let hi = -1, lo = -1;
    rows.forEach(function (k, i) {
      const h = k.ohlc && k.ohlc[3], l = k.ohlc && k.ohlc[2];
      if (h == null || l == null) return;
      if (hi < 0 || h > rows[hi].ohlc[3]) hi = i;
      if (lo < 0 || l < rows[lo].ohlc[2]) lo = i;
    });
    const mk = function (idx, price, dy) {
      const nearRight = idx >= dates.length - 8;   // 靠近右边界时标注放左侧，避免超出画布
      return {
        coord: [dates[idx], price],
        symbol: 'arrow', symbolSize: 8,
        symbolRotate: nearRight ? 90 : 270,
        symbolOffset: [nearRight ? -10 : 10, dy],
        itemStyle: { color: '#cfd8e3' },
        label: { show: true, position: nearRight ? 'left' : 'right', color: '#cfd8e3',
                 fontSize: 10, formatter: dates[idx] + '  ' + price.toFixed(2) }
      };
    };
    const out = [];
    if (hi >= 0) out.push(mk(hi, rows[hi].ohlc[3], -4));
    if (lo >= 0) out.push(mk(lo, rows[lo].ohlc[2], 4));
    return out;
  })();

  // 左上角基础指标：总市值 / TTM PE（stock_daily_basic_info_t）
  const basicTxt = (function () {
    const b = basic || {};
    const mv = (b.total_mv_yi != null) ? Number(b.total_mv_yi).toFixed(2) + '亿元' : '—';
    const pe = (b.pe_ttm != null && isFinite(b.pe_ttm)) ? Number(b.pe_ttm).toFixed(2) : '—';
    return '总市值 ' + mv + '　TTM PE ' + pe;
  })();

  // 左上角标题行：股票名称/代码/区间 + 总市值 + TTM PE + MA5 + MA30 平铺
  let maIdx = ma5.length - 1;
  const maValText = (arr) => {
    const v = (maIdx >= 0 && maIdx < arr.length) ? arr[maIdx] : null;
    if (v == null) return '—';
    const prev = maIdx > 0 ? arr[maIdx - 1] : null;
    const arrow = prev == null ? '' : (v > prev ? ' ↑' : (v < prev ? ' ↓' : ''));
    return v.toFixed(2) + arrow;
  };
  const titleText = () => (stockName || '') + ' ' + code + ' 近' + klines.length + '日K线　　' + basicTxt +
                          '　　{ma5|MA5: ' + maValText(ma5) + '}　　{ma30|MA30: ' + maValText(ma30) + '}';

  chart.setOption({
    animation: false,
    backgroundColor: '#000',
    title: { text: titleText(), left: 10, top: 4,
             textStyle: { fontSize: 12, color: '#9aa4b2',
                          rich: { ma5: { color: '#ffffff', fontSize: 12 },
                                  ma30: { color: '#f5c542', fontSize: 12 } } } },
    grid: [
      { left: 62, right: 24, top: 36, height: '55%' },
      { left: 62, right: 24, top: '72%', height: '16%' }
    ],
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'cross' },
      formatter: params => {
        if (!params || !params.length) return '';
        const date = params[0].axisValue;
        const k = rows.find(x => x.date === date);
        if (!k) return date;
        const [o, c, lo, hi] = k.ohlc;
        const pct = k.pct_chg;
        const pctColor = pct == null ? '#888' : (pct > 0 ? '#d93025' : (pct < 0 ? '#0f9d58' : '#888'));
        const pctTxt = pct == null ? '—' : (pct > 0 ? '+' : '') + pct.toFixed(2) + '%';
        const amtYi = (k.amount == null) ? null : (k.amount / 100000);   // 千元 → 亿元
        const amtTxt = (amtYi == null) ? '—' : amtYi.toFixed(2) + ' 亿';
        let html = `<b>${date}</b><br/>开 ${o}　收 ${c}<br/>低 ${lo}　高 ${hi}`
                 + `<br/>涨跌 <span style="color:${pctColor}">${pctTxt}</span>`
                 + `<br/>成交额 ${amtTxt}`;
        if (markMap[date]) html += `<br/><span style="color:#f5a623">★ 策略选中: ${markMap[date]}</span>`;
        return html;
      }
    },
    xAxis: [
      { type: 'category', data: dates, gridIndex: 0, boundaryGap: true,
        axisLine: { onZero: false }, splitLine: { show: false }, axisLabel: { show: false } },
      { type: 'category', data: dates, gridIndex: 1, boundaryGap: true,
        axisLabel: { fontSize: 10 } }
    ],
    yAxis: [
      { scale: true, gridIndex: 0 },
      { scale: true, gridIndex: 1, splitNumber: 2,
        axisLabel: { formatter: v => (v / 100000).toFixed(1) + '亿' } }
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1], start: 0, end: 100 },
      { type: 'slider', xAxisIndex: [0, 1], top: '90%', height: 14, start: 0, end: 100 }
    ],
    series: [
      {
        name: '日K', type: 'candlestick', data: candle, xAxisIndex: 0, yAxisIndex: 0,
        itemStyle: { color: '#d93025', color0: '#0f9d58',
                     borderColor: '#d93025', borderColor0: '#0f9d58' },
        markPoint: {
          symbol: 'triangle', symbolSize: 12, symbolRotate: 180, symbolOffset: [0, -34],
          itemStyle: { color: '#f5a623' },
          label: { show: true, position: 'top', color: '#f5a623', fontSize: 9, formatter: '{b}' },
          silent: true,
          data: winMarks.map(function (m) {
            var i = rows.findIndex(function (r) { return r.date === m.date; });
            return (i >= 0 && candle[i]) ? { coord: [m.date, candle[i][3]], name: m.strategy } : null;
          }).filter(Boolean).concat(extremeMarks)
        },
        markLine: (function() {
          // 优先使用数据库保存的压力/支撑位，两者均为空才回退计算
          const dbRes = (srLevels && Array.isArray(srLevels.resistance)) ? srLevels.resistance : [];
          const dbSup = (srLevels && Array.isArray(srLevels.support)) ? srLevels.support : [];
          // 初始不自动生成压力/支撑线：只展示已保存的或用户手动新增的线
          // 去重：同一价位只保留一条，避免多条线重叠导致右键删除看似“无响应”
          const uniqLevels = arr => arr.filter((v, i) => arr.findIndex(w => Math.abs(w - v) < 0.005) === i);
          const resistance = uniqLevels(dbRes);
          const support = uniqLevels(dbSup);
          const data = [];
          resistance.forEach(y => data.push({
            yAxis: y, symbol: 'none', silent: true,
            lineStyle: { color: '#e11d48', type: 'solid', width: 1.6 },
            label: { formatter: '压力 ' + y.toFixed(2), color: '#e11d48', fontSize: 9,
                     position: 'insideEndTop' }
          }));
          support.forEach(y => data.push({
            yAxis: y, symbol: 'none', silent: true,
            lineStyle: { color: '#2f81f7', type: 'solid', width: 1.6 },
            label: { formatter: '支撑 ' + y.toFixed(2), color: '#2f81f7', fontSize: 9,
                     position: 'insideEndBottom' }
          }));
          return { symbol: ['none', 'none'], data };
        })()
      },
      { name: 'MA5', type: 'line', data: ma5, xAxisIndex: 0, yAxisIndex: 0,
        showSymbol: false, smooth: true, z: 3,
        lineStyle: { width: 1, color: '#ffffff' }, itemStyle: { color: '#ffffff' } },
      { name: 'MA30', type: 'line', data: ma30, xAxisIndex: 0, yAxisIndex: 0,
        showSymbol: false, smooth: true, z: 3,
        lineStyle: { width: 1, color: '#f5c542' }, itemStyle: { color: '#f5c542' } },
      { name: '成交额', type: 'bar', data: amountBars, xAxisIndex: 1, yAxisIndex: 1,
        barWidth: '70%' }
    ]
  }, true);
  // 十字光标移动时同步左上角均线数值
  chart.on('updateAxisPointer', function (ev) {
    const info = (ev.axesInfo || []).find(a => a.axisDim === 'x');
    if (!info) return;
    const i = (typeof info.value === 'number') ? info.value : dates.indexOf(info.value);
    if (i == null || i < 0 || i >= ma5.length || i === maIdx) return;
    maIdx = i;
    chart.setOption({ title: { text: titleText() } });
  });
  chart.getZr().on('globalout', function () {
    if (maIdx === ma5.length - 1) return;
    maIdx = ma5.length - 1;
    chart.setOption({ title: { text: titleText() } });
  });
  setupDraggableMarkLines(chart, 0);
  // 窗口缩放时重绘
  const resizeHandler = () => chart.resize();
  window.addEventListener('resize', resizeHandler);
  container._echart = chart;
  container._resizeHandler = resizeHandler;
}

window.KlineChart = { render: renderInlineChart };
})();
