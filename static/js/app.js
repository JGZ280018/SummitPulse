/* SummitPulse Frontend Application */
const state = {
  token: localStorage.getItem('sp_token') || '',
  user: null,
  capability: null,
  selectedGuestTier: 'intermediate',
  activeTab: 'dashboard',
  actCategory: 'hike',
  activities: [],
  trails: [],
  countries: [],
  selectedCountry: 'all',
  plans: [],
  schedules: [],
  radarChart: null,
  trendChart: null,
  elevChart: null,
  leafletMap: null,
  trackLayer: null,
  tpMap: null,
  tpLayer: null,
  tpElevChart: null,
  previewTrail: null,
  actTrackPts: [],
  hoverMarkers: { act: null, tp: null },
  lastCoords: { act: '', tp: '' },
};

window.copyCoordText = function (prefix) {
  const val = state.lastCoords[prefix];
  if (!val) {
    showToast('请先在海拔曲线上滑动或点击选择轨迹点');
    return;
  }
  navigator.clipboard.writeText(val);
  showToast(`已复制经纬度坐标：${val}`);
};

function syncPointToMap(prefix, map, pt, shouldCenter = false) {
  if (!map || !pt || Math.abs(pt.lat) < 0.01 || Math.abs(pt.lon) < 0.01) return;
  const latlng = [pt.lat, pt.lon];
  state.lastCoords[prefix] = `${pt.lat.toFixed(6)}, ${pt.lon.toFixed(6)}`;

  const textEl = document.getElementById(`${prefix}-coord-text`);
  if (textEl) {
    textEl.innerHTML = `📍 <strong>海拔对应点</strong>：北纬 <code>${pt.lat.toFixed(6)}°</code> , 东经 <code>${pt.lon.toFixed(6)}°</code> · 里程 <strong>${pt.d_km}km</strong> · 海拔 <strong>${pt.ele}m</strong> · 坡度 ${pt.slope || 0}%`;
  }

  let hm = state.hoverMarkers[prefix];
  if (!hm) {
    const halo = L.circleMarker(latlng, { radius: 14, color: '#38bdf8', weight: 2, fillColor: '#38bdf8', fillOpacity: 0.25, interactive: false }).addTo(map);
    const dot = L.circleMarker(latlng, { radius: 6, color: '#ffffff', weight: 2.5, fillColor: '#0284c7', fillOpacity: 1 }).addTo(map);
    hm = { halo, dot };
    state.hoverMarkers[prefix] = hm;
  } else {
    if (!map.hasLayer(hm.halo)) hm.halo.addTo(map);
    if (!map.hasLayer(hm.dot)) hm.dot.addTo(map);
    hm.halo.setLatLng(latlng);
    hm.dot.setLatLng(latlng);
  }

  if (shouldCenter) {
    map.setView(latlng, Math.max(map.getZoom(), 14), { animate: true });
    hm.dot.bindPopup(
      `<div style="font-size:12px; line-height:1.5;"><strong>🏔️ 里程 ${pt.d_km} km · 海拔 ${pt.ele} m</strong><br/>纬度: ${pt.lat.toFixed(6)}°<br/>经度: ${pt.lon.toFixed(6)}°<br/>坡度: ${pt.slope || 0}%</div>`
    ).openPopup();
  }
}

function bindChartMapInteraction(chart, prefix, getMap, getPts) {
  if (!chart || chart._spBound) return;
  chart._spBound = true;

  chart.on('updateAxisPointer', (event) => {
    const axesInfo = event.axesInfo && event.axesInfo[0];
    if (!axesInfo || axesInfo.value === undefined) return;
    const pts = getPts() || [];
    const idx = Number(axesInfo.value);
    if (pts[idx]) {
      syncPointToMap(prefix, getMap(), pts[idx], false);
    }
  });

  chart.getZr().on('click', (params) => {
    const pts = getPts() || [];
    if (!pts.length) return;
    const pointInPixel = [params.offsetX, params.offsetY];
    if (chart.containPixel('grid', pointInPixel)) {
      const xIndex = chart.convertFromPixel({ seriesIndex: 0 }, pointInPixel)[0];
      const idx = Math.max(0, Math.min(pts.length - 1, Math.round(xIndex)));
      if (pts[idx]) {
        syncPointToMap(prefix, getMap(), pts[idx], true);
      }
    }
  });
}

function showToast(msg, duration = 3500) {
  const wrap = document.getElementById('toast-container');
  const el = document.createElement('div');
  el.className = 'toast';
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), duration);
}

async function api(path, opts = {}) {
  if (window.SummitStandalone && window.SummitStandalone.isActive()) {
    return await window.SummitStandalone.handleApi(path, opts);
  }
  const cloudBase = (localStorage.getItem('sp_cloud_server_url') || '').trim().replace(/\/$/, '');
  const fullUrl = cloudBase && path.startsWith('/') ? `${cloudBase}${path}` : path;
  const isFormData = opts.body instanceof FormData;
  const headers = isFormData ? { ...(opts.headers || {}) } : { 'Content-Type': 'application/json', ...(opts.headers || {}) };
  if (state.token) {
    headers['Authorization'] = `Bearer ${state.token}`;
  }
  const resp = await fetch(fullUrl, { ...opts, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    if (resp.status === 401) {
      logoutToAuthScreen(false);
    }
    throw new Error(data.detail || data.message || `请求失败 (${resp.status})`);
  }
  return data;
}

function openModal(id) {
  document.getElementById(id).classList.remove('hidden');
}

function closeModal(id) {
  document.getElementById(id).classList.add('hidden');
}

function copyInput(id) {
  const el = document.getElementById(id);
  navigator.clipboard.writeText(el.value || el.textContent || '');
  showToast('已复制到剪贴板');
}

/* ---------- Auth & Session Management ---------- */
function enterAppShell(payload) {
  state.user = payload.user;
  state.capability = payload.capability;
  document.getElementById('auth-screen').classList.add('hidden');
  document.getElementById('app-shell').classList.remove('hidden');

  updateUserChrome();
  renderDashboard();
  loadActivities();
  loadTrails();
  loadPlans();
  loadSchedules();
  loadPublicSettings();
}

function logoutToAuthScreen(clearGuest = true) {
  const prevGuestId = (state.user && state.user.is_guest && !clearGuest) ? state.user.user_id : '';
  localStorage.removeItem('sp_token');
  state.token = '';
  state.user = null;
  if (prevGuestId) {
    sessionStorage.setItem('sp_migrate_guest_id', prevGuestId);
  }
  document.getElementById('app-shell').classList.add('hidden');
  document.getElementById('auth-screen').classList.remove('hidden');
}

function updateUserChrome() {
  const u = state.user;
  if (!u) return;
  document.getElementById('sidebar-nickname').textContent = u.nickname;
  document.getElementById('sidebar-account').textContent = u.is_guest
    ? '游客体验空间（数据独立隔离）'
    : `高驰账号：${u.account_masked} (${u.coros_region.toUpperCase()})`;
  document.getElementById('mobile-user-tag').textContent = u.nickname;

  const guestBanner = document.getElementById('guest-banner');
  const syncBtn = document.getElementById('btn-sync-coros');
  const mobileSyncBtn = document.getElementById('btn-mobile-sync');
  const refreshWatchBtn = document.getElementById('btn-refresh-watch-tracks');
  if (u.is_guest) {
    guestBanner.classList.remove('hidden');
    document.getElementById('guest-live-tier').value = u.guest_tier || 'intermediate';
    syncBtn.classList.add('hidden');
    mobileSyncBtn.classList.add('hidden');
    if (refreshWatchBtn) refreshWatchBtn.classList.add('hidden');
  } else {
    guestBanner.classList.add('hidden');
    syncBtn.classList.remove('hidden');
    mobileSyncBtn.classList.remove('hidden');
    if (refreshWatchBtn) refreshWatchBtn.classList.remove('hidden');
  }

  // Google Calendar & ICS status
  document.getElementById('ics-feed-input').value = u.ics_feed_url || '';
  const gBox = document.getElementById('google-status-box');
  const btnBind = document.getElementById('btn-bind-google');
  const btnUnbind = document.getElementById('btn-unbind-google');
  if (u.google_connected) {
    gBox.innerHTML = `<span class="badge badge-easy_fit">✅ 已绑定 Google 日历</span> <strong style="color:#fff; margin-left:6px;">${u.google_email}</strong><div style="margin-top:6px;">开启定时任务后，系统将自动把行程与每日更新的山区天气直接写入并刷新你的 Google 日历事件。</div>`;
    btnBind.textContent = '🔄 重新授权 Google 账号';
    btnUnbind.classList.remove('hidden');
  } else if (u.google_oauth_configured) {
    gBox.innerHTML = `<span class="badge badge-stretch">尚未登录 Google 账号</span><div style="margin-top:6px;">点击下方按钮即可跳转 Google 官方安全登录授权，每个用户的日历令牌独立加密保存。</div>`;
    btnBind.textContent = '🔑 登录 Google 账号并关联日历';
    btnUnbind.classList.add('hidden');
  } else {
    gBox.innerHTML = `<span class="badge badge-easy_fit">✅ 免开发者配置通道已就绪</span><div style="margin-top:6px;">无需配置复杂的开发者 OAuth ID！在计划中点击<strong>「一键推送日历」</strong>可直接通过右侧<strong>动态 .ics 订阅地址</strong>同步更新天气，或点击下方每日快捷链接直接唤起浏览器中已登录的 Google 日历保存。</div>`;
    btnBind.textContent = '📅 查看或添加行程到 Google 日历';
    btnUnbind.classList.add('hidden');
  }
}

/* ---------- Navigation ---------- */
function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll('.tab-view').forEach((el) => el.classList.add('hidden'));
  const target = document.getElementById(`tab-${tabName}`);
  if (target) target.classList.remove('hidden');

  document.querySelectorAll('.nav-item, .tabbar-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tab === tabName);
  });

  setTimeout(() => {
    if (tabName === 'dashboard') {
      state.radarChart && state.radarChart.resize();
      state.trendChart && state.trendChart.resize();
    } else if (tabName === 'activities') {
      state.leafletMap && state.leafletMap.invalidateSize();
      state.elevChart && state.elevChart.resize();
    }
  }, 60);
}

