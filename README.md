# قلعه (CastelGame) — نسخه وب

بازی استراتژی قلعه‌سازی **بدون تلگرام**، کامل در مرورگر.

## اجرا

```bash
cd castelgame
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
# → http://localhost:8080
```

پورت دلخواه: `PORT=8090 .venv/bin/python main.py`

## قابلیت‌ها

| بخش | توضیح |
|-----|--------|
| **ورود / ثبت‌نام** | حساب کاربری با نام و رمز (بدون Telegram) |
| **شهر ۵×۵** | ساخت و ارتقای ساختمان‌ها |
| **منابع** | طلا، چوب، غذا، سنگ + تولید ساعتی |
| **ارتش** | نیزه‌دار، کماندار، سواره، منجنیق |
| **جهان** | لیست بازیکنان و حمله PvP |
| **ماموریت** | پاداش منابع |
| **WebSocket** | همگام‌سازی لحظه‌ای وضعیت |

## API

- `POST /api/register` `{username, password, display_name?}`
- `POST /api/login` `{username, password}`
- `GET /api/state` (Header: `Authorization: Bearer <token>`)
- `POST /api/build` `{btype, x, y}`
- `POST /api/upgrade` `{bid}`
- `POST /api/train` `{utype, count}`
- `POST /api/attack` `{target_id, units}`
- `POST /api/mission` `{mission_id}`
- `WS /ws?token=...`

## نکته

ریپوی عمومی [CastelGame](https://github.com/CastelGame) فقط پروفایل دارد؛ منطق بازی از نسخه Mini App محلی به وب پورت شده است.

## Production

- **URL:** https://castel.doona.online
- **Service:** `systemctl status castelgame` (port 3060)
- **Proxy:** Caddy `castel.doona.online` → `localhost:3060`
- **DNS:** Cloudflare A `castel` → `91.107.166.5` (proxied); zone origin rule → :8443

```bash
systemctl restart castelgame
journalctl -u castelgame -f
```
