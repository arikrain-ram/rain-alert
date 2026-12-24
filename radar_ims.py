#!/usr/bin/env python3
"""מכ"ם השירות המטאורולוגי -> radar.json: מסכת גשם דחוסה לתמונה האחרונה ולתמונה מלפני ~20 דק'.
רץ ב-GitHub Actions. שמות הקבצים לפי שעון ישראל, תמונה כל 5 דקות."""
import io, json, sys, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from PIL import Image

TZ = ZoneInfo("Asia/Jerusalem")
BASE = "https://ims.gov.il/sites/default/files/ims_data/map_images/IMSRadar4GIS/IMSRadar4GIS_{}_0.png"
# גבולות התמונה כפי שמוגדרים באתר השירות (radar-satellite.events.js)
BOUNDS = {"n": 34.5318966003582659, "e": 37.864813247553009, "s": 29.4468656950938161, "w": 31.7662931774178858}
PUBLISHED = "https://raw.githubusercontent.com/arikrain-ram/rain-alert/data/radar.json"
MAX_GAP_H = 6   # תקלה רגעית אצל השירות לא מכשילה את הריצה (ולא שולחת מייל); רק נתק ארוך מזה
HDRS = {"User-Agent": "Mozilla/5.0 (rain-alert personal app)", "Referer": "https://ims.gov.il/he/RadarSatellite"}


def fetch(ts):
    req = urllib.request.Request(BASE.format(ts.strftime("%Y%m%d%H%M")), headers=HDRS)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return Image.open(io.BytesIO(r.read())).convert("RGBA")
    except Exception:
        return None


def mask_runs(img):
    w, h = img.size
    px = img.load()
    rows = []
    for y in range(h):
        runs, x0 = [], None
        for x in range(w):
            r, g, b, a = px[x, y]
            rain = a >= 128 and (max(r, g, b) - min(r, g, b)) >= 60
            if rain and x0 is None:
                x0 = x
            elif not rain and x0 is not None:
                runs += [x0, x - 1]; x0 = None
        if x0 is not None:
            runs += [x0, w - 1]
        if runs:
            rows.append([y] + runs)
    return rows


def backup_age_hours():
    """גיל radar.json האחרון שפורסם בענף data, בשעות. None אם לא ניתן לקרוא."""
    try:
        with urllib.request.urlopen(PUBLISHED, timeout=15) as r:
            t = datetime.fromisoformat(json.load(r)["time"])
        return (datetime.now(TZ) - t).total_seconds() / 3600
    except Exception:
        return None


def main():
    t = datetime.now(TZ).replace(second=0, microsecond=0)
    t -= timedelta(minutes=t.minute % 5)
    last = None
    for _ in range(8):                                   # עד 40 דק' אחורה
        img = fetch(t)
        if img is not None:
            last = (t, img); break
        t -= timedelta(minutes=5)
    if not last:
        age = backup_age_hours()
        if age is not None and age < MAX_GAP_H:
            print(f'::warning::אין תמונת מכ"ם מהשירות המטאורולוגי, הגיבוי האחרון מלפני {age:.1f} שעות')
            return
        print('::error::אין תמונת מכ"ם מהשירות המטאורולוגי, והגיבוי ישן או לא קריא'); sys.exit(1)
    prev = None
    for back in (20, 15, 25, 30):
        pt = last[0] - timedelta(minutes=back)
        img = fetch(pt)
        if img is not None:
            prev = (pt, img); break
    out = {"source": "IMS", "bounds": BOUNDS, "w": last[1].size[0], "h": last[1].size[1],
           "time": last[0].isoformat(), "runs": mask_runs(last[1])}
    if prev:
        out["prevTime"] = prev[0].isoformat()
        out["prevRuns"] = mask_runs(prev[1])
    with open("radar.json", "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print('מכ"ם', last[0].strftime("%H:%M"), "קודם", prev[0].strftime("%H:%M") if prev else "-", "שורות גשם", len(out["runs"]))


if __name__ == "__main__":
    main()