/* ---------- Tab 1: Dashboard & 6D Capability ---------- */
function renderDashboard() {
  const cap = state.capability;
  if (!cap) return;

  document.getElementById('hero-score-val').textContent = cap.overall_score;
  document.getElementById('hero-score-ring').style.setProperty('--pct', cap.overall_score);
  document.getElementById('hero-tier-title').textContent = cap.tier_title;
  document.getElementById('hero-tier-desc').textContent = cap.tier_desc;
  document.getElementById('hero-safe-badge').textContent =
    `舒适 ${cap.thresholds.comfort_daily_km}km / +${cap.thresholds.comfort_daily_ascent_m}m · 适应海拔 ${cap.thresholds.safe_altitude_m}m`;

  const s = cap.stats_overview;
  const kpis = [
    { label: '徒步/登山次数', val: s.hike_count, unit: '次' },
    { label: '累计徒步里程', val: s.total_hike_km, unit: 'km' },
    { label: '累计垂直爬升', val: s.total_hike_ascent_m, unit: 'm' },
    { label: '单日最长徒步', val: s.max_single_hike_km, unit: 'km' },
    { label: '实测最高海拔', val: s.max_recorded_elev_m, unit: 'm' },
    { label: '最大摄氧量 VO2Max', val: s.vo2max, unit: '' },
  ];
  document.getElementById('dashboard-kpis').innerHTML = kpis.map((k) => `
    <div class="kpi-card">
      <div class="kpi-label">${k.label}</div>
      <div class="kpi-val">${k.val}<span class="kpi-unit">${k.unit}</span></div>
    </div>
  `).join('');

  // Dimension progress bars
  document.getElementById('dimension-bars').innerHTML = cap.dimensions.map((d) => `
    <div>
      <div class="dim-item-top">
        <span><strong>${d.name}</strong> <span style="color:var(--text-muted); font-size:0.78rem; margin-left:6px;">${d.detail}</span></span>
        <span style="color:var(--accent-glacier); font-weight:700;">${d.score}</span>
      </div>
      <div class="dim-bar-bg"><div class="dim-bar-fill" style="width:${d.score}%"></div></div>
    </div>
  `).join('');

  // Insights
  document.getElementById('insights-list').innerHTML = (cap.insights || []).map((tip) => `
    <div style="padding:11px 13px; border-radius:10px; background:rgba(8,16,29,0.58); border-left:3px solid var(--accent-gold);">
      💡 ${tip}
    </div>
  `).join('');

  // ECharts Radar
  const radarDom = document.getElementById('radar-chart');
  if (window.echarts && radarDom) {
    if (!state.radarChart) state.radarChart = echarts.init(radarDom);
    state.radarChart.setOption({
      tooltip: {},
      radar: {
        radius: '66%',
        indicator: cap.dimensions.map((d) => ({ name: d.name, max: 100 })),
        axisName: { color: '#cbd5e1', fontSize: 12 },
        splitArea: { areaStyle: { color: ['rgba(56,189,248,0.03)', 'rgba(56,189,248,0.08)'] } },
        splitLine: { lineStyle: { color: 'rgba(148,163,184,0.2)' } },
        axisLine: { lineStyle: { color: 'rgba(148,163,184,0.2)' } },
      },
      series: [{
        type: 'radar',
        data: [{
          value: cap.dimensions.map((d) => d.score),
          name: '六维徒步能力',
          symbolSize: 6,
          lineStyle: { color: '#38bdf8', width: 2.5 },
          itemStyle: { color: '#f59e0b' },
          areaStyle: { color: 'rgba(56, 189, 248, 0.28)' },
        }],
      }],
    });
  }

  // ECharts Monthly Trends
  const trendDom = document.getElementById('trend-chart');
  const trends = cap.monthly_trends || [];
  if (window.echarts && trendDom) {
    if (!state.trendChart) state.trendChart = echarts.init(trendDom);
    state.trendChart.setOption({
      tooltip: { trigger: 'axis' },
      legend: { data: ['徒步里程(km)', '跑步里程(km)', '徒步爬升(m)'], textStyle: { color: '#94a3b8', fontSize: 11 } },
      grid: { left: 42, right: 48, top: 36, bottom: 28 },
      xAxis: {
        type: 'category',
        data: trends.map((t) => t.month),
        axisLabel: { color: '#94a3b8', fontSize: 11 },
      },
      yAxis: [
        { type: 'value', name: 'km', axisLabel: { color: '#94a3b8' }, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.1)' } } },
        { type: 'value', name: 'm', axisLabel: { color: '#f59e0b' }, splitLine: { show: false } },
      ],
      series: [
        { name: '徒步里程(km)', type: 'bar', data: trends.map((t) => t.hike_km), itemStyle: { color: '#38bdf8', borderRadius: [4, 4, 0, 0] } },
        { name: '跑步里程(km)', type: 'bar', data: trends.map((t) => t.run_km), itemStyle: { color: '#34d399', borderRadius: [4, 4, 0, 0] } },
        { name: '徒步爬升(m)', type: 'line', yAxisIndex: 1, smooth: true, data: trends.map((t) => t.ascent_m), itemStyle: { color: '#f59e0b' }, lineStyle: { width: 2.5 } },
      ],
    });
  }
}

