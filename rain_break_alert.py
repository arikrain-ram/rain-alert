#!/usr/bin/env python3
"""התראת הפוגת גשם – בוסתן הגליל.

רץ כל 15 דק' ב-GitHub Actions, מושך תחזית שעתית מ-Open-Meteo,
ושולח פוש לטלפון דרך ntfy.sh כשהפוגת גשם מתחילה בעוד ~LEAD_MIN דקות.
ללא ספריות חיצוניות.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Jerusalem")
LAT, LON = 32.943, 35.088
WET_MM = 0.2                                        # מ"מ לשעה – מעל זה השעה גשומה
MIN_BREAK = int(os.environ.get("MIN_BREAK_MIN", "60"))
LEAD = int(os.environ.get("LEAD_MIN", "30"))
SLACK = 10                                          # מרווח לעיכובי הריצה של GitHub
QUIET_FROM, QUIET_TO = 21, 5                        # לא שולחים 21:00–05:00
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
STATE_FILE = os.path.join(".state", "notified.json")
HOUR = timedelta(hours=1)


def fetch():
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           "&hourly=precipitation,precipitation_probability"
           "&timezone=Asia%2FJerusalem&forecast_days=2")
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)["hourly"]


def analyze(h, now):
    """ערך שעתי ב-HH:00 = גשם בשעה שהסתיימה (HH-1 עד HH)."""
    horizon = now + timedelta(hours=24)
    slots = []
    probs = h.get("precipitation_probability") or [None] * len(h["time"])
    for t, mm, p in zip(h["time"], h["precipitation"], probs):
        end = datetime.fromisoformat(t).replace(tzinfo=TZ)
        start = end - HOUR
        if end <= now - HOUR or mm is None:
            continue
        if start >= horizon:
            break
        slots.append({"start": start, "end": end, "wet": mm >= WET_MM, "p": p})

    runs = []
    for s in slots:
        if runs and runs[-1]["wet"] == s["wet"] and runs[-1]["end"] == s["start"]:
            runs[-1]["end"] = s["end"]
            if s["p"] is not None:
                runs[-1]["maxP"] = max(runs[-1]["maxP"] or 0, s["p"])
        else:
            runs.append({"start": s["start"], "end": s["end"], "wet": s["wet"], "maxP": s["p"]})

    breaks = []
    for i in range(1, len(runs)):
        r = runs[i]
        if r["wet"] or not runs[i - 1]["wet"] or r["end"] <= now:
            continue
        is_open = not (i + 1 < len(runs) and runs[i + 1]["wet"])
        dur = (r["end"] - max(r["start"], now)).total_seconds() / 60
        if not is_open and dur < MIN_BREAK:
            continue
        breaks.append({"start": r["start"], "end": r["end"], "dur": dur,
                       "open": is_open, "maxP": r["maxP"]})
    return breaks


def radar_raining(lat=LAT, lon=LON, radius_km=5):
    """מכ"ם RainViewer: האם יורד גשם בטווח radius_km מהמיקום. None אם אין נתון."""
    try:
        import io, math
        from PIL import Image
        with urllib.request.urlopen("https://api.rainviewer.com/public/weather-maps.json", timeout=20) as r:
            meta = json.load(r)
        last = meta["radar"]["past"][-1]
        age_min = (datetime.now(TZ).timestamp() - last["time"]) / 60
        if age_min > 40:
            print(f"מכ\"ם ישן ({age_min:.0f} דק') – מתעלם")
            return None
        z, n = 7, 2 ** 7
        latr = math.radians(lat)
        xt = (lon + 180) / 360 * n
        yt = (1 - math.log(math.tan(latr) + 1 / math.cos(latr)) / math.pi) / 2 * n
        X, Y = int(xt), int(yt)
        px, py = int((xt - X) * 256), int((yt - Y) * 256)
        url = f"{meta['host']}{last['path']}/256/{z}/{X}/{Y}/2/0_0.png"
        with urllib.request.urlopen(url, timeout=20) as r:
            img = Image.open(io.BytesIO(r.read())).convert("RGBA")
        km_px = 40075 * math.cos(latr) / (256 * n)
        rad = max(1, int(radius_km / km_px))
        for y in range(max(0, py - rad), min(256, py + rad + 1)):
            for x in range(max(0, px - rad), min(256, px + rad + 1)):
                if math.hypot(x - px, y - py) > rad:
                    continue
                r_, g_, b_, a_ = img.getpixel((x, y))
                if a_ >= 100 and max(r_, g_, b_) - min(r_, g_, b_) >= 90:
                    print(f"מכ\"ם: יורד גשם בטווח {radius_km} ק\"מ")
                    return True
        print(f"מכ\"ם: לא יורד בטווח {radius_km} ק\"מ")
        return False
    except Exception as e:
        print("מכ\"ם לא זמין:", e)
        return None


