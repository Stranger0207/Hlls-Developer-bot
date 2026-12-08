# Hills Developer Community — Member Tag Bot

ربات تلگرامی **تاپیک‌دار (Forum Supergroup)** برای احراز عضویت در گروه **Hills Developer Community** و ثبت خودکار نام زیرگروه به عنوان **Member Tag** روی پروفایل اعضا در گروه، همراه با پنل مدیریت ادمین‌ها.

---

## امکانات

- **احراز عضویت خودکار**: فقط اعضای فعلی گروه مجاز به استفاده از ربات هستند؛ سایر کاربران پیام عضویت در *Hills Developer Community* را دریافت می‌کنند.
- **انتخاب زیرگروه هیلز** با ۸ دکمه شیشه‌ای:
  - `Prime💥` (`Prime`)
  - `Davinci 👨🏻🎨` (`Davinci`)
  - `Infinity ♾️` (`Infinity`)
  - `Dynasty 🏛` (`Dynasty`)
  - `Vanguard 🛡` (`Vanguard`)
  - `Legacy 🔥` (`Legacy`)
  - `Aventra 🧭` (`Aventra`)
  - `Vision 👁` (`Vision`)
- **پشتیبانی کامل از گروه تاپیک‌دار (Forum)**:
  - رصد پیام‌های اعضا در تمام تاپیک‌ها و ثبت آخرین `message_thread_id` در دیتابیس SQLite.
  - اگر کاربر قبلاً در گروه پیامی ارسال نکرده باشد، گروهش در صف انتظار ثبت می‌شود و به محض ارسال اولین پیام در هر تاپیک، ممبر تگ او به‌صورت خودکار اعمال می‌گردد.
  - دستور `/start` و `/tag` در هر تاپیک با دکمه لینک مستقیم به پیوی ربات در همان تاپیک پاسخ داده می‌شود.
- **پنل مدیریت (`/admin`)** مخصوص ادمین‌های تعریف‌شده در `ADMIN_IDS`:
  - مشاهده آمار کلی و تفکیک اعضا به ازای هر زیرگروه
  - مشاهده صف انتظار و اعمال دستی تگ
  - تنظیم یا حذف دستی ممبر تگ (انتخاب تیم، تگ دلخواه تا ۱۶ کاراکتر بدون ایموجی، یا حذف تگ)
  - تنظیم تاپیک لاگ (با دستور `/setlogtopic` داخل همان تاپیک یا از پنل ادمین)
  - ارسال پیام از طرف ربات به هر تاپیک دلخواه
  - قفل/باز کردن امکان تغییر گروه توسط اعضا و تنظیم لینک دعوت

---

## پیش‌نیازها در تلگرام

1. ساخت ربات در [@BotFather](https://t.me/BotFather) و دریافت `BOT_TOKEN`.
2. افزودن ربات به گروه **Hills Developer Community** به عنوان **Admin**.
3. فعال‌سازی دسترسی **Manage Tags** (`can_manage_tags`) برای ربات در تنظیمات ادمین گروه.
   > **نکته تلگرام:** متد `setChatMemberTag` تگ را بدون ایموجی و با حداکثر ۱۶ کاراکتر می‌پذیرد و روی ادمین‌ها/مالک گروه قابل اعمال نیست.

---

## نصب و راه‌اندازی (Setup & Run)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

فایل `.env` را از روی `.env.example` بسازید و توکن ربات را وارد کنید:

```env
BOT_TOKEN=123456:ABC-DEF...
GROUP_ID=-1001234567890
ADMIN_IDS=111111111,222222222
DB_PATH=data/hdc_bot.db
GROUP_INVITE_LINK=
```

اجرای ربات:

```bash
python main.py
```

---

## اجرای تست‌ها

```bash
pytest -v
```