/* ---------- Tab 2: Activities & Interactive GPS Topo Map ---------- */
async function loadActivities() {
  try {
    const res = await api(`/api/activities?category=${state.actCategory}&limit=120`);
    state.activities = res.items || [];
    const listEl = document.getElementById('activity-list');
    if (!state.activities.length) {
      listEl.innerHTML = `<div style="color:var(--text-muted); padding:20px; text-align:center;">暂无该类别运动记录</div>`;
      return;
    }
    listEl.innerHTML = state.activities.map((a, idx) => `
      <div class="act-item ${idx === 0 ? 'active' : ''}" data-lid="${a.label_id}" onclick="selectActivity('${a.label_id}', this)">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <strong style="font-size:0.94rem;">${a.name}</strong>
          <span class="badge badge-matched">${a.sport_label}</span>
        </div>
        <div style="font-size:0.78rem; color:var(--text-muted); margin:4px 0 8px;">📅 ${a.date} ${a.device_name ? '· ⌚ ' + a.device_name : ''}</div>
        <div style="display:flex; gap:14px; font-size:0.83rem; color:var(--text-secondary);">
          <span>📏 <strong>${a.distance_km}</strong> km</span>
          <span>⛰️ <strong>+${a.ascent_m}</strong> m</span>
          <span>⏱️ <strong>${Math.round(a.duration_min)}</strong> min</span>
          ${a.max_elev_m > 0 ? `<span>🏔️ ${a.max_elev_m}m</span>` : ''}
        </div>
      </div>
    `).join('');

    selectActivity(state.activities[0].label_id);
  } catch (err) {
    showToast(err.message);
  }
}

function buildAntiFoldSegments(pts) {
  // Splits track points by explicit `seg` ID AND guards against any jump > 500m (~0.005 deg)
  const valid = (pts || []).filter((p) => Math.abs(p.lat) > 0.01 && Math.abs(p.lon) > 0.01);
  const segs = [];
  let cur = [];
  for (let i = 0; i < valid.length; i++) {
    const p = valid[i];
    if (cur.length > 0) {
      const prev = valid[i - 1];
      const segChanged = p.seg !== undefined && prev.seg !== undefined && p.seg !== prev.seg;
      const dLat = (p.lat - prev.lat) * 111000;
      const dLon = (p.lon - prev.lon) * 90000;
      const distM = Math.hypot(dLat, dLon);
      if (segChanged || distM > 650) {
        if (cur.length >= 2) segs.push(cur);
        cur = [];
      }
    }
    cur.push([p.lat, p.lon]);
  }
  if (cur.length >= 2) segs.push(cur);
  return segs;
}

function addSegmentedTrackToGroup(group, pts, onMapClickPoint = null) {
  const segs = buildAntiFoldSegments(pts);
  segs.forEach((latlngs) => {
    L.polyline(latlngs, { color: '#0284c7', weight: 6, opacity: 0.45 }).addTo(group);
    const line = L.polyline(latlngs, { color: '#f59e0b', weight: 3.5, opacity: 0.96 }).addTo(group);
    if (onMapClickPoint) {
      line.on('click', (e) => {
        let bestPt = null, bestD = 1e12;
        (pts || []).forEach((p) => {
          const d = (p.lat - e.latlng.lat) ** 2 + (p.lon - e.latlng.lng) ** 2;
          if (d < bestD) { bestD = d; bestPt = p; }
        });
        if (bestPt) onMapClickPoint(bestPt);
      });
    }
  });
  if (segs.length > 0) {
    const firstPt = segs[0][0];
    const lastSeg = segs[segs.length - 1];
    const lastPt = lastSeg[lastSeg.length - 1];
    L.circleMarker(firstPt, { radius: 6, color: '#fff', fillColor: '#10b981', fillOpacity: 1 }).bindPopup('起点').addTo(group);
    L.circleMarker(lastPt, { radius: 6, color: '#fff', fillColor: '#f43f5e', fillOpacity: 1 }).bindPopup('终点').addTo(group);
  }
}
function initLeafletIfNeeded() {
  const mapDom = document.getElementById('act-map');
  state.leafletMap = L.map(mapDom, { zoomControl: true }).setView([30.9, 103.1], 11);

  const gaodeRoad = L.tileLayer(
    'https://webrd02.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}',
    { attribution: '高德地图', maxZoom: 18 }
  );
  const gaodeSat = L.tileLayer(
    'https://webst02.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}',
    { attribution: '高德卫星影像', maxZoom: 18 }
  );
  const openTopo = L.tileLayer(
    'https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png',
    { attribution: 'OpenTopoMap 等高线', maxZoom: 17 }
  );
  gaodeSat.addTo(state.leafletMap);
  L.control.layers({
    '🛰️ 户外卫星地形图': gaodeSat,
    '🗺️ 中文路网底图': gaodeRoad,
    '🏔️ 全球等高线图 (OpenTopo)': openTopo,
  }).addTo(state.leafletMap);
}

async function selectActivity(labelId, clickedEl = null) {
  if (clickedEl) {
    document.querySelectorAll('.act-item').forEach((el) => el.classList.remove('active'));
    clickedEl.classList.add('active');
  }
  try {
    const det = await api(`/api/activities/${labelId}`);
    document.getElementById('act-detail-header').innerHTML = `
      <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px; align-items:center;">
        <div>
          <h3 style="font-size:1.15rem;">${det.name}</h3>
          <div style="font-size:0.8rem; color:var(--text-secondary);">
            ${det.date} · 全程 ${det.distance_km} km · 爬升 +${det.ascent_m}m / 下降 -${det.descent_m}m · 最高海拔 ${det.max_elev_m}m · 均心率 ${det.avg_hr || '--'} bpm
          </div>
        </div>
        <span class="badge badge-easy_fit">有氧效果 ${det.aerobic_effect || '--'} · 负荷 ${det.training_load || '--'}</span>
      </div>
    `;

    const sm = det.stream_metrics || {};
    document.getElementById('act-stream-kpis').innerHTML = `
      <div class="kpi-card"><div class="kpi-label">爬坡速率 VAM</div><div class="kpi-val">${sm.vam_m_per_hr || '--'}<span class="kpi-unit">m/h</span></div></div>
      <div class="kpi-card"><div class="kpi-label">陡下坡 (&le;-8%)</div><div class="kpi-val">${sm.steep_downhill_km_le_minus8pct || 0}<span class="kpi-unit">km</span></div></div>
      <div class="kpi-card"><div class="kpi-label">极陡坡 (&le;-15%)</div><div class="kpi-val">${sm.very_steep_downhill_km_le_minus15pct || 0}<span class="kpi-unit">km</span></div></div>
      <div class="kpi-card"><div class="kpi-label">陡坡下降速率</div><div class="kpi-val">${sm.steep_descent_rate_m_per_hr || '--'}<span class="kpi-unit">m/h</span></div></div>
    `;

    // Render GPS Track on Leaflet without spiderweb fold-backs
    initLeafletIfNeeded();
    const pts = det.track_points || [];
    state.actTrackPts = pts;
    if (state.leafletMap) {
      if (state.trackLayer) {
        state.leafletMap.removeLayer(state.trackLayer);
        state.trackLayer = null;
      }
      if (state.hoverMarkers.act) {
        state.leafletMap.removeLayer(state.hoverMarkers.act.halo);
        state.leafletMap.removeLayer(state.hoverMarkers.act.dot);
        state.hoverMarkers.act = null;
      }
      const group = L.featureGroup();
      addSegmentedTrackToGroup(group, pts, (pt) => syncPointToMap('act', state.leafletMap, pt, true));
      if (group.getLayers().length > 0) {
        group.addTo(state.leafletMap);
        state.trackLayer = group;
        setTimeout(() => {
          state.leafletMap.invalidateSize();
          state.leafletMap.fitBounds(group.getBounds(), { padding: [24, 24] });
        }, 50);
      }
    }

    // Render Elevation + Heart Rate Profile with Map Coordinate Sync
    const elevDom = document.getElementById('elev-chart');
    if (window.echarts && elevDom) {
      if (!state.elevChart) state.elevChart = echarts.init(elevDom);
      bindChartMapInteraction(state.elevChart, 'act', () => state.leafletMap, () => state.actTrackPts);
      state.elevChart.setOption({
        tooltip: {
          trigger: 'axis',
          formatter: (params) => {
            const idx = params[0] ? params[0].dataIndex : 0;
            const pt = pts[idx] || {};
            return `<div style="font-size:12px; line-height:1.6;">
              <strong>📏 里程 ${pt.d_km ?? '--'} km</strong><br/>
              ⛰️ 海拔：<strong>${pt.ele ?? '--'} m</strong> · 坡度：${pt.slope ?? 0}%<br/>
              ${pt.hr ? `❤️ 心率：${pt.hr} bpm<br/>` : ''}
              📍 经纬：${pt.lat ? `${pt.lat.toFixed(5)}°N, ${pt.lon.toFixed(5)}°E` : '--'}<br/>
              <span style="color:#38bdf8; font-size:11px;">👆 点击曲线可在地图居中锁定该点</span>
            </div>`;
          },
        },
        legend: { data: ['海拔(m)', '心率(bpm)', '坡度(%)'], textStyle: { color: '#94a3b8', fontSize: 11 } },
        grid: { left: 46, right: 44, top: 32, bottom: 26 },
        xAxis: {
          type: 'category',
          data: pts.map((p) => `${p.d_km}km`),
          axisLabel: { color: '#94a3b8', fontSize: 10 },
        },
        yAxis: [
          { type: 'value', name: '海拔(m)', scale: true, axisLabel: { color: '#38bdf8' }, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.1)' } } },
          { type: 'value', name: '心率/坡度', axisLabel: { color: '#f43f5e' }, splitLine: { show: false } },
        ],
        series: [
          {
            name: '海拔(m)',
            type: 'line',
            smooth: true,
            symbol: 'none',
            data: pts.map((p) => p.ele),
            lineStyle: { color: '#38bdf8', width: 2 },
            areaStyle: { color: 'rgba(56, 189, 248, 0.22)' },
          },
          {
            name: '心率(bpm)',
            type: 'line',
            yAxisIndex: 1,
            smooth: true,
            symbol: 'none',
            data: pts.map((p) => p.hr || null),
            lineStyle: { color: '#f43f5e', width: 1.4, opacity: 0.85 },
          },
          {
            name: '坡度(%)',
            type: 'line',
            yAxisIndex: 1,
            smooth: true,
            symbol: 'none',
            data: pts.map((p) => p.slope),
            lineStyle: { color: '#fcd34d', width: 1, type: 'dashed' },
          },
        ],
      });
    }
  } catch (err) {
    showToast(err.message);
  }
}

