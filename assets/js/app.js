/**
 * Phase 1 前端主控：fetch → 校验 → 渲染 → 交互
 * 零外部依赖（环形图用内联 SVG），双击 index.html 即可运行。
 * 数据策略：fetch data/mood.json 成功用实时数据；失败降级到 HTML 内嵌种子 + 陈旧标记。
 */
(function () {
  'use strict';

  var LS_KEY = 'mood_dashboard_snapshot_v1';

  // 数据源优先级：云端（GitHub raw，由 Actions 每日更新）→ 站点随附副本 → 本地快照 → 内嵌种子。
  // 改仓库/分支只需改 REMOTE_BASE；留空数组则只走站点副本。
  var REMOTE_BASE = 'https://raw.githubusercontent.com/shuaixiao844-design/mood-dashboard/main/data/mood.json';
  var DATA_SOURCES = [
    { url: REMOTE_BASE, label: '云端数据', timeout: 3000 },
    { url: './data/mood.json', label: '站点数据', timeout: 8000 }
  ];

  var state = { data: null, tab: 'all', selected: null, stale: false, sourceLabel: '' };

  var $ = function (id) { return document.getElementById(id); };

  function ringSVG(value, color, size, stroke) {
    var r = (size - stroke) / 2;
    var c = 2 * Math.PI * r;
    var pct = Math.max(0, Math.min(100, Number(value) || 0));
    var len = (pct / 100) * c;
    var track = '#eceef1';
    return '<svg width="' + size + '" height="' + size + '" viewBox="0 0 ' + size + ' ' + size + '">' +
      '<circle cx="' + size / 2 + '" cy="' + size / 2 + '" r="' + r + '" fill="none" stroke="' + track + '" stroke-width="' + stroke + '"/>' +
      '<circle cx="' + size / 2 + '" cy="' + size / 2 + '" r="' + r + '" fill="none" stroke="' + color + '" stroke-width="' + stroke + '"' +
      ' stroke-linecap="round" stroke-dasharray="' + len.toFixed(1) + ' ' + c.toFixed(1) + '"/>' +
      '</svg>';
  }

  function badgeColor(level) {
    return level === 1 ? '#11B66E' : level === 2 ? '#1E88FF' : '#FF2525';
  }

  function validate(d) {
    if (!d || !Array.isArray(d.panels) || d.panels.length < 8) return false;
    if (!d.composite || typeof d.composite.value !== 'number') return false;
    return d.panels.every(function (p) {
      return p.key && typeof p.value === 'number' && p.value >= 0 && p.value <= 100;
    });
  }

  function renderHero() {
    var c = state.data.composite;
    $('heroRing').innerHTML = ringSVG(c.value, c.color, 118, 10) +
      '<div class="num"><b>' + c.value.toFixed(2) + '</b><span>综合分位</span></div>';
    var bs = $('heroState');
    bs.textContent = c.state + ' · ' + c.state_level + '/3';
    bs.style.background = badgeColor(c.state_level);
    $('heroDate').textContent = '数据日期：' + (state.data.meta.date || '—') +
      ' · 更新于 ' + (state.data.meta.updated_at || '—');
  }

  function renderGrid() {
    var ps = state.data.panels.filter(function (p) {
      if (state.tab === 'all') return true;
      if (state.tab === 'good') return p.state_level === 1;
      if (state.tab === 'mid') return p.state_level === 2;
      return p.state_level === 3;
    });
    var html = ps.map(function (p) {
      var active = state.selected === p.key ? ' active' : '';
      var disabled = !p.available ? ' disabled' : '';
      return '<div class="card' + active + disabled + '" data-key="' + p.key + '">' +
        '<div class="ring">' + ringSVG(p.value, p.color || badgeColor(p.state_level), 88, 8) +
        '<div class="num"><b style="color:' + (p.color || badgeColor(p.state_level)) + '">' + p.value + '</b><small>分位%</small></div></div>' +
        '<div class="name">' + p.name + '</div>' +
        '<span class="badge" style="background:' + badgeColor(p.state_level) + '">' + (p.state || '—') + '</span>' +
        '<span class="src-tag ' + (p.source === 'self' ? 'self' : 'proxy') + '">' + (p.source === 'self' ? '自建' : '代理') + '</span>' +
        '</div>';
    }).join('');
    if (!html) html = '<div class="error" style="grid-column:1/-1">该档位暂无指标</div>';
    $('grid').innerHTML = html;

    Array.prototype.forEach.call($('grid').querySelectorAll('.card'), function (el) {
      el.addEventListener('click', function () {
        if (el.classList.contains('disabled')) return;
        state.selected = el.getAttribute('data-key');
        renderGrid();
        renderDetail();
      });
    });
  }

  function renderDetail() {
    var box = $('detail');
    var p = state.data.panels.find(function (x) { return x.key === state.selected; });
    if (!p) { box.className = 'detail'; return; }
    var fenLabels = { all: '全部', '3y': '近3年', '5y': '近5年', '10y': '近10年' };
    var fenHTML = Object.keys(p.fen || {}).map(function (k) {
      return '<span>' + (fenLabels[k] || k) + '：<b>' + p.fen[k] + '%</b></span>';
    }).join('') || '<span>该指标无多窗口分位</span>';

    box.innerHTML =
      '<h2>' + p.name + '<span class="state" style="background:' + badgeColor(p.state_level) + '">' + p.state + '</span></h2>' +
      '<div class="desc">' + (p.desc || '暂无口径说明') + '</div>' +
      '<div class="stat-row">' +
        '<div class="stat"><div class="v" style="color:' + (p.color || badgeColor(p.state_level)) + '">' + p.value + '%</div><div class="l">当前分位</div></div>' +
        '<div class="stat"><div class="v">' + (p.raw != null ? p.raw : '—') + '</div><div class="l">序列末值（' + (p.raw_unit || '%') + '）</div></div>' +
        '<div class="stat"><div class="v">' + (p.fen && p.fen['10y'] != null ? p.fen['10y'] : '—') + '%</div><div class="l">近10年分位</div></div>' +
        '<div class="stat"><div class="v">' + p.state_level + '/3</div><div class="l">档位（1积极/3谨慎）</div></div>' +
      '</div>' +
      '<div class="fen">' + fenHTML + '</div>' +
      '<div class="note">' +
        (p.source === 'self'
          ? '数据来源：<b>自建</b>。该项由自有数据每日自动计算（PE / 换手率 + 历史分位），不依赖外部网站。分位越低越接近历史底部区域。'
          : '数据来源：<b>代理</b>。该项暂取自上游情绪面板，因免费渠道拿不到足够长的历史序列，未自建以避免失真。分位越低越接近历史底部区域。') +
        '<br>当前混合模式：自建 ' + (state.data.meta.sources ? state.data.meta.sources.self.join('、') : '—') +
        '；代理 ' + (state.data.meta.sources ? state.data.meta.sources.proxy.join('、') : '—') + '。' +
      '</div>';
    box.className = 'detail show';
    box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function renderAll() {
    renderHero();
    renderGrid();
    // 自动测试钩子：?autotest=1 时展开首个指标详情，便于无头浏览器断言
    if (state.selected === null && /[?&]autotest=1/.test(location.href) && state.data.panels.length) {
      state.selected = state.data.panels[0].key;
      renderGrid();
    }
    renderDetail();
    $('content').style.display = 'block';
    $('loading').style.display = 'none';
    $('staleTag').className = 'stale-tag' + (state.stale ? ' show' : '');
    $('srcTag').textContent = state.stale ? '本地快照' : (state.sourceLabel || '实时数据');
  }

  function seedData() {
    try { return JSON.parse($('seed-data').textContent); }
    catch (e) { return null; }
  }

  function cachedData() {
    try {
      var raw = localStorage.getItem(LS_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) { return null; }
  }

  function fetchOne(src) {
    var ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, src.timeout || 5000) : null;
    var url = src.url + (src.url.indexOf('?') >= 0 ? '&' : '?') + 't=' + Date.now();
    return fetch(url, { cache: 'no-store', signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (d) { if (!validate(d)) throw new Error('数据结构校验失败'); return d; })
      .finally(function () { if (timer) clearTimeout(timer); });
  }

  function useFallback(err) {
    // 降级顺序：localStorage 缓存 → HTML 内嵌种子
    var fallback = cachedData() || seedData();
    if (validate(fallback)) {
      state.data = fallback;
      state.stale = true;
      state.sourceLabel = '本地快照';
      renderAll();
    } else {
      $('loading').style.display = 'none';
      $('error').style.display = 'block';
      $('error').textContent = '数据加载失败：' + err.message + '。未找到可用的本地快照。';
    }
  }

  function load() {
    var i = 0;
    function next() {
      if (i < DATA_SOURCES.length) {
        var src = DATA_SOURCES[i++];
        fetchOne(src)
          .then(function (d) {
            state.data = d;
            state.stale = false;
            state.sourceLabel = src.label;
            try { localStorage.setItem(LS_KEY, JSON.stringify(d)); } catch (e) {}
            renderAll();
          })
          .catch(function () { next(); });
      } else {
        useFallback(new Error('所有数据源均不可用'));
      }
    }
    next();
  }

  // Tab 切换
  Array.prototype.forEach.call(document.querySelectorAll('.tab'), function (t) {
    t.addEventListener('click', function () {
      Array.prototype.forEach.call(document.querySelectorAll('.tab'), function (x) { x.classList.remove('active'); });
      t.classList.add('active');
      state.tab = t.getAttribute('data-tab');
      state.selected = null;
      renderGrid();
      $('detail').className = 'detail';
    });
  });

  $('refreshBtn').addEventListener('click', function () {
    $('loading').style.display = 'block';
    $('content').style.display = 'none';
    load();
  });

  load();
})();
