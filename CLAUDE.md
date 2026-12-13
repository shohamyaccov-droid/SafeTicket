# TradeTix / SafeTicket — מדריך לסוכן

שוק C2C לכרטיסים משניים בישראל (שם הריפו: SafeTicket, שם המותג: TradeTix). המוצר מבוסס אסקרו: הכסף נשמר אצלנו ומשתחרר למוכר רק אחרי האירוע.

## מבנה
- `backend/` — Django 6 + DRF + JWT. האפליקציה הראשית: `backend/users/` (מודלים, תשלומים, payout, SEO, התראות). תשלומים: `users/payme_*`, `services/payme_service.py`. תצורה: `backend/safeticket/settings.py`.
- `frontend/` — React 18 + Vite + vitest. עברית ו-RTL. דף הבית: `src/pages/Home.jsx`, כרטיסי "ticket stub": `src/components/HomeTicketStub.*`.
- `e2e/` — בדיקות Playwright. `scripts/` — כלים חד-פעמיים (כולל `market_demand_scraper.py`).
- `render.yaml` — פריסה ל-Render. **דחיפה ל-`main` מעלה לפרודקשן.**
- `docs/archive/` — דוחות ישנים. **להתעלם מהם** אלא אם נשאלת עליהם במפורש; הם לא משקפים את הקוד היום.

## פקודות
- Frontend: `cd frontend && npm ci && npx vitest run` / `npm run dev`
- Backend: `cd backend && pip install -r requirements.txt && python manage.py test`
- E2E: `cd e2e && npm ci && npx playwright test`

## כללי ברזל
1. לעולם לא לגעת בדאטאבייס של הפרודקשן ולא להריץ סקריפטי reset/wipe/seed מול `DATABASE_URL` אמיתי (`users/production_safety.py` חוסם, לא לעקוף).
2. שינוי בתשלומים (Payme), checkout אטומי, payout, הרשאות, או העלאת PDF דורש תוכנית ואישור לפני כתיבת קוד, וסקירת `security-reviewer` אחרי.
3. טקסטים למשתמש בעברית. לבדוק RTL ומובייל לכל שינוי ממשק.
4. אין להדביק, לשמור או להדפיס סודות/טוקנים. סודות רק במשתני סביבה.
5. לא לדחוף ל-`main` ולא לפתוח PR בלי בקשה מפורשת. עובדים על ענף.
6. לא לדלג על בדיקה או למחוק אותה כדי לקבל ירוק.

## צוות הסוכנים (ראש הצוות = השיחה הראשית)
הסוכנים נמצאים ב-`.claude/agents/`. הם לא מדברים זה עם זה; רק ראש הצוות מפעיל אותם ומקבל את הדוחות.

כשהמשתמש מבקש משהו, ראש הצוות:
1. מחליט מי רלוונטי (ראו טבלה) ומפעיל **במקביל** את אלה שאינם תלויים זה בזה.
2. נותן לכל סוכן משימה ממוקדת וקריטריון הצלחה, כי הסוכן לא רואה את השיחה.
3. מאחד את הדוחות לתשובה אחת בעברית, לפי חומרה, ומסמן סתירות ביניהם.
4. לא משנה קוד ממצאי סקירה בלי אישור המשתמש; סוכנים לקריאה בלבד אף פעם לא כותבים.

| סוכן | מתי | כותב קוד? |
|---|---|---|
| `security-reviewer` | תשלומים, התחברות, הרשאות, העלאות, לפני עלייה לאוויר | לא |
| `db-reviewer` | מודלים, מיגרציות, שאילתות, race conditions | לא |
| `design-reviewer` | כל שינוי UI, מובייל, RTL, נגישות | לא |
| `qa-tester` | אחרי כל שינוי: הרצת בדיקות, צילומי מסך | לא (מריץ בלבד) |
| `payments-auditor` | זרימת Payme, escrow, payout, החזרים | לא |
| `seo-growth` | SEO, דפי אמן/אירוע, GA4, המרות | לא |
| `market-scout` | חיפוש ברשת של אירועים מבוקשים/סולד-אאוט לשוק | לא |
| `frontend-dev` / `backend-dev` | יישום שינוי מאושר | כן |