/* ---------- Tab 3: Global Trail Library & Trip Planner ---------- */
async function loadTrails() {
  const q = document.getElementById('trail-search-input').value.trim();
  const res = await api(`/api/trails?country=${encodeURIComponent(state.selectedCountry)}&q=${encodeURIComponent(q)}`);
  state.trails = res.items || [];
  state.countries = res.countries || [];

  const pillsEl = document.getElementById('country-pills');
  const allCountries = ['all', ...state.countries];
  pillsEl.innerHTML = allCountries.map((c) => `
    <button class="pill-btn ${state.selectedCountry === c ? 'active' : ''}" onclick="filterByCountry('${c}')">
      ${c === 'all' ? '🌐 全部国家与地区' : c}
    </button>
  `).join('');

  const gridEl = document.getElementById('trails-grid');
  gridEl.innerHTML = state.trails.map((t) => `
    <div class="card trail-card">
      <div>
        <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:6px;">
          <span style="font-size:0.76rem; color:var(--accent-glacier); font-weight:600;">📍 ${t.country} · ${t.region || ''}</span>
          <span class="badge badge-${t.match_level}">${t.match_badge} ${t.match_score}分</span>
        </div>
        <h3 style="font-size:1.02rem; margin-bottom:6px;">${t.name}</h3>
        <p style="font-size:0.81rem; color:var(--text-secondary); margin-bottom:10px;">${t.summary}</p>
        <div class="trail-metrics">
          <div><div style="color:var(--text-muted)">天数</div><strong>${t.days}天</strong></div>
          <div><div style="color:var(--text-muted)">总里程</div><strong>${t.distance_km}km</strong></div>
          <div><div style="color:var(--text-muted)">总爬升</div><strong>+${t.total_ascent_m}m</strong></div>
          <div><div style="color:var(--text-muted)">最高海拔</div><strong>${t.max_altitude_m}m</strong></div>
        </div>
        ${(t.match_warnings && t.match_warnings.length) ? `
          <div style="margin-top:8px; font-size:0.76rem; color:#fcd34d; background:rgba(245,158,11,0.1); padding:6px 9px; border-radius:7px;">
            ⚠️ ${t.match_warnings[0]}
          </div>
        ` : `<div style="margin-top:8px; font-size:0.76rem; color:#34d399;">✨ 最佳季节：${t.best_months || '四季'} · 含真实步道轨迹 (${(t.track_points || []).length}点)</div>`}
      </div>
      <div style="display:flex; gap:6px;">
        <button class="btn btn-secondary btn-sm" style="flex:1;" onclick="openTrailPreview('${t.trail_id}')">
          🗺️ 真实轨迹·Windy
        </button>
        <button class="btn btn-primary btn-sm" style="flex:1;" onclick="openPlanModalForTrail('${t.trail_id}')">
          ⚡ 定制行程
        </button>
        ${(t.is_custom || /^(osm|gpx|custom)-/.test(t.trail_id)) ? `<button class="btn btn-secondary btn-sm" title="删除此导入路线" onclick="deleteCustomTrail('${t.trail_id}')">🗑️</button>` : ''}
      </div>
    </div>
  `).join('');
}

