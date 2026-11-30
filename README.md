# KMC Bill Kiosk — මහනුවර මහ නගර සභාව බිල්පත් ගෙවීමේ කියෝස්කය

> **ආදර්ශ (DEMO) පද්ධතියකි.** සියලු ගිණුම්, නම් සහ මුදල් ව්‍යාජ නියැදි දත්ත ය. සැබෑ මුදල් අය නොකෙරේ, SMS සැබවින් නොයැවේ.

පාරිභෝගිකයන්ට **සිංහල, දෙමළ හෝ ඉංග්‍රීසියෙන් කතා කර** හෝ **තිරය ස්පර්ශ කර** බිල්පත් ගෙවිය හැකි, සම්පූර්ණ තිරයේ ක්‍රියා කරන කියෝස්කයකි.

ගෙවිය හැකි බිල්පත්: ජල බිල්පත · වරිපනම් බද්ද · වෙළඳ බලපත්‍ර ගාස්තු · කඩ කුලිය · ගොඩනැගිලි සැලසුම් ගාස්තු · වෙනත් ගාස්තු

## ⬇️ එක් ක්ලික් ස්ථාපනය / One-click install (Windows)

1. **[KMC-Kiosk-Setup.bat](https://raw.githubusercontent.com/Anusha652102/kmc-bill-kiosk/main/KMC-Kiosk-Setup.bat)** බාගන්න (right-click → *Save link as…*).
2. Double-click කරන්න. GitHub එකෙන් නවතම කියෝස්කය බාගෙන, ස්ථාපනය කර desktop icons සාදයි.

නැවත ධාවනය කළ විට **update** වේ — settings සහ ගෙවීම් දත්ත නැති නොවේ.

හෝ Command Prompt එකේ:

```
powershell -NoProfile -ExecutionPolicy Bypass -Command "iwr -UseBasicParsing https://raw.githubusercontent.com/Anusha652102/kmc-bill-kiosk/main/KMC-Kiosk-Setup.bat -OutFile $env:TEMP\KMC-Kiosk-Setup.bat; & $env:TEMP\KMC-Kiosk-Setup.bat"
```

> API key එක මෙම repository එකේ නැත. ස්ථාපනය අතරතුර ඉල්ලයි.

## ස්ථාපනය (Install)

1. zip එක **Extract All** කරන්න.
2. `KMC-Bill-Kiosk` ෆෝල්ඩරයේ ඇති **SETUP.bat** double-click කරන්න.
3. Gemini API key එක ඉල්ලූ විට paste කරන්න (https://aistudio.google.com/apikey වෙතින් නොමිලේ). Key එකක් නැතිනම් Enter ඔබන්න — එවිට කියෝස්කය ස්පර්ශයෙන් පමණක් ක්‍රියා කරයි.
4. Admin PIN එක සටහන් කරගන්න.
5. Desktop එකේ **KMC Bill Kiosk** icon එක ක්ලික් කරන්න.

කියෝස්කයෙන් ඉවත් වීමට: **Alt + F4**. සම්පූර්ණයෙන් නැවැත්වීමට: `stop_kiosk.bat`.

## භාවිතය

- භාෂාව තෝරා, බිල්පත් වර්ගය තෝරා, අංකය යතුරු පුවරුවෙන් ඇතුළත් කරන්න.
- නැතිනම් **🎤** බොත්තම ඔබා කතා කරන්න: "මට ජල බිල්පත ගෙවන්න ඕනේ, අංකය W එක බිංදුව..."
- ගෙවීමට පෙර මුදල තිරයේ පෙන්වා **තහවුරු කිරීම** ඉල්ලයි.
- රිසිට්පත: තිරයේ පෙන්වයි · මුද්‍රණය කරයි (default printer) · SMS (ආදර්ශ).
- තත්පර 90ක් කිසිවක් නොකළොත් ඊළඟ පාරිභෝගිකයා සඳහා මුල් පිටුවට යයි.

පරීක්ෂා කිරීමට නියැදි අංක: desktop එකේ **KMC Kiosk Admin** → PIN → "Sample account numbers" (උදා: `W-10021`, `A-11021`).

## 📷 කැමරාවෙන් පාරිභෝගිකයා පිළිගැනීම
කියෝස්ක් එකට webcam එකක් සම්බන්ධ කර ඇත්නම්, කෙනෙක් කියෝස්ක් එක ළඟට ඇවිත් තිරය දෙස බැලූ විට
(මුහුණ හඳුනාගෙන) තිරයේ **ආයුබෝවන් / வணக்கம் / Welcome** පෙන්වා, හඬින් පිළිගනී.
- සම්පූර්ණයෙන්ම PC එක තුළ (offline) — රූප සුරකින්නේ හෝ යවන්නේ නැත.
- ඈතින් යන අය නොසලකයි; එකම පුද්ගලයාට නැවත නැවත නොකියයි (`greet_cooldown`).
- පාරිභෝගිකයා කියෝස්ක් එක භාවිතා කරන අතරතුර බාධා නොකරයි; ඉදිරියේ සිටින තෙක් idle reset නොවේ.
- අක්‍රිය කිරීමට `config.json` හි `"camera_greeting": false`; වෙනත් කැමරාවක් නම් `"camera_index": 1`.
- කැමරාවේ තත්ත්වය Admin පිටුවේ පෙනේ.

## Admin පිටුව

**KMC Kiosk Admin** icon එක → PIN: අද ගෙවීම්, මුළු මුදල, SMS ලැයිස්තුව, නියැදි අංක, "Restore demo data".

## ආරක්ෂාව

- හඬ සහායකයාට ඇත්තේ බිල්පත් ගෙවීමේ කාර්යයන් පමණි — පරිගණකයේ files, apps, internet භාවිත කළ නොහැක.
- නම සහ ලිපිනය අර්ධ වශයෙන් සඟවා (masked) පෙන්වයි; ලිපිනය කියවන්නේ නැත.
- පාරිභෝගිකයෙකු අවසන් වූ විට හඬ සැසිය සම්පූර්ණයෙන් වසා දමයි — ඊළඟ පාරිභෝගිකයාට පෙර කතාව නොපෙනේ.
- හඬ Google Gemini වෙත යවයි: සැබෑ ලෙස භාවිතයට පෙර නගර සභාවේ අනුමැතිය අවශ්‍යයි.

## සැබෑ පද්ධතියට සම්බන්ධ කිරීම (developers)

`kiosk/billing.py` හි **INTEGRATION POINT** ලෙස සලකුණු කළ functions තුන පමණක් වෙනස් කරන්න:

| Function | දැනට | සැබෑ පද්ධතියේ |
|---|---|---|
| `find_account` | SQLite නියැදි දත්ත | නගර සභා billing API / database |
| `record_payment` | SQLite එකේ ලියයි | ගෙවීම් gateway / CDM / cashier system |
| `send_sms` | `sms_outbox` (status `demo`) | SMS gateway |

තිරය සහ හඬ සහායකයා මෙම module එක පමණක් භාවිත කරන නිසා වෙනත් කිසිවක් වෙනස් කිරීම අවශ්‍ය නැත.

## Files

| | |
|---|---|
| `SETUP.bat` | ස්ථාපනය + desktop icons |
| `start_kiosk.bat` | server + full-screen kiosk (Edge/Chrome) |
| `admin.bat`, `stop_kiosk.bat` | admin පිටුව, නැවැත්වීම |
| `config.json` | Gemini key, admin PIN, idle seconds, port |
| `kiosk/` | server, billing, voice assistant, screen (`static/index.html`) |
| `logo.png` | (අමතර) මෙහි නගර සභා ලාංඡනය දැමූ විට header එකේ පෙන්වයි |
| `tests/` | `python -m unittest tests.test_kiosk` |
