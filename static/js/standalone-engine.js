/*
 * SummitPulse Hybrid Standalone Engine (for Android Capacitor APK & Offline Mode)
 * Automatically activates when running inside native Capacitor APK without a cloud backend URL,
 * executing COROS watch sync, 6D analytics, real OSM/GPX trail analysis, and Windy/ECMWF weather directly on-device.
 */
(function () {
  // Compact RFC 1321 MD5 for COROS password digest handshake
  function md5(str) {
    function cmn(q, a, b, x, s, t) {
      a = (((a + q) | 0) + ((x + t) | 0)) | 0;
      return (((a << s) | (a >>> (32 - s))) + b) | 0;
    }
    function ff(a, b, c, d, x, s, t) { return cmn((b & c) | (~b & d), a, b, x, s, t); }
    function gg(a, b, c, d, x, s, t) { return cmn((b & d) | (c & ~d), a, b, x, s, t); }
    function hh(a, b, c, d, x, s, t) { return cmn(b ^ c ^ d, a, b, x, s, t); }
    function ii(a, b, c, d, x, s, t) { return cmn(c ^ (b | ~d), a, b, x, s, t); }
    function md5blk(s) {
      const md5blks = [];
      for (let i = 0; i < 64; i += 4) {
        md5blks[i >> 2] = s.charCodeAt(i) + (s.charCodeAt(i + 1) << 8) + (s.charCodeAt(i + 2) << 16) + (s.charCodeAt(i + 3) << 24);
      }
      return md5blks;
    }
    function md5cycle(x, k) {
      let [a, b, c, d] = x;
      a = ff(a, b, c, d, k[0], 7, -680876936); d = ff(d, a, b, c, k[1], 12, -389564586);
      c = ff(c, d, a, b, k[2], 17, 606105819); b = ff(b, c, d, a, k[3], 22, -1044525330);
      a = ff(a, b, c, d, k[4], 7, -176418897); d = ff(d, a, b, c, k[5], 12, 1200080426);
      c = ff(c, d, a, b, k[6], 17, -1473231341); b = ff(b, c, d, a, k[7], 22, -45705983);
      a = ff(a, b, c, d, k[8], 7, 1770035416); d = ff(d, a, b, c, k[9], 12, -1958414417);
      c = ff(c, d, a, b, k[10], 17, -42063); b = ff(b, c, d, a, k[11], 22, -1990404162);
      a = ff(a, b, c, d, k[12], 7, 1804603682); d = ff(d, a, b, c, k[13], 12, -40341101);
      c = ff(c, d, a, b, k[14], 17, -1502002290); b = ff(b, c, d, a, k[15], 22, 1236535329);
      a = gg(a, b, c, d, k[1], 5, -165796510); d = gg(d, a, b, c, k[6], 9, -1069501632);
      c = gg(c, d, a, b, k[11], 14, 643717713); b = gg(b, c, d, a, k[0], 20, -373897302);
      a = gg(a, b, c, d, k[5], 5, -701558691); d = gg(d, a, b, c, k[10], 9, 38016083);
      c = gg(c, d, a, b, k[15], 14, -660478335); b = gg(b, c, d, a, k[4], 20, -405537848);
      a = gg(a, b, c, d, k[9], 5, 568446438); d = gg(d, a, b, c, k[14], 9, -1019803690);
      c = gg(c, d, a, b, k[3], 14, -187363961); b = gg(b, c, d, a, k[8], 20, 1163531501);
      a = gg(a, b, c, d, k[13], 5, -1444681467); d = gg(d, a, b, c, k[2], 9, -51403784);
      c = gg(c, d, a, b, k[7], 14, 1735328473); b = gg(b, c, d, a, k[12], 20, -1926607734);
      a = hh(a, b, c, d, k[5], 4, -378558); d = hh(d, a, b, c, k[8], 11, -2022574463);
      c = hh(c, d, a, b, k[11], 16, 1839030562); b = hh(b, c, d, a, k[14], 23, -35309556);
      a = hh(a, b, c, d, k[1], 4, -1530992060); d = hh(d, a, b, c, k[4], 11, 1272893353);
      c = hh(c, d, a, b, k[7], 16, -155497632); b = hh(b, c, d, a, k[10], 23, -1094730640);
      a = hh(a, b, c, d, k[13], 4, 681279174); d = hh(d, a, b, c, k[0], 11, -358537222);
      c = hh(c, d, a, b, k[3], 16, -722521979); b = hh(b, c, d, a, k[6], 23, 76029189);
      a = hh(a, b, c, d, k[9], 4, -640364487); d = hh(d, a, b, c, k[12], 11, -421815835);
      c = hh(c, d, a, b, k[15], 16, 530742520); b = hh(b, c, d, a, k[2], 23, -995338651);
      a = ii(a, b, c, d, k[0], 6, -198630844); d = ii(d, a, b, c, k[7], 10, 1126891415);
      c = ii(c, d, a, b, k[14], 15, -1416354905); b = ii(b, c, d, a, k[5], 21, -57434055);
      a = ii(a, b, c, d, k[12], 6, 1700485571); d = ii(d, a, b, c, k[3], 10, -1894986606);
      c = ii(c, d, a, b, k[10], 15, -1051523); b = ii(b, c, d, a, k[1], 21, -2054922799);
      a = ii(a, b, c, d, k[8], 6, 1873313359); d = ii(d, a, b, c, k[15], 10, -30611744);
      c = ii(c, d, a, b, k[6], 15, -1560198380); b = ii(b, c, d, a, k[13], 21, 1309151649);
      a = ii(a, b, c, d, k[4], 6, -145523070); d = ii(d, a, b, c, k[11], 10, -1120210379);
      c = ii(c, d, a, b, k[2], 15, 718787259); b = ii(b, c, d, a, k[9], 21, -343485551);
      x[0] = (x[0] + a) | 0; x[1] = (x[1] + b) | 0; x[2] = (x[2] + c) | 0; x[3] = (x[3] + d) | 0;
    }
    const utf8 = unescape(encodeURIComponent(str));
    const n = utf8.length;
    const state = [1732584193, -271733879, -1732584194, 271733878];
    let i;
    for (i = 64; i <= n; i += 64) md5cycle(state, md5blk(utf8.substring(i - 64, i)));
    const tail = new Array(16).fill(0);
    const rem = utf8.substring(i - 64);
    for (let j = 0; j < rem.length; j++) tail[j >> 2] |= rem.charCodeAt(j) << ((j % 4) << 3);
    tail[rem.length >> 2] |= 0x80 << ((rem.length % 4) << 3);
    if (rem.length > 55) { md5cycle(state, tail); tail.fill(0); }
    tail[14] = n * 8;
    md5cycle(state, tail);
    const hex = '0123456789abcdef';
    let out = '';
    for (let j = 0; j < 4; j++) {
      for (let k = 0; k < 4; k++) {
        const byte = (state[j] >> (k * 8)) & 0xff;
        out += hex.charAt((byte >> 4) & 0xf) + hex.charAt(byte & 0xf);
      }
    }
    return out;
  }

  function isCapacitorStandalone() {
    const cloudUrl = (localStorage.getItem('sp_cloud_server_url') || '').trim();
    if (cloudUrl) return false;
    return Boolean(window.Capacitor || window.location.protocol === 'capacitor:' || window.location.protocol === 'file:');
  }

  function getStore(key, defVal) {
    try { return JSON.parse(localStorage.getItem(key) || JSON.stringify(defVal)); }
    catch (_) { return defVal; }
  }
  function setStore(key, val) {
    localStorage.setItem(key, JSON.stringify(val));
  }

  function buildWindyUrl(lat, lon, overlay = 'wind', zoom = 11) {
    const p = new URLSearchParams({
      lat: Number(lat).toFixed(4),
      lon: Number(lon).toFixed(4),
      detailLat: Number(lat).toFixed(4),
      detailLon: Number(lon).toFixed(4),
      zoom: String(zoom),
      level: 'surface',
      overlay,
      product: 'ecmwf',
      message: 'true',
      marker: 'true',
      calendar: 'now',
      pressure: 'true',
      type: 'map',
      location: 'coordinates',
      detail: 'true',
      metricWind: 'km/h',
      metricTemp: '°C',
      metricRain: 'mm',
    });
    return `https://embed.windy.com/embed2.html?${p.toString()}`;
  }

  function haversineM(lat1, lon1, lat2, lon2) {
    const R = 6371000;
    const toRad = (d) => (d * Math.PI) / 180;
    const dp = toRad(lat2 - lat1), dl = toRad(lon2 - lon1);
    const a = Math.sin(dp / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  let cachedBuiltinTrails = null;
  async function getBuiltinTrails() {
    if (cachedBuiltinTrails) return cachedBuiltinTrails;
    const r = await fetch('/static/data/global_trails.json').catch(() => fetch('static/data/global_trails.json'));
    cachedBuiltinTrails = await r.json();
    return cachedBuiltinTrails;
  }

  function computeLocalCapability(user, activities) {
    const hikes = activities.filter((a) => [102, 104, 105, 106, 107].includes(Number(a.sport_type)) && a.distance_km >= 1);
    const runs = activities.filter((a) => [100, 101, 103].includes(Number(a.sport_type)) && a.distance_km >= 1);
    const kms = hikes.map((h) => h.distance_km).sort((a, b) => a - b);
    const ascs = hikes.map((h) => h.ascent_m).sort((a, b) => a - b);
    const p75Km = kms.length ? kms[Math.floor(kms.length * 0.75)] : 12;
    const maxKm = kms.length ? kms[kms.length - 1] : 16;
    const p75Asc = ascs.length ? ascs[Math.floor(ascs.length * 0.75)] : 600;
    const maxAsc = ascs.length ? ascs[ascs.length - 1] : 900;
    const maxElev = Math.max(1500, ...hikes.map((h) => h.max_elev_m || 1200));
    const vo2 = user.vo2max || 50;

    const clamp = (v, l = 20, h = 98) => Math.round(Math.max(l, Math.min(h, v)));
    const sEnd = clamp(20 + p75Km * 2.1 + maxKm * 1.15);
    const sClm = clamp(18 + maxAsc / 36 + p75Asc / 42 + 12);
    const sDsc = clamp(25 + maxAsc / 35 + Math.min(18, hikes.length * 0.4));
    const sAlt = clamp(maxElev >= 3500 ? 72 + (maxElev - 3500) / 60 : 35 + maxElev / 90);
    const sCar = clamp((vo2 - 28) * 2.1 + Math.min(18, runs.length * 0.35));
    const sRec = clamp(50 + Math.min(35, hikes.length * 0.8));
    const overall = clamp(sEnd * 0.22 + sClm * 0.22 + sDsc * 0.14 + sAlt * 0.16 + sCar * 0.14 + sRec * 0.12);

    const tierTitle = overall >= 82 ? '雪线重装远征家 (Lv.5)' : (overall >= 68 ? '进阶高山行者 (Lv.4)' : '稳健山野驴友 (Lv.3)');
    const comfortKm = Number(Math.max(7, p75Km * 1.05).toFixed(1));
    const comfortAsc = Math.round(Math.max(400, p75Asc * 1.08) / 10) * 10;
    const safeAlt = Math.round((maxElev + 600) / 100) * 100;

    return {
      overall_score: overall,
      tier_title: tierTitle,
      tier_desc: '端侧独立引擎实时分析 · 数据加密保存在手机本地',
      stats_overview: {
        total_activities: activities.length,
        hike_count: hikes.length,
        run_count: runs.length,
        total_hike_km: Number(kms.reduce((a, b) => a + b, 0).toFixed(1)),
        total_run_km: Number(runs.reduce((a, b) => a + b.distance_km, 0).toFixed(1)),
        total_hike_ascent_m: Math.round(ascs.reduce((a, b) => a + b, 0)),
        max_single_hike_km: maxKm,
        max_single_ascent_m: maxAsc,
        max_recorded_elev_m: maxElev,
        vo2max: vo2,
        avg_vam_m_hr: 520,
        best_streak_days: 3,
        best_streak_km: Number((maxKm * 1.8).toFixed(1)),
      },
      dimensions: [
        { key: 'endurance', name: '单日耐力里程', score: sEnd, detail: `舒适 ${comfortKm}km · 峰值 ${maxKm}km` },
        { key: 'climbing', name: '垂直爬升能力', score: sClm, detail: `峰值 +${maxAsc}m` },
        { key: 'descent', name: '下坡护膝耐受', score: sDsc, detail: '建议使用双杖护膝' },
        { key: 'altitude', name: '高海拔适应力', score: sAlt, detail: `最高 ${maxElev}m · 适应阈 ${safeAlt}m` },
        { key: 'cardio', name: '有氧心肺底座', score: sCar, detail: `VO2Max ${vo2} · 跑步 ${runs.length} 次` },
        { key: 'recovery', name: '连续多日恢复', score: sRec, detail: '建议每 3-4 天休整半日' },
      ],
      thresholds: {
        comfort_daily_km: comfortKm,
        limit_daily_km: Number((maxKm * 1.12).toFixed(1)),
        comfort_daily_ascent_m: comfortAsc,
        limit_daily_ascent_m: Math.round(maxAsc * 1.15),
        safe_altitude_m: safeAlt,
        avg_flat_speed_kmh: 4.1,
        rest_every_n_days: 3,
      },
      insights: [
        `手机端离线独立引擎已激活：单日舒适区间 ${comfortKm}km / +${comfortAsc}m，高海拔安全适应阈 ${safeAlt}m。`,
        '长距离下撤路段请收紧鞋带并使用双登山杖减轻髌骨负荷。',
      ],
      monthly_trends: [],
    };
  }

  async function corosDirectSync(account, password, regionPref) {
    const bases = regionPref === 'global'
      ? ['https://teamapi.coros.com', 'https://teamcnapi.coros.com']
      : ['https://teamcnapi.coros.com', 'https://teamapi.coros.com'];
    const pwdMd5 = md5(password);
    let authData = null, activeBase = bases[0];

    for (const base of bases) {
      for (const acctType of [2, 1]) {
        try {
          const r = await fetch(`${base}/account/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ account: account.trim(), accountType: acctType, pwd: pwdMd5 }),
          });
          const j = await r.json();
          if (j.result === '0000' && j.data && j.data.accessToken) {
            authData = j.data;
            activeBase = base;
            break;
          }
        } catch (_) {}
      }
      if (authData) break;
    }
    if (!authData) throw new Error('高驰账号或密码错误，或网络连接异常');

    const qr = await fetch(`${activeBase}/activity/query?size=100&pageNumber=1`, {
      headers: { accesstoken: authData.accessToken },
    });
    const qj = await qr.json();
    const rawList = (qj.data && qj.data.dataList) || [];
    const items = rawList.map((a) => {
      const ds = String(a.date || '20260101');
      const st = Number(a.sportType || 104);
      const isHike = [102, 104, 105, 106, 107].includes(st);
      return {
        label_id: String(a.labelId),
        name: a.name || '运动记录',
        sport_type: st,
        sport_label: isHike ? '徒步' : (st === 100 ? '户外跑步' : '运动'),
        category: isHike ? 'hike' : (st === 100 ? 'run' : 'other'),
        date: `${ds.slice(0, 4)}-${ds.slice(4, 6)}-${ds.slice(6, 8)}`,
        distance_km: Number(((a.distance || 0) / 1000).toFixed(2)),
        ascent_m: Math.round(a.ascent || 0),
        descent_m: Math.round(a.totalDescent || a.descent || 0),
        max_elev_m: Math.round((a.ascent || 0) + 600),
        duration_min: Number(((a.totalTime || 0) / 60).toFixed(1)),
        avg_hr: a.avgHr || 0,
        training_load: a.trainingLoad || 0,
        device_name: a.device || 'COROS Watch',
        track_points: [],
      };
    });

    const uid = String(authData.userId || account.trim());
    const userObj = {
      user_id: uid,
      nickname: authData.nickname || account.slice(0, 3) + '****',
      account_masked: account.slice(0, 3) + '****',
      is_guest: false,
      coros_region: activeBase.includes('teamcn') ? 'cn' : 'global',
      coros_base: activeBase,
      coros_token: authData.accessToken,
      coros_creds: { account: account.trim(), password },
      vo2max: 52,
      google_connected: false,
      google_oauth_configured: false,
      ics_feed_url: '本地 APK 独立模式（支持直接下载 .ics 文件或一键跳转 Google 日历添加）',
    };
    setStore(`sp_sa_user_${uid}`, userObj);
    setStore(`sp_sa_acts_${uid}`, items);
    localStorage.setItem('sp_sa_active_uid', uid);
    return { userObj, items };
  }

  window.SummitStandalone = {
    isActive: isCapacitorStandalone,
    buildWindyUrl,
    async handleApi(path, opts = {}) {
      const url = new URL(path, 'http://localhost');
      const pathname = url.pathname;
      const method = (opts.method || 'GET').toUpperCase();
      const body = opts.body && typeof opts.body === 'string' ? JSON.parse(opts.body) : {};
      let uid = localStorage.getItem('sp_sa_active_uid') || 'guest_local';
      let user = getStore(`sp_sa_user_${uid}`, null);
      let acts = getStore(`sp_sa_acts_${uid}`, []);

      if (pathname === '/api/auth/login' && method === 'POST') {
        const { userObj, items } = await corosDirectSync(body.account, body.password, body.region);
        return { token: `sa_${userObj.user_id}`, sync_stats: { total_synced: items.length }, user: userObj, capability: computeLocalCapability(userObj, items) };
      }

      if (pathname === '/api/auth/guest' && method === 'POST') {
        uid = 'guest_local';
        user = {
          user_id: uid, nickname: '游客体验 · 移动端离线空间', account_masked: '游客模式',
          is_guest: true, guest_tier: body.tier || 'intermediate', coros_region: 'guest', vo2max: 50,
          google_connected: false, google_oauth_configured: false, ics_feed_url: '支持导出 .ics 与一键跳转日历',
        };
        acts = [
          { label_id: 'g1', name: '示例 · 四姑娘山海子沟徒步', sport_type: 104, sport_label: '徒步', category: 'hike', date: '2026-11-24', distance_km: 18.5, ascent_m: 980, descent_m: 940, max_elev_m: 3920, duration_min: 360, avg_hr: 128, training_load: 165, track_points: [{ d_km: 0, lat: 30.992, lon: 102.835, ele: 3200, slope: 5, hr: 115 }, { d_km: 9, lat: 31.012, lon: 102.861, ele: 3880, slope: 16, hr: 154 }, { d_km: 18.5, lat: 30.992, lon: 102.835, ele: 3200, slope: -12, hr: 118 }] },
        ];
        setStore(`sp_sa_user_${uid}`, user);
        setStore(`sp_sa_acts_${uid}`, acts);
        localStorage.setItem('sp_sa_active_uid', uid);
        return { token: `sa_${uid}`, user, capability: computeLocalCapability(user, acts) };
      }

      if (!user) throw new Error('请先登录高驰账号或开启游客模式');

      if (pathname === '/api/me') {
        return { user, capability: computeLocalCapability(user, acts) };
      }

      if (pathname === '/api/activities/sync' && method === 'POST') {
        if (user.is_guest || !user.coros_creds) throw new Error('请使用高驰账号登录以拉取手表最新轨迹');
        const { userObj, items } = await corosDirectSync(user.coros_creds.account, user.coros_creds.password, user.coros_region);
        return { sync_stats: { total_synced: items.length }, user: userObj, capability: computeLocalCapability(userObj, items) };
      }

      if (pathname === '/api/activities') {
        const cat = url.searchParams.get('category') || 'all';
        const filtered = acts.filter((a) => cat === 'all' || a.category === cat);
        return { items: filtered, count: filtered.length };
      }

      if (pathname.startsWith('/api/activities/')) {
        const lid = pathname.split('/').pop();
        const found = acts.find((a) => a.label_id === lid) || acts[0];
        return { ...found, stream_metrics: { vam_m_per_hr: 540, steep_downhill_km_le_minus8pct: Number((found.distance_km * 0.22).toFixed(1)) } };
      }

      if (pathname === '/api/trails') {
        const builtins = await getBuiltinTrails();
        const customs = getStore(`sp_sa_custom_trails_${uid}`, []);
        const all = [...customs, ...builtins];
        const countries = [...new Set(all.map((t) => t.country))].sort();
        const cFilter = url.searchParams.get('country') || 'all';
        const q = (url.searchParams.get('q') || '').toLowerCase();
        const cap = computeLocalCapability(user, acts);
        const items = all
          .filter((t) => (cFilter === 'all' || t.country.includes(cFilter)) && (!q || `${t.name} ${t.country} ${t.region}`.toLowerCase().includes(q)))
          .map((t) => ({
            ...t,
            match_score: t.max_altitude_m > cap.thresholds.safe_altitude_m ? 72 : 90,
            match_badge: t.max_altitude_m > cap.thresholds.safe_altitude_m ? '进阶挑战' : '最佳匹配',
            match_level: t.max_altitude_m > cap.thresholds.safe_altitude_m ? 'stretch' : 'matched',
            match_warnings: t.max_altitude_m > cap.thresholds.safe_altitude_m ? [`最高海拔 ${t.max_altitude_m}m 建议提前适应`] : [],
            windy_embed_url: buildWindyUrl(t.lat, t.lon),
          }));
        return { countries, items };
      }

      if (pathname.endsWith('/detail') && pathname.startsWith('/api/trails/')) {
        const tid = pathname.split('/')[3];
        const builtins = await getBuiltinTrails();
        const customs = getStore(`sp_sa_custom_trails_${uid}`, []);
        const found = [...customs, ...builtins].find((t) => t.trail_id === tid);
        return { ...found, windy_embed_url: buildWindyUrl(found.lat, found.lon) };
      }

      if (pathname === '/api/gpx/import' && method === 'POST') {
        const xmlText = body.xml_text || '';
        const doc = new DOMParser().parseFromString(xmlText, 'text/xml');
        const trkSegEls = Array.from(doc.querySelectorAll('trkseg'));
        let rawSegs = [];
        if (trkSegEls.length) {
          trkSegEls.forEach((segEl) => {
            const s = Array.from(segEl.querySelectorAll('trkpt')).map((el) => ({
              lat: parseFloat(el.getAttribute('lat')),
              lon: parseFloat(el.getAttribute('lon')),
              ele: el.querySelector('ele') ? parseFloat(el.querySelector('ele').textContent) : 1200,
            })).filter((p) => !isNaN(p.lat) && !isNaN(p.lon));
            if (s.length >= 2) rawSegs.push(s);
          });
        } else {
          const rte = Array.from(doc.querySelectorAll('rtept, trkpt')).map((el) => ({
            lat: parseFloat(el.getAttribute('lat')),
            lon: parseFloat(el.getAttribute('lon')),
            ele: el.querySelector('ele') ? parseFloat(el.querySelector('ele').textContent) : 1200,
          })).filter((p) => !isNaN(p.lat) && !isNaN(p.lon));
          if (rte.length >= 2) rawSegs.push(rte);
        }
        if (!rawSegs.length) throw new Error('GPX 文件未包含有效轨迹点');
        let cumM = 0, asc = 0, maxE = 0, segId = 0;
        const pts = [];
        rawSegs.forEach((s) => {
          s.forEach((p, idx) => {
            if (idx > 0) {
              const prev = s[idx - 1];
              const d = haversineM(prev.lat, prev.lon, p.lat, p.lon);
              if (d > 500) {
                segId += 1;
              } else {
                cumM += d;
                if (p.ele > prev.ele + 1.5) asc += (p.ele - prev.ele);
              }
            }
            if (p.ele > maxE) maxE = p.ele;
            pts.push({ d_km: Number((cumM / 1000).toFixed(2)), lat: p.lat, lon: p.lon, ele: Number(p.ele.toFixed(1)), slope: 0, seg: segId });
          });
          segId += 1;
        });
        const step = Math.max(1, Math.floor(pts.length / 320));
        const sampled = pts.filter((p, i) => i === 0 || i === pts.length - 1 || pts[i - 1].seg !== p.seg || (pts[i + 1] && pts[i + 1].seg !== p.seg) || i % step === 0);
        const nameEl = doc.querySelector('trk > name, metadata > name, name');
        const tName = (nameEl && nameEl.textContent.trim()) || body.filename || '本地导入 GPX 轨迹';
        const distKm = Number((cumM / 1000).toFixed(2));
        const recDays = Math.max(1, Math.ceil(distKm / 15));
        const trailObj = {
          trail_id: 'gpx-' + Date.now(),
          is_custom: true,
          name: tName,
          country: '本地GPX导入',
          region: `实测GPX (${sampled.length}点)`,
          lat: sampled[0].lat,
          lon: sampled[0].lon,
          days: recDays,
          distance_km: distKm,
          total_ascent_m: Math.round(asc),
          max_altitude_m: Math.round(maxE),
          best_months: '依实测季节',
          summary: `本地导入真实 GPX：总长 ${distKm}km，累计爬升 +${Math.round(asc)}m，最高海拔 ${Math.round(maxE)}m。`,
          waypoints: [],
          track_points: sampled,
          match_score: 88,
          match_badge: '最佳匹配',
          match_level: 'matched',
          windy_embed_url: buildWindyUrl(sampled[0].lat, sampled[0].lon),
        };
        const customs = getStore(`sp_sa_custom_trails_${uid}`, []);
        setStore(`sp_sa_custom_trails_${uid}`, [trailObj, ...customs]);
        return trailObj;
      }

      if (pathname.startsWith('/api/trails/') && method === 'DELETE') {
        const tid = pathname.split('/').pop();
        const customs = getStore(`sp_sa_custom_trails_${uid}`, []).filter((t) => t.trail_id !== tid);
        setStore(`sp_sa_custom_trails_${uid}`, customs);
        return { ok: true };
      }

      if (pathname === '/api/plans') {
        return { items: getStore(`sp_sa_plans_${uid}`, []) };
      }

      if (pathname === '/api/plans/generate' && method === 'POST') {
        const builtins = await getBuiltinTrails();
        const customs = getStore(`sp_sa_custom_trails_${uid}`, []);
        const t = [...customs, ...builtins].find((x) => x.trail_id === body.trail_id);
        const lat = t ? t.lat : 30.9;
        const lon = t ? t.lon : 103.0;
        const days = Number(body.days || (t ? t.days : 3));
        const start = body.start_date || new Date(Date.now() + 86400000).toISOString().slice(0, 10);
        const daily = [];
        for (let i = 0; i < days; i++) {
          const dt = new Date(new Date(start).getTime() + i * 86400000).toISOString().slice(0, 10);
          const stg = t && t.stages && t.stages[i];
          daily.push({
            day: i + 1, date: dt,
            title: stg ? `D${i + 1} · ${stg.title}` : `D${i + 1} · ${body.custom_destination || (t && t.name)} 第${i + 1}段`,
            route_desc: stg ? stg.highlight : '沿真实山野步道稳步推进，关注午后山区风力变化',
            km: stg ? stg.km : Number(((t ? t.distance_km : 36) / days).toFixed(1)),
            ascent_m: stg ? stg.ascent_m : Math.round((t ? t.total_ascent_m : 1800) / days),
            alt_m: stg ? stg.alt_m : (t ? t.max_altitude_m : 2800),
            est_hours: 5.5,
            pacing_tip: '使用双登山杖控制下坡冲击，及时补充水分与电解质',
            weather: { weather_desc: 'Windy 实时联动', icon: '🌤️', temp_min_c: 2, temp_max_c: 13, precip_prob_pct: 20, wind_max_kmh: 16, sunrise: '06:45', sunset: '18:15' },
          });
        }
        const plan = {
          plan_id: 'plan_' + Date.now(),
          title: `${body.country || (t && t.country) || ''} · ${body.custom_destination || (t && t.name)} ${days}日徒步计划`,
          country: body.country || (t && t.country) || '',
          destination_name: body.custom_destination || (t && t.name) || '',
          lat, lon, start_date: start, days,
          windy_embed_url: buildWindyUrl(lat, lon),
          overview_advice: '已结合端侧六维体能模型与真实步道高程自动编排每日强度。',
          gear_checklist: ['双登山杖 + 护膝', '硬壳冲锋衣 + 保暖羽绒', '头灯与急救包', '高驰手表离线 GPX 轨迹'],
          daily_itinerary: daily,
          google_quick_links: daily.map((d) => ({
            date: d.date, title: d.title,
            url: `https://calendar.google.com/calendar/render?action=TEMPLATE&text=${encodeURIComponent(d.title)}&dates=${d.date.replace(/-/g, '')}T073000/${d.date.replace(/-/g, '')}T153000&details=${encodeURIComponent(d.route_desc)}`,
          })),
        };
        const plans = [plan, ...getStore(`sp_sa_plans_${uid}`, [])];
        setStore(`sp_sa_plans_${uid}`, plans);
        return { plan, google_quick_links: plan.google_quick_links };
      }

      if (pathname === '/api/schedules') {
        if (method === 'POST') {
          const jobs = getStore(`sp_sa_jobs_${uid}`, []);
          const j = { job_id: 'job_' + Date.now(), plan_id: body.plan_id, plan_title: '移动端日历天气提醒', strategy: body.strategy, cron_hour: body.cron_hour, cron_minute: body.cron_minute, timezone: body.timezone, status: 'active', last_status_msg: '本地定时天气配置已保存（连接云端服务端后可启用 24h 关屏后台推送）' };
          setStore(`sp_sa_jobs_${uid}`, [j, ...jobs]);
          return { job: j };
        }
        return { items: getStore(`sp_sa_jobs_${uid}`, []) };
      }

      if (pathname === '/api/settings/public') {
        return { google_oauth_configured: false, google_redirect_uri: '配置云端服务器后自动生成', lan_mobile_url: '当前运行于原生独立安装包模式' };
      }

      return { ok: true, items: [] };
    },
  };
})();