window.openTrailPreview = async function (trailId) {
  try {
    const t = await api(`/api/trails/${trailId}/detail`);
    state.previewTrail = t;
    document.getElementById('tp-title').textContent = `🏔️ ${t.name}`;
    document.getElementById('tp-subtitle').textContent =
      `${t.country} ${t.region || ''} · 实测步道 ${t.distance_km}km · 累计爬升 +${t.total_ascent_m}m · 最高海拔 ${t.max_altitude_m}m · 匹配评分 ${t.match_score || '--'}`;

    document.getElementById('tp-btn-plan').onclick = () => {
      closeModal('trail-preview-modal');
      openPlanModalForTrail(t.trail_id);
    };

    const gpxBtn = document.getElementById('tp-btn-gpx');
    if (window.SummitStandalone && window.SummitStandalone.isActive()) {
      const gpxXml = `<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="SummitPulse"><trk><name>${t.name}</name><trkseg>` +
        (t.track_points || []).map((p) => `<trkpt lat="${p.lat}" lon="${p.lon}"><ele>${p.ele}</ele></trkpt>`).join('') +
        `</trkseg></trk></gpx>`;
      const blob = new Blob([gpxXml], { type: 'application/gpx+xml' });
      gpxBtn.href = URL.createObjectURL(blob);
      gpxBtn.download = `${t.trail_id}.gpx`;
    } else {
      const cloudBase = (localStorage.getItem('sp_cloud_server_url') || '').trim().replace(/\/$/, '');
      gpxBtn.href = `${cloudBase}/api/trails/${t.trail_id}/export.gpx?token=${encodeURIComponent(state.token)}`;
    }

    openModal('trail-preview-modal');

    // Render Real Trail Map + Named Camp/Pass Waypoints
    setTimeout(() => {
      const mapEl = document.getElementById('tp-map');
      if (!state.tpMap && window.L) {
        state.tpMap = L.map(mapEl, { zoomControl: true }).setView([t.lat || 30.9, t.lon || 103.0], 11);
        const sat = L.tileLayer('https://webst02.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}', { attribution: '卫星地形', maxZoom: 18 });
        const topo = L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { attribution: 'OpenTopoMap', maxZoom: 17 });
        sat.addTo(state.tpMap);
        L.control.layers({ '🛰️ 卫星地形': sat, '🏔️ 等高线': topo }).addTo(state.tpMap);
      }
      if (state.tpMap) {
        state.tpMap.invalidateSize();
        if (state.tpLayer) state.tpMap.removeLayer(state.tpLayer);
        if (state.hoverMarkers.tp) {
          state.tpMap.removeLayer(state.hoverMarkers.tp.halo);
          state.tpMap.removeLayer(state.hoverMarkers.tp.dot);
          state.hoverMarkers.tp = null;
        }
        const group = L.featureGroup();
        addSegmentedTrackToGroup(group, t.track_points || [], (pt) => syncPointToMap('tp', state.tpMap, pt, true));
        (t.waypoints || []).forEach((w) => {
          L.circleMarker([w.lat, w.lon], { radius: 5, color: '#0f172a', fillColor: '#fde047', fillOpacity: 0.95 })
            .bindPopup(`<strong>${w.name}</strong><br/>海拔 ${Math.round(w.ele || 0)}m<br/>坐标 ${Number(w.lat).toFixed(5)}°, ${Number(w.lon).toFixed(5)}°`)
            .addTo(group);
        });
        group.addTo(state.tpMap);
        state.tpLayer = group;
        if (group.getLayers().length) {
          state.tpMap.fitBounds(group.getBounds(), { padding: [22, 22] });
        } else {
          state.tpMap.setView([t.lat || 30.9, t.lon || 103.0], 11);
        }
      }

      // Render Real DEM Elevation Profile with Bi-directional Map Coordinate Sync
      const chartDom = document.getElementById('tp-elev-chart');
      if (window.echarts && chartDom) {
        if (!state.tpElevChart) state.tpElevChart = echarts.init(chartDom);
        state.tpElevChart.resize();
        bindChartMapInteraction(state.tpElevChart, 'tp', () => state.tpMap, () => (state.previewTrail && state.previewTrail.track_points) || []);
        const pts = t.track_points || [];
        if (pts.length) {
          document.getElementById('tp-coord-text').innerHTML = `👆 在右上方海拔曲线滑动或点击任意位置，左侧地图将实时闪烁并定位经纬度（起点：<code>${pts[0].lat.toFixed(5)}°N, ${pts[0].lon.toFixed(5)}°E</code>）`;
        }
        state.tpElevChart.setOption({
          tooltip: {
            trigger: 'axis',
            formatter: (params) => {
              const idx = params[0] ? params[0].dataIndex : 0;
              const pt = pts[idx] || {};
              return `<div style="font-size:12px; line-height:1.6;">
                <strong>📏 里程 ${pt.d_km ?? '--'} km</strong><br/>
                ⛰️ 海拔：<strong>${pt.ele ?? '--'} m</strong> · 坡度：${pt.slope ?? 0}%<br/>
                📍 坐标：<strong>${pt.lat ? `${pt.lat.toFixed(5)}°N, ${pt.lon.toFixed(5)}°E` : '--'}</strong><br/>
                <span style="color:#fcd34d; font-size:11px;">👆 点击此处在左侧地图聚焦定位</span>
              </div>`;
            },
          },
          grid: { left: 46, right: 18, top: 24, bottom: 26 },
          xAxis: { type: 'category', data: pts.map((p) => `${p.d_km}km`), axisLabel: { color: '#94a3b8', fontSize: 10 } },
          yAxis: { type: 'value', name: '海拔(m)', scale: true, axisLabel: { color: '#fcd34d' }, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } } },
          series: [{
            name: '真实步道海拔(m)',
            type: 'line',
            smooth: true,
            symbol: 'none',
            data: pts.map((p) => p.ele),
            lineStyle: { color: '#f59e0b', width: 2.2 },
            areaStyle: { color: 'rgba(245, 158, 11, 0.24)' },
          }],
        });
      }

      updatePreviewWindy('wind');
    }, 80);
  } catch (err) {
    showToast(err.message);
  }
};

function updatePreviewWindy(overlay = 'wind') {
  const t = state.previewTrail;
  if (!t) return;
  document.querySelectorAll('#windy-layer-pills .pill-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.overlay === overlay);
  });
  const lat = Number(t.lat || 30.9).toFixed(4);
  const lon = Number(t.lon || 103.0).toFixed(4);
  const url = `https://embed.windy.com/embed2.html?lat=${lat}&lon=${lon}&detailLat=${lat}&detailLon=${lon}&zoom=11&level=surface&overlay=${overlay}&product=ecmwf&message=true&marker=true&calendar=now&pressure=true&type=map&location=coordinates&detail=true&metricWind=km%2Fh&metricTemp=%C2%B0C&metricRain=mm`;
  document.getElementById('tp-windy-iframe').src = url;
}

window.filterByCountry = function (c) {
  state.selectedCountry = c;
  loadTrails();
};

window.openPlanModalForTrail = function (trailId) {
  const t = state.trails.find((x) => x.trail_id === trailId);
  if (!t) return;
  document.getElementById('pm-trail-id').value = t.trail_id;
  document.getElementById('pm-country').value = t.country;
  document.getElementById('pm-dest').value = t.name;
  document.getElementById('pm-days').value = t.days;
  openModal('plan-modal');
};

async function loadPlans() {
  const res = await api('/api/plans');
  state.plans = res.items || [];
  document.getElementById('my-plans-count').textContent = `共 ${state.plans.length} 份专属方案`;
  const box = document.getElementById('my-plans-container');
  if (!state.plans.length) {
    box.innerHTML = `<div style="font-size:0.84rem; color:var(--text-muted);">暂未生成行程，点击下方任意经典路线上的「以此路线定制行程」或右上角「自由输入目的地」即可一键生成！</div>`;
    return;
  }

  box.innerHTML = state.plans.map((p) => `
    <details class="card" style="background:rgba(8,16,29,0.55); margin-bottom:12px; padding:16px;" open>
      <summary style="cursor:pointer; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; font-weight:700;">
        <span>🏔️ ${p.title} <span class="badge badge-matched" style="margin-left:6px;">${p.start_date} 出发 · ${p.days}天</span></span>
        <div style="display:flex; gap:6px;" onclick="event.stopPropagation()">
          <button class="btn btn-secondary btn-sm" onclick="openPlanWindy('${p.lat || 30.9}', '${p.lon || 103.0}', '${(p.title || '').replace(/'/g, '')}')">🌪️ Windy风场雨雪</button>
          <button class="btn btn-gold btn-sm" onclick="openScheduleModal('${p.plan_id}')">📅 一键推送日历 (Schedule 定时)</button>
          <a class="btn btn-secondary btn-sm" href="/api/plans/${p.plan_id}/export.ics?token=${encodeURIComponent(state.token)}" download>⬇️ .ics</a>
          <button class="btn btn-secondary btn-sm" onclick="deletePlan('${p.plan_id}')">🗑️</button>
        </div>
      </summary>
      <div style="margin-top:12px; font-size:0.85rem; color:var(--text-secondary);">
        <div style="margin-bottom:8px;"><strong>🎯 体能评估与策略：</strong>${p.overview_advice}</div>
        <div style="margin-bottom:12px;"><strong>🧭 行前与装备核对：</strong>${(p.gear_checklist || []).join(' · ')}</div>
        <div>
          ${(p.daily_itinerary || []).map((d) => {
            const w = d.weather || {};
            return `
              <div class="day-card">
                <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px;">
                  <strong>${d.title} (${d.date})</strong>
                  <span style="color:var(--accent-glacier); font-size:0.82rem;">📏 ${d.km}km · ⛰️ +${d.ascent_m}m · 🏔️ ${d.alt_m}m · ⏱️ 约 ${d.est_hours}h</span>
                </div>
                <div style="margin-top:4px;">${d.route_desc}</div>
                <div style="margin-top:4px; color:#cbd5e1; font-size:0.8rem;">💪 ${d.pacing_tip}</div>
                ${w.weather_desc ? `
                  <div class="weather-strip">
                    <span>${w.icon || '🌤️'} <strong>${w.weather_desc}</strong></span>
                    <span>🌡️ ${w.temp_min_c}°C ~ ${w.temp_max_c}°C</span>
                    <span>💧 降水概率 ${w.precip_prob_pct}%</span>
                    <span>💨 阵风 ${w.wind_max_kmh}km/h</span>
                    <span>🌅 ${w.sunrise} - ${w.sunset}</span>
                  </div>
                ` : ''}
                ${w.mountain_alert ? `<div class="alert-strip">⚠️ ${w.mountain_alert}</div>` : ''}
              </div>
            `;
          }).join('')}
        </div>
      </div>
    </details>
  `).join('');
}

