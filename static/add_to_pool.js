// K线浮层「加入我的股票池」公共逻辑
(function () {
  'use strict';
  if (window.AddToPool) return;

  window.AddToPool = {
    // 重置按钮状态（切换股票时调用）
    reset: function (btn) {
      var b = btn || document.getElementById('addToPoolBtn');
      if (!b) return;
      b.classList.remove('added');
      b.textContent = '+我的股票池';
      b.disabled = false;
    },
    // 初始化按钮状态：已在股票池中则显示【已加入】
    refresh: function (btn, code) {
      var b = btn || document.getElementById('addToPoolBtn');
      if (!b || !code) return;
      fetch('/api/my_stocks/check?ts_code=' + encodeURIComponent(code))
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (d && d.in_pool) {
            b.textContent = '已加入';
            b.classList.add('added');
          }
        })
        .catch(function () {});
    },
    // opts: { ts_code, stock_name, trade_date(YYYY-MM-DD 或 YYYYMMDD), button }
    add: function (opts) {
      opts = opts || {};
      var btn = opts.button || null;
      var code = opts.ts_code || '';
      var name = opts.stock_name || '';
      var date = String(opts.trade_date || '').replace(/-/g, '');
      if (!code) return;
      if (!date) { alert('暂无最新交易日数据，无法加入股票池'); return; }
      var oldText = btn ? btn.textContent : '';
      if (btn) { btn.disabled = true; btn.textContent = '加入中…'; }
      fetch('/api/my_stocks/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          stocks: [{
            ts_code: code,
            stock_name: name,
            selected_date: date,
            strategy_name: '手动加入'
          }]
        })
      })
        .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (res) {
          if (!res.ok || !res.d || !res.d.ok) {
            throw new Error((res.d && res.d.error) || '加入失败');
          }
          if (btn) {
            btn.textContent = '已加入';
            btn.classList.add('added');
          }
        })
        .catch(function (e) {
          if (btn) { btn.textContent = oldText; }
          alert(e.message || '加入失败');
        })
        .finally(function () {
          if (btn) btn.disabled = false;
        });
    }
  };
})();