def fmt_dur(m):
    m = round(m)
    if m < 60:
        return f"{m} דק'"
    if m < 120:
        return f"שעה ו-{m - 60} דק'" if m - 60 >= 5 else "שעה"
    return f"{round(m / 60)} שעות"


def conf(p):
    if p is None:
        return ""
    return " · ודאות גבוהה" if p < 30 else " · ודאות בינונית" if p < 60 else " · ודאות נמוכה"


def push(title, msg, priority=4):
    if not TOPIC:
        print("NTFY_TOPIC חסר – לא נשלח:", msg)
        return
    body = json.dumps({"topic": TOPIC, "title": title, "message": msg,
                       "priority": priority, "tags": ["umbrella"],
                       "click": "https://arikrain-ram.github.io/rain-alert/"}).encode("utf-8")
    req = urllib.request.Request("https://ntfy.sh/", data=body,
                                 headers={"Content-Type": "application/json"})
    resp = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace")
    import hashlib
    print("topic len", len(TOPIC), "sha", hashlib.sha256(TOPIC.encode()).hexdigest()[:10])
    print("ntfy event:", json.loads(resp).get("event"))
    print("נשלח:", msg)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_state(keys):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(keys[-50:], f)


def main(hourly=None, now=None):
    now = now or datetime.now(TZ)
    if os.environ.get("TEST_PUSH") == "1":
        rn = radar_raining()
        st = "יורד גשם" if rn else "לא יורד גשם" if rn is False else "לא זמין"
        push("בדיקה · בוסתן הגליל", f"ההתראות מחוברות ועובדות. מכ\"ם עכשיו: {st}.", 4)
        return []
    if now.hour >= QUIET_FROM or now.hour < QUIET_TO:
        print("שעות שקט – לא בודק")
        return []
    hourly = hourly or fetch()
    breaks = analyze(hourly, now)
    notified = load_state()
    sent = []
    due = [b for b in breaks
           if 0 < (b["start"] - now).total_seconds() / 60 <= LEAD + SLACK
           and b["start"].isoformat() not in notified]
    if due:
        rain_now = radar_raining()
        if rain_now is False:
            # הפוגה בתחזית, אבל בפועל לא יורד – אין טעם להתריע
            print("התחזית צופה הפוגה, אבל המכ\"ם לא מראה גשם עכשיו – לא שולח")
            for b in due:
                notified.append(b["start"].isoformat())
            save_state(notified)
            return []
    for b in breaks:
        mins = (b["start"] - now).total_seconds() / 60
        key = b["start"].isoformat()
        if 0 < mins <= LEAD + SLACK and key not in notified:
            if b["open"]:
                msg = f"בעוד {fmt_dur(mins)} הגשם צפוי להיפסק (מ-{b['start']:%H:%M}){conf(b['maxP'])}"
            else:
                msg = (f"בעוד {fmt_dur(mins)} הפוגה של {fmt_dur(b['dur'])} "
                       f"({b['start']:%H:%M}–{b['end']:%H:%M}){conf(b['maxP'])}")
            push("הפוגת גשם · בוסתן הגליל", msg)
            notified.append(key)
            sent.append(msg)
    save_state(notified)
    if not sent:
        print(f"אין הפוגה בטווח {LEAD} דק'. הפוגות ב-24 ש': {len(breaks)}")
    return sent


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # תקלת רשת – לא מפילים את הריצה
        print("שגיאה:", e, file=sys.stderr)