window.deletePlan = async function (planId) {
  await api(`/api/plans/${planId}`, { method: 'DELETE' });
  showToast('已删除该计划');
  loadPlans();
  loadSchedules();
};

/* ---------- Tab 4: Calendar & Schedule Modal ---------- */
window.openScheduleModal = function (planId) {
  document.getElementById('sm-plan-id').value = planId;
  const plan = state.plans.find((p) => p.plan_id === planId);
  const linksEl = document.getElementById('sm-quick-links');
  if (plan && plan.google_quick_links) {
    linksEl.innerHTML = `
      <a class="btn btn-secondary btn-sm" href="/api/plans/${planId}/export.ics?token=${encodeURIComponent(state.token)}" download>📥 下载整趟行程 .ics 文件</a>
      ${plan.google_quick_links.map((lk, i) => `
        <a class="btn btn-secondary btn-sm" href="${lk.url}" target="_blank" rel="noopener">➕ 添加 D${i + 1} 到 Google 日历</a>
      `).join('')}
    `;
  }
  openModal('schedule-modal');
};

async function loadSchedules() {
  const res = await api('/api/schedules');
  state.schedules = res.items || [];
  const el = document.getElementById('schedules-list');
  if (!state.schedules.length) {
    el.innerHTML = `<div style="font-size:0.85rem; color:var(--text-muted);">暂无运行中的定时推送任务。前往「全球路线与规划」生成计划后点击「一键推送日历 (Schedule 定时)」即可创建。</div>`;
    return;
  }
  const stratLabels = {
    immediate_and_daily_refresh: '立即全量同步 + 每日定时刷新天气',
    daily_push: '按日程逐日定时推送',
    scheduled_once: '指定时间单次定时推送',
  };
  el.innerHTML = state.schedules.map((j) => `
    <div class="act-item" style="cursor:default; margin-bottom:10px;">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
        <div>
          <strong>🏔️ ${j.plan_title}</strong>
          <span class="badge ${j.status === 'active' ? 'badge-easy_fit' : 'badge-stretch'}" style="margin-left:8px;">
            ${j.status === 'active' ? '运行中' : j.status}
          </span>
        </div>
        <div style="display:flex; gap:6px;">
          <button class="btn btn-primary btn-sm" onclick="runScheduleNow('${j.job_id}')">⚡ 立即拉取天气同步一次</button>
          <button class="btn btn-secondary btn-sm" onclick="toggleSchedule('${j.job_id}', '${j.status === 'active' ? 'paused' : 'active'}')">
            ${j.status === 'active' ? '⏸️ 暂停' : '▶️ 恢复'}
          </button>
          <button class="btn btn-secondary btn-sm" onclick="removeSchedule('${j.job_id}')">🗑️</button>
        </div>
      </div>
      <div style="font-size:0.82rem; color:var(--text-secondary); margin-top:6px;">
        策略：${stratLabels[j.strategy] || j.strategy} · 设定时刻：每日 ${String(j.cron_hour).padStart(2, '0')}:${String(j.cron_minute).padStart(2, '0')} (${j.timezone})
        ${j.next_run_time ? ` · 下次自动运行：<strong style="color:var(--accent-glacier)">${j.next_run_time}</strong>` : ''}
      </div>
      <div style="font-size:0.8rem; color:#a7f3d0; margin-top:4px;">📌 最新同步日志：${j.last_status_msg || '等待触发'}</div>
    </div>
  `).join('');
}

window.runScheduleNow = async function (jobId) {
  showToast('正在实时拉取目的地山区天气并同步日历...');
  const res = await api(`/api/schedules/${jobId}/run_now`, { method: 'POST' });
  showToast(res.message || '同步完成');
  loadSchedules();
  loadPlans();
};

window.toggleSchedule = async function (jobId, status) {
  await api(`/api/schedules/${jobId}?status=${status}`, { method: 'PATCH' });
  loadSchedules();
};

window.removeSchedule = async function (jobId) {
  await api(`/api/schedules/${jobId}`, { method: 'DELETE' });
  showToast('定时任务已移除');
  loadSchedules();
};

/* ---------- Tab 5: Settings Wizard ---------- */
async function loadPublicSettings() {
  const s = await api('/api/settings/public');
  document.getElementById('lan-url-text').textContent = s.lan_mobile_url;
  document.getElementById('wiz-redirect-uri').value = s.google_redirect_uri;
  if (s.public_base_url) document.getElementById('wiz-public-url').value = s.public_base_url;
  document.getElementById('wiz-cloud-client-url').value = localStorage.getItem('sp_cloud_server_url') || '';
  if (s.google_client_id_masked) {
    document.getElementById('wiz-gclient-id').placeholder = `已配置 (${s.google_client_id_masked})，留空保持不变`;
  }
  if (s.llm_api_key_masked) {
    document.getElementById('wiz-llm-key').placeholder = `已配置 (${s.llm_api_key_masked})，留空保持不变`;
  }
  if (s.windy_api_key_masked) {
    document.getElementById('wiz-windy-key').placeholder = `已配置 (${s.windy_api_key_masked})，留空保持不变`;
  }
}

window.openPlanWindy = function (lat, lon, title) {
  state.previewTrail = { trail_id: '', name: title, lat: parseFloat(lat), lon: parseFloat(lon), track_points: [], waypoints: [], distance_km: '--', total_ascent_m: '--', max_altitude_m: '--' };
  document.getElementById('tp-title').textContent = `🌪️ ${title} · Windy 实时山区气象`;
  document.getElementById('tp-subtitle').textContent = `坐标 (${Number(lat).toFixed(3)}, ${Number(lon).toFixed(3)}) · ECMWF 多日风场、雨雪与气温预报`;
  openModal('trail-preview-modal');
  updatePreviewWindy('wind');
};

