# תחזית גשם · בוסתן הגליל

אפליקציית רשת: https://arikrain-ram.github.io/rain-alert/

- מכ"ם גשם (RainViewer) וצפי לשעתיים לפי תנועת העננים
- שקלול 3 מודלים: אירופאי (ECMWF), גרמני (ICON), אמריקאי (GFS)
- הפוגות גשם ל-24 שעות, רוח ומשבים, בחירת יישוב או GPS
- מתעדכנת אוטומטית (version.json)

## גרסה בתאילנדית

https://arikrain-ram.github.io/rain-alert/th/ נבנית מתוך `index.html`. אחרי כל שינוי ב-`index.html` או ב-`version.json` מריצים `python3 build_th.py` ומעלים גם את `th/`. טקסט עברי חדש בלי תרגום מכשיל את הבנייה.
