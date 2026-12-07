// rain-radar: פרוקסי למכ"ם השירות המטאורולוגי (IMS) עבור אפליקציית rain-alert.
// GET /radar          -> JSON: התמונה האחרונה ותמונה מלפני ~20 דק' (cache דקה)
// GET /img/<ts>.png   -> תמונת המכ"ם עצמה, עם CORS (cache יום, התמונה לא משתנה)
// GET /station?id=IBUSTA11 -> תצפית נוכחית מתחנת WU (המפתח נשמר כ-secret בשם WU_KEY, לא בקוד)
// אין צורך ב-cron: כל בקשה מהאפליקציה מביאה את התמונה הכי חדשה שקיימת.

const BASE = 'https://ims.gov.il/sites/default/files/ims_data/map_images/IMSRadar4GIS/IMSRadar4GIS_';
const HDRS = { 'User-Agent': 'Mozilla/5.0 (rain-alert personal app)', 'Referer': 'https://ims.gov.il/he/RadarSatellite' };
// גבולות התמונה כפי שמוגדרים באתר השירות (זהה ל-radar_ims.py)
const BOUNDS = { n: 34.5318966003582659, e: 37.864813247553009, s: 29.4468656950938161, w: 31.7662931774178858 };
const STEP = 5 * 60000;
// תחנות WU מותרות בלבד, כדי שאף אחד לא ישתמש במפתח לתחנות אחרות
const STATIONS = ['IBUSTA11', 'IACRE5', 'ISHAVE3'];
const CORS = { 'Access-Control-Allow-Origin': '*' };

const fmt = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Jerusalem', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
// epoch -> YYYYMMDDHHMM לפי שעון ישראל (כך נקראים הקבצים ב-IMS)
function tsOf(ms) {
  const p = Object.fromEntries(fmt.formatToParts(new Date(ms)).map(x => [x.type, x.value]));
  return p.year + p.month + p.day + p.hour + p.minute;
}

function imsFetch(ts) {
  return fetch(BASE + ts + '_0.png', {
    headers: HDRS,
    cf: { cacheEverything: true, cacheTtlByStatus: { '200-299': 86400, '404': 60, '500-599': 0 } },
  });
}

async function exists(ts) {
  try {
    const r = await imsFetch(ts);
    const ok = r.ok && (r.headers.get('content-type') || '').includes('image');
    await r.body?.cancel();
    return ok;
  } catch { return false; }
}

async function findLatest() {
  const t0 = Math.floor(Date.now() / STEP) * STEP;
  // בודקים את 8 החריצים האחרונים (40 דק') במקביל, ולוקחים את החדש ביותר שקיים
  const slots = Array.from({ length: 8 }, (_, i) => t0 - i * STEP);
  const ok = await Promise.all(slots.map(t => exists(tsOf(t))));
  const i = ok.indexOf(true);
  if (i < 0) return null;
  const last = slots[i];
  let prev = null;
  for (const back of [20, 15, 25, 30]) {
    const t = last - back * 60000;
    if (await exists(tsOf(t))) { prev = t; break; }
  }
  return { last, prev };
}

function json(obj, status, maxAge) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { ...CORS, 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': `public, max-age=${maxAge}` },
  });
}

export default {
  async fetch(req, env, ctx) {
    if (req.method === 'OPTIONS') return new Response(null, { headers: { ...CORS, 'Access-Control-Allow-Methods': 'GET' } });
    const url = new URL(req.url);
    const origin = url.origin;

    const m = url.pathname.match(/^\/img\/(\d{12})\.png$/);
    if (m) {
      const r = await imsFetch(m[1]);
      if (!r.ok) return new Response('not found', { status: 404, headers: CORS });
      return new Response(r.body, {
        headers: { ...CORS, 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400, immutable' },
      });
    }

    if (url.pathname === '/station') {
      const id = (url.searchParams.get('id') || '').toUpperCase();
      if (!STATIONS.includes(id)) return json({ error: 'unknown station' }, 400, 300);
      if (!env.WU_KEY) return json({ error: 'WU_KEY secret missing' }, 500, 30);
      const cache = caches.default;
      const key = new Request(origin + '/station?id=' + id);
      const hit = await cache.match(key);
      if (hit) return hit;
      const r = await fetch('https://api.weather.com/v2/pws/observations/current?stationId=' + id +
        '&format=json&units=m&numericPrecision=decimal&apiKey=' + env.WU_KEY);
      // גם תשובת "לא משדרת" נשמרת 5 דק', כדי לא לשרוף מכסה
      const res = r.status === 204 ? json({ error: 'offline' }, 404, 300)
        : !r.ok ? json({ error: 'wu http ' + r.status }, 502, 30)
        : new Response(await r.text(), {
            headers: { ...CORS, 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'public, max-age=300' }, // 5 דק': מכסת WU היא 1,500 קריאות ביום
          });
      if (!r.ok) return res; // 204 נחשב ok ונשמר
      ctx.waitUntil(cache.put(key, res.clone()));
      return res;
    }

    if (url.pathname === '/radar') {
      const cache = caches.default;
      const key = new Request(origin + '/radar');
      const hit = await cache.match(key);
      if (hit) return hit;
      const f = await findLatest();
      if (!f) return json({ error: 'no IMS radar image in the last 40 minutes' }, 503, 30);
      const out = {
        source: 'IMS', bounds: BOUNDS,
        time: new Date(f.last).toISOString(), img: `${origin}/img/${tsOf(f.last)}.png`,
      };
      if (f.prev) { out.prevTime = new Date(f.prev).toISOString(); out.prevImg = `${origin}/img/${tsOf(f.prev)}.png`; }
      const res = json(out, 200, 60);
      ctx.waitUntil(cache.put(key, res.clone()));
      return res;
    }

    return new Response('rain-radar: /radar, /station', { headers: CORS });
  },
};