/* ---------- Event Listeners & Boot ---------- */
document.addEventListener('DOMContentLoaded', async () => {
  // Default tomorrow+2 date for plan form
  const d = new Date(Date.now() + 3 * 86400000);
  document.getElementById('pm-start-date').value = d.toISOString().slice(0, 10);

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  }

  // URL feedback from Google OAuth callback
  const params = new URLSearchParams(window.location.search);
  if (params.get('google_bound') === '1') {
    showToast(`✅ 成功绑定 Google 日历 (${params.get('email') || ''})`);
    window.history.replaceState({}, '', '/');
  } else if (params.get('google_error')) {
    showToast(`⚠️ Google 授权未完成: ${params.get('google_error')}`);
    window.history.replaceState({}, '', '/');
  }

  // Guest tier selector on login card
  document.querySelectorAll('#guest-tier-selector .tier-pill').forEach((pill) => {
    pill.addEventListener('click', () => {
      document.querySelectorAll('#guest-tier-selector .tier-pill').forEach((p) => p.classList.remove('active'));
      pill.classList.add('active');
      state.selectedGuestTier = pill.dataset.tier;
    });
  });

  // COROS Login Submit
  document.getElementById('coros-login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = document.getElementById('btn-login-submit');
    btn.disabled = true;
    btn.textContent = '⏳ 正在连接高驰云端同步运动记录...';
    try {
      const migrateGuestId = sessionStorage.getItem('sp_migrate_guest_id') || '';
      const res = await api('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          account: document.getElementById('login-account').value,
          password: document.getElementById('login-password').value,
          region: document.getElementById('login-region').value,
          migrate_guest_user_id: migrateGuestId || null,
        }),
      });
      sessionStorage.removeItem('sp_migrate_guest_id');
      state.token = res.token;
      localStorage.setItem('sp_token', res.token);
      showToast(`🎉 登录成功！已同步 ${res.sync_stats.total_synced} 条高驰运动记录`);
      enterAppShell(res);
    } catch (err) {
      showToast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = '🏔️ 登录高驰并导入运动数据';
    }
  });

  // Guest Mode Enter
  document.getElementById('btn-guest-enter').addEventListener('click', async () => {
    try {
      const res = await api('/api/auth/guest', {
        method: 'POST',
        body: JSON.stringify({ tier: state.selectedGuestTier }),
      });
      state.token = res.token;
      localStorage.setItem('sp_token', res.token);
      showToast('🧭 已开启独立游客体验空间');
      enterAppShell(res);
    } catch (err) {
      showToast(err.message);
    }
  });

  // Switch guest live tier
  document.getElementById('guest-live-tier').addEventListener('change', async (e) => {
    const res = await api('/api/auth/guest/profile', {
      method: 'PUT',
      body: JSON.stringify({ tier: e.target.value }),
    });
    state.user = res.user;
    state.capability = res.capability;
    updateUserChrome();
    renderDashboard();
    loadActivities();
    loadTrails();
    showToast('已切换游客模拟体能档位并重算匹配度');
  });

  // Custom simulation modal
  document.getElementById('btn-open-sim-modal').addEventListener('click', () => openModal('sim-modal'));
  document.getElementById('sim-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const res = await api('/api/auth/guest/profile', {
      method: 'PUT',
      body: JSON.stringify({
        comfort_hike_km: parseFloat(document.getElementById('sim-comfort-km').value),
        max_hike_km: parseFloat(document.getElementById('sim-max-km').value),
        max_ascent_m: parseFloat(document.getElementById('sim-max-asc').value),
        max_altitude_m: parseFloat(document.getElementById('sim-max-alt').value),
        vo2max: parseFloat(document.getElementById('sim-vo2').value),
      }),
    });
    state.capability = res.capability;
    closeModal('sim-modal');
    renderDashboard();
    loadTrails();
    showToast('已按自定义体能重算能力值与全球路线匹配度');
  });

  document.getElementById('btn-guest-to-login').addEventListener('click', () => logoutToAuthScreen(false));
  document.getElementById('btn-logout').addEventListener('click', () => logoutToAuthScreen(true));
  document.getElementById('btn-mobile-logout').addEventListener('click', () => logoutToAuthScreen(true));

  // Sync COROS button
  const handleSync = async () => {
    showToast('🔄 正在从高驰同步最新运动记录...');
    try {
      const res = await api('/api/activities/sync', { method: 'POST' });
      state.user = res.user;
      state.capability = res.capability;
      renderDashboard();
      loadActivities();
      loadTrails();
      showToast(`✅ 同步完成（共 ${res.sync_stats.total_synced} 条记录）`);
    } catch (err) {
      showToast(err.message);
    }
  };
  document.getElementById('btn-sync-coros').addEventListener('click', handleSync);
  document.getElementById('btn-mobile-sync').addEventListener('click', handleSync);
  document.getElementById('btn-refresh-watch-tracks').addEventListener('click', handleSync);

  // Windy overlay switcher pills
  document.querySelectorAll('#windy-layer-pills .pill-btn').forEach((btn) => {
    btn.addEventListener('click', () => updatePreviewWindy(btn.dataset.overlay));
  });

  // Local GPX File Import
  document.getElementById('btn-import-gpx').addEventListener('click', () => {
    document.getElementById('gpx-file-input').click();
  });
  document.getElementById('gpx-file-input').addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    showToast(`📂 正在解析 ${file.name} 的轨迹、高程与陡下坡分段...`);
    try {
      let importedTrail;
      if (window.SummitStandalone && window.SummitStandalone.isActive()) {
        const xmlText = await file.text();
        importedTrail = await api('/api/gpx/import', {
          method: 'POST',
          body: JSON.stringify({ xml_text: xmlText, filename: file.name.replace(/\.gpx$/i, '') }),
        });
      } else {
        const fd = new FormData();
        fd.append('file', file);
        fd.append('country', '本地GPX导入');
        fd.append('save_to_library', 'true');
        importedTrail = await api('/api/gpx/import', { method: 'POST', body: fd });
      }
      state.selectedCountry = 'all';
      await loadTrails();
      showToast(`✅ 成功导入「${importedTrail.name}」（${importedTrail.distance_km}km / +${importedTrail.total_ascent_m}m）！`);
      openTrailPreview(importedTrail.trail_id);
    } catch (err) {
      showToast(err.message);
    } finally {
      e.target.value = '';
    }
  });

  // Nav tabs
  document.querySelectorAll('.nav-item, .tabbar-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  // Activity filter pills
  document.querySelectorAll('#act-cat-pills .pill-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#act-cat-pills .pill-btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      state.actCategory = btn.dataset.cat;
      loadActivities();
    });
  });

  // Trail search & modals
  let searchTimer = null;
  document.getElementById('trail-search-input').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadTrails, 260);
  });

  document.getElementById('btn-open-custom-plan').addEventListener('click', () => {
    document.getElementById('pm-trail-id').value = '';
    document.getElementById('pm-country').value = '';
    document.getElementById('pm-dest').value = '';
    openModal('plan-modal');
  });

  document.getElementById('generate-plan-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = document.getElementById('btn-generate-plan');
    btn.disabled = true;
    btn.textContent = '⏳ 正在拉取全球海拔、山区天气并测算体能排期...';
    try {
      await api('/api/plans/generate', {
        method: 'POST',
        body: JSON.stringify({
          trail_id: document.getElementById('pm-trail-id').value,
          country: document.getElementById('pm-country').value,
          custom_destination: document.getElementById('pm-dest').value,
          start_date: document.getElementById('pm-start-date').value,
          days: parseInt(document.getElementById('pm-days').value, 10),
          pace_style: document.getElementById('pm-style').value,
          user_notes: document.getElementById('pm-notes').value,
        }),
      });
      closeModal('plan-modal');
      await loadPlans();
      showToast('✨ 专属徒步旅行计划已生成！可一键开启定时日历推送');
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err) {
      showToast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = '⚡ 结合我的六维能力值与山区天气生成计划';
    }
  });

  // Global search (Waymarked OSM Real Trails + Geocoding Places)
  document.getElementById('btn-open-global-search').addEventListener('click', () => openModal('global-search-modal'));
  document.getElementById('btn-gs-search').addEventListener('click', async () => {
    const q = document.getElementById('gs-query').value.trim();
    if (!q) return;
    const osmBox = document.getElementById('gs-osm-results');
    const box = document.getElementById('gs-results');
    osmBox.innerHTML = `<div style="font-size:0.8rem; color:var(--accent-glacier);">⏳ 正在检索全球公开真实步道库 (OSM / Waymarked Trails)...</div>`;
    box.innerHTML = '';

    try {
      const [osmRes, placeRes] = await Promise.all([
        api(`/api/trails/waymarked_search?q=${encodeURIComponent(q)}`).catch(() => ({ items: [] })),
        api(`/api/trails/search_places?q=${encodeURIComponent(q)}`).catch(() => ({ items: [] })),
      ]);

      if (osmRes.items && osmRes.items.length) {
        osmBox.innerHTML = `<div style="font-size:0.78rem; color:#34d399; font-weight:600;">🥾 检索到周边 ${osmRes.items.length} 条真实徒步路线与山野古道（一键拓扑拼接导入）：</div>` +
          osmRes.items.map((r) => `
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; padding:8px 12px; background:rgba(16,185,129,0.12); border:1px solid rgba(16,185,129,0.3); border-radius:8px; font-size:0.83rem;">
              <span>🏔️ <strong>${r.name}</strong> <span style="color:var(--accent-glacier); font-size:0.75rem;">[${r.group || 'OSM步道'}]</span> ${r.ref ? `<small style="color:var(--text-muted)">${r.ref}</small>` : ''}</span>
              <button type="button" class="btn btn-primary btn-sm" style="flex-shrink:0;" onclick='importWaymarkedTrail(${JSON.stringify(r).replace(/'/g, "&#39;")})'>导入轨迹</button>
            </div>
          `).join('');
      } else {
        osmBox.innerHTML = '';
      }

      if (placeRes.items && placeRes.items.length) {
        box.innerHTML = `<div style="font-size:0.78rem; color:var(--text-secondary); margin-top:4px;">📍 全球山峰与目的地坐标定位：</div>` +
          placeRes.items.map((p) => `
            <div style="display:flex; justify-content:space-between; align-items:center; padding:8px 12px; background:rgba(8,16,29,0.65); border-radius:8px; font-size:0.84rem;">
              <span>📍 <strong>${p.name}</strong> (${p.country} ${p.admin1}) · 基准海拔 ${p.elevation_m}m</span>
              <button type="button" class="btn btn-secondary btn-sm" onclick='pickGlobalPlace(${JSON.stringify(p).replace(/'/g, "&#39;")})'>选用此地</button>
            </div>
          `).join('');
      } else if (!osmRes.items || !osmRes.items.length) {
        box.innerHTML = `<div style="font-size:0.82rem; color:var(--text-muted);">未检索到对应步道或地点，可尝试英文名（如 Mont Blanc, Kumano, MacLehose）</div>`;
      }
    } catch (err) {
      osmBox.innerHTML = '';
      showToast(err.message);
    }
  });

  window.importWaymarkedTrail = async function (itemOrId) {
    showToast('⏳ 正在拉取真实步道几何并执行首尾拓扑拼接与卫星高程对齐...');
    try {
      const reqBody = typeof itemOrId === 'object'
        ? {
            source_type: itemOrId.source_type || 'waymarked_relation',
            osm_relation_id: itemOrId.osm_relation_id || 0,
            trail_name: itemOrId.trail_name || itemOrId.name || '',
            bbox: itemOrId.bbox || [],
            country: itemOrId.country_hint || '中国',
          }
        : { osm_relation_id: Number(itemOrId), country: '全球公开步道' };
      const tr = await api('/api/trails/waymarked_import', {
        method: 'POST',
        body: JSON.stringify(reqBody),
      });
      closeModal('global-search-modal');
      state.selectedCountry = 'all';
      document.getElementById('trail-search-input').value = '';
      await loadTrails();
      showToast(`✅ 已导入真实路线「${tr.name}」（${tr.distance_km}km / +${tr.total_ascent_m}m）`);
      openTrailPreview(tr.trail_id);
    } catch (err) {
      showToast(err.message);
    }
  };

  window.deleteCustomTrail = async function (trailId) {
    await api(`/api/trails/${trailId}`, { method: 'DELETE' });
    showToast('已删除该导入路线');
    loadTrails();
  };

  window.pickGlobalPlace = function (p) {
    document.getElementById('custom-trail-form').classList.remove('hidden');
    document.getElementById('ct-name').value = `${p.name} 徒步探索线`;
    document.getElementById('ct-country').value = p.country || '全球';
    document.getElementById('ct-lat').value = p.lat;
    document.getElementById('ct-lon').value = p.lon;
    document.getElementById('ct-alt').value = Math.max(800, p.elevation_m + 600);
  };

  document.getElementById('custom-trail-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    await api('/api/trails/custom', {
      method: 'POST',
      body: JSON.stringify({
        name: document.getElementById('ct-name').value,
        country: document.getElementById('ct-country').value,
        lat: parseFloat(document.getElementById('ct-lat').value || '0'),
        lon: parseFloat(document.getElementById('ct-lon').value || '0'),
        days: parseInt(document.getElementById('ct-days').value, 10),
        distance_km: parseFloat(document.getElementById('ct-km').value),
        total_ascent_m: parseInt(document.getElementById('ct-asc').value, 10),
        max_altitude_m: parseInt(document.getElementById('ct-alt').value, 10),
        best_months: document.getElementById('ct-months').value,
      }),
    });
    closeModal('global-search-modal');
    state.selectedCountry = 'all';
    loadTrails();
    showToast('✅ 已添加到全球徒步路线库并完成体能匹配评分！');
  });

  // Schedule strategy toggle & submit
  document.getElementById('sm-strategy').addEventListener('change', (e) => {
    const isOnce = e.target.value === 'scheduled_once';
    document.getElementById('sm-cron-group').classList.toggle('hidden', isOnce);
    document.getElementById('sm-once-group').classList.toggle('hidden', !isOnce);
  });

  document.getElementById('schedule-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const res = await api('/api/schedules', {
        method: 'POST',
        body: JSON.stringify({
          plan_id: document.getElementById('sm-plan-id').value,
          strategy: document.getElementById('sm-strategy').value,
          cron_hour: parseInt(document.getElementById('sm-hour').value, 10),
          cron_minute: parseInt(document.getElementById('sm-minute').value, 10),
          run_at_iso: document.getElementById('sm-run-at').value,
          timezone: document.getElementById('sm-tz').value,
          reminder_minutes: parseInt(document.getElementById('sm-reminder').value, 10),
          include_weather: document.getElementById('sm-inc-weather').checked,
          include_pacing: document.getElementById('sm-inc-pacing').checked,
          include_gear: document.getElementById('sm-inc-gear').checked,
        }),
      });
      closeModal('schedule-modal');
      showToast(res.job.last_status_msg || '⏰ 定时天气与日历同步已开启！');
      loadSchedules();
      switchTab('calendar');
    } catch (err) {
      showToast(err.message);
    }
  });

  // Google bind / unbind & ICS copy
  document.getElementById('btn-copy-ics').addEventListener('click', () => copyInput('ics-feed-input'));
  document.getElementById('btn-bind-google').addEventListener('click', async () => {
    if (state.user && !state.user.google_oauth_configured) {
      if (state.plans && state.plans.length) {
        openScheduleModal(state.plans[0].plan_id);
      } else {
        showToast('请先在「全球路线与规划」生成一份行程，即可直接一键添加至 Google 日历或使用右侧 .ics 订阅！');
        switchTab('planner');
      }
      return;
    }
    try {
      const res = await api('/api/google/login_url');
      window.location.href = res.url;
    } catch (err) {
      showToast(err.message);
    }
  });
  document.getElementById('btn-unbind-google').addEventListener('click', async () => {
    await api('/api/google/disconnect', { method: 'POST' });
    const me = await api('/api/me');
    state.user = me.user;
    updateUserChrome();
    showToast('已解除 Google 日历绑定');
  });

  // Settings wizard save
  document.getElementById('wizard-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const payload = {};
    const cid = document.getElementById('wiz-gclient-id').value.trim();
    const csec = document.getElementById('wiz-gclient-secret').value.trim();
    const lkey = document.getElementById('wiz-llm-key').value.trim();
    const wkey = document.getElementById('wiz-windy-key').value.trim();
    const pub = document.getElementById('wiz-public-url').value.trim();
    const cloudClientUrl = document.getElementById('wiz-cloud-client-url').value.trim();
    localStorage.setItem('sp_cloud_server_url', cloudClientUrl);
    if (cid) payload.google_client_id = cid;
    if (csec) payload.google_client_secret = csec;
    if (lkey) payload.llm_api_key = lkey;
    if (wkey) payload.windy_api_key = wkey;
    payload.public_base_url = pub;

    await api('/api/settings/wizard', { method: 'POST', body: JSON.stringify(payload) });
    const me = await api('/api/me');
    state.user = me.user;
    updateUserChrome();
    loadPublicSettings();
    showToast('✅ 系统配置已保存生效！');
  });

  window.addEventListener('resize', () => {
    state.radarChart && state.radarChart.resize();
    state.trendChart && state.trendChart.resize();
    state.elevChart && state.elevChart.resize();
  });

  // Auto-restore saved session
  if (state.token) {
    try {
      const me = await api('/api/me');
      enterAppShell(me);
    } catch (_) {
      logoutToAuthScreen(true);
    }
  }
});
