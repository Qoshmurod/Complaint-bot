"""User-facing texts (Uzbek, Latin script).

NOTE: the legal disclaimer below is a template. Have it reviewed by your legal team
before going to production.
"""

WELCOME = (
    "👋 <b>Assalomu alaykum!</b>\n\n"
    "Ushbu bot orqali qonunbuzilish, korrupsiya holatlari va boshqa muammolar haqida "
    "<b>mas'ul nazorat guruhiga</b> murojaat yuborishingiz mumkin.\n\n"
    "<b>Murojaat yuborish tartibi:</b>\n"
    "1️⃣ Viloyat va tuman/shaharni tanlang\n"
    "2️⃣ Murojaat turini tanlang: <b>anonim</b> yoki <b>ochiq</b>\n"
    "3️⃣ Holatni batafsil yozing\n"
    "4️⃣ Zarur bo'lsa rasm, video, hujjat yoki ovozli xabar biriktiring\n"
    "5️⃣ Tasdiqlang — murojaat raqamini olasiz\n"
)

DISCLAIMER = (
    "⚖️ <b>Huquqiy ogohlantirish</b>\n\n"
    "• Bila turib yolg'on ma'lumot berish, tuhmat qilish yoki boshqa shaxslarning sha'ni "
    "va qadr-qimmatini kamsitish amaldagi qonunchilikka muvofiq javobgarlikka sabab bo'ladi.\n"
    "• Shaxsga doir ma'lumotlar «Shaxsga doir ma'lumotlar to'g'risida»gi Qonun talablariga "
    "muvofiq faqat murojaatni ko'rib chiqish maqsadida ishlatiladi.\n"
    "• <b>Anonim</b> murojaatda ismingiz, telefoningiz va Telegram profilingiz nazorat "
    "guruhiga ko'rsatilmaydi. Telegram ID faqat sizga murojaat holatini yuborish uchun "
    "tizimda saqlanadi.\n"
    "• Bot shoshilinch yordam xizmati emas. Hayotga xavf bo'lsa — <b>112</b> ga qo'ng'iroq qiling.\n\n"
    "Davom etish orqali siz ushbu shartlarga rozilik bildirasiz."
)

CONSENT_ACCEPTED = "✅ Rozilik qabul qilindi. Quyidagi menyudan foydalaning."
CONSENT_DECLINED = (
    "Rozilik berilmasa, murojaat qabul qilinmaydi. Fikringiz o'zgarsa, /start ni bosing."
)
CONSENT_REQUIRED = "Avval shartlarga rozilik bildiring: /start"

HELP = WELCOME + "\nBekor qilish: /cancel\nMurojaatlarim holati: /status"

BTN_NEW = "📝 Murojaat yuborish"
BTN_MY = "📋 Mening murojaatlarim"
BTN_HELP = "ℹ️ Yo'riqnoma"
BTN_CANCEL = "❌ Bekor qilish"
BTN_SKIP = "⏭ O'tkazib yuborish"
BTN_DONE = "✅ Davom etish"
BTN_SHARE_PHONE = "📱 Raqamni ulashish"

FLOW_STARTED = "Murojaat boshlandi. Istalgan vaqtda «❌ Bekor qilish» tugmasini bosishingiz mumkin."
ASK_REGION = "📍 <b>Viloyatni tanlang:</b>"
ASK_DISTRICT = "📍 <b>{region}</b>\nTuman yoki shaharni tanlang:"
ASK_TYPE = (
    "📍 <b>{region}, {district}</b>\n\n"
    "Murojaat turini tanlang:\n"
    "🕶 <b>Anonim</b> — shaxsingiz oshkor qilinmaydi\n"
    "👤 <b>Ochiq</b> — ism-sharif va telefon bilan (javob olish osonroq)"
)
ASK_NAME = "👤 Ism-sharifingizni kiriting (masalan: <i>Aliyev Vali</i>):"
BAD_NAME = "Ism-sharif 3–100 belgidan iborat bo'lishi va raqam qatnashmasligi kerak."
ASK_PHONE_OPTIONAL = (
    "📞 Telefon raqamingizni yuboring (tugma orqali yoki +998XXXXXXXXX formatida).\n"
    "Ixtiyoriy — o'tkazib yuborishingiz mumkin."
)
ASK_PHONE_REQUIRED = (
    "📞 Telefon raqamingizni yuboring (tugma orqali yoki +998XXXXXXXXX formatida):"
)
BAD_PHONE = "Noto'g'ri format. Namuna: <code>+998901234567</code>"
FOREIGN_CONTACT = "Iltimos, faqat o'zingizning raqamingizni yuboring."
ASK_BODY = (
    "📝 Holatni batafsil yozing: nima, qayerda, qachon sodir bo'ldi, kimlar ishtirok etdi.\n"
    "<i>Kamida {min} belgi.</i>"
)
ANON_BODY_HINT = (
    "\n\n🕶 <i>Anonimlik uchun matnda ism, telefon yoki sizni aniqlashga imkon beruvchi "
    "ma'lumotlarni yozmang.</i>"
)
BODY_TOO_SHORT = "Matn juda qisqa ({len}/{min}). Iltimos, batafsilroq yozing."
BODY_TOO_LONG = "Matn juda uzun ({len}/{max}). Iltimos, qisqartiring."
BODY_NOT_TEXT = "Iltimos, avval holatni <b>matn</b> ko'rinishida yozing. Fayllarni keyingi bosqichda yuborasiz."
ASK_ATTACHMENTS = (
    "📎 Dalillarni yuboring: rasm, video, hujjat yoki ovozli xabar (ko'pi bilan {max} ta).\n"
    "Tugatgach yoki ilovasiz davom etish uchun «✅ Davom etish» ni bosing."
)
ANON_FILE_HINT = (
    "\n\n🕶 <i>Maslahat: rasmlarni <b>fayl</b> sifatida emas, oddiy <b>rasm</b> sifatida "
    "yuboring — fayl ichida joylashuv (GPS) va qurilma ma'lumotlari saqlanib qolishi mumkin.</i>"
)
ATTACHMENT_ADDED = "📎 Qabul qilindi: {count}/{max}"
ATTACHMENT_LIMIT = (
    "⚠️ Ilovalar soni chegarasiga yetildi ({max}), ortiqcha fayllar qabul qilinmadi. "
    "«✅ Davom etish» ni bosing."
)
ATTACHMENT_HINT = "Fayl yuboring yoki «✅ Davom etish» ni bosing."
ATTACHMENT_TOO_LATE = "Bu fayl qabul qilinmadi: ilovalar bosqichi yakunlangan."
ANON_FILE_TOO_BIG = (
    "Anonim murojaatda 20 MB dan katta hujjat yoki audio qabul qilinmaydi: "
    "fayl nomi orqali shaxsingiz aniqlanishi mumkin. Kichikroq fayl yuboring."
)

PREVIEW = (
    "🔎 <b>Murojaatni tekshiring:</b>\n\n"
    "📍 {region}, {district}\n"
    "🔐 Turi: {kind}\n"
    "{personal}"
    "📎 Ilovalar: {files} ta\n\n"
    "📝 {body}\n\n"
    "Hammasi to'g'rimi?"
)
BTN_SEND = "✅ Yuborish"
BTN_ABORT = "🗑 Bekor qilish"

SUBMITTED = (
    "✅ <b>Murojaatingiz qabul qilindi!</b>\n\n"
    "Raqami: <b>№{number}</b>\n"
    "Holati: {status}\n\n"
    "Holat o'zgarganda sizga xabar beramiz. Barcha murojaatlaringiz: /status"
)
CANCELLED = "Murojaat bekor qilindi."
DAILY_LIMIT = "Bir kunda {limit} tadan ortiq murojaat yuborib bo'lmaydi. Keyinroq urinib ko'ring."
SESSION_EXPIRED = "Sessiya eskirgan. Qaytadan boshlang: «📝 Murojaat yuborish»."
SUBMIT_FAILED = "⚠️ Texnik xatolik yuz berdi. Iltimos, birozdan so'ng qayta urinib ko'ring."

MY_EMPTY = "Sizda hali murojaatlar yo'q."
MY_HEADER = "📋 <b>So'nggi murojaatlaringiz:</b>\n"
MY_ROW = "\n<b>№{number}</b> · {date}\n📍 {region}, {district}\n📌 {status}\n"

STATUS_CHANGED = "🔔 Murojaatingiz <b>№{number}</b> holati o'zgardi: {status}"

# --- two-way messages (operator <-> citizen) ----------------------------------
# Sent to the citizen. Never contains the operator's name.
DIALOG_TO_USER = "💬 <b>№{number} bo'yicha javob</b>"
DIALOG_REPLY_HINT = "<i>Javob yozish uchun shu xabarga «Javob berish» (Reply) qiling.</i>"
DIALOG_SENT = "✅ Xabaringiz №{number} murojaat bo'yicha yuborildi."
DIALOG_CLOSED = (
    "Murojaat №{number} yopilgan ({status}), unga xabar yozib bo'lmaydi.\n"
    "Yangi holat bo'lsa, yangi murojaat yuborishingiz mumkin."
)
DIALOG_LIMIT = (
    "Bu murojaat bo'yicha bir kunda {limit} tadan ortiq xabar yuborib bo'lmaydi. "
    "{time} dan keyin yana yozishingiz mumkin."
)
DIALOG_PICK = "Bu xabar qaysi murojaatingiz haqida?"
DIALOG_PICK_ROW = "№{number} · {status}"
DIALOG_NO_OPEN = (
    "Sizda ochiq murojaat yo'q. Yangi murojaat yuborishni xohlaysizmi?"
)
DIALOG_PICK_EXPIRED = "Xabar topilmadi. Iltimos, uni qaytadan yuboring."
DIALOG_PICKED = "✅ №{number} murojaat bo'yicha yuborildi: {count} ta xabar."
BTN_NEW_APPEAL = "📝 Yangi murojaat"
DIALOG_TOO_LONG = "Xabar juda uzun ({len}/{max}). Iltimos, qisqartiring."
DIALOG_UNSUPPORTED = (
    "Bu turdagi xabar qabul qilinmaydi. Matn, rasm, video, hujjat yoki ovozli xabar yuboring."
)

# Posted in the control group. Never contains the citizen's identity.
DIALOG_FROM_USER = "📩 <b>№{number} — fuqarodan xabar</b>"
DIALOG_USER_UNREACHABLE = (
    "⚠️ №{number}: javobni fuqaroga yetkazib bo'lmadi (botni bloklagan bo'lishi mumkin)."
)
DIALOG_OP_TOO_LONG = "⚠️ Javob juda uzun ({len}/{max}), fuqaroga yuborilmadi. Qisqartirib qayta yuboring."
DIALOG_OP_FILE_TOO_BIG = (
    "⚠️ 20 MB dan katta hujjat yoki audio fuqaroga yuborilmaydi: fayl nomini yashirib bo'lmaydi."
)
DIALOG_OP_UNSUPPORTED = (
    "⚠️ Bu turdagi xabar fuqaroga yuborilmaydi. Matn, rasm, video, hujjat yoki ovozli xabar yuboring."
)
# Operator replies starting with this tag are saved as internal notes and never sent
# to the citizen.
INTERNAL_NOTE_PREFIX = "#note"
STATUS_BY_CITIZEN = "fuqaro javob berdi"

# --- "write about this appeal" from My appeals ---------------------------------
BTN_WRITE_ABOUT = "✍️ №{number} haqida yozish"
BTN_WRITE_DONE = "✅ Tugatish"
MY_WRITE_HINT = "\n<i>Ochiq murojaatingiz haqida qo'shimcha yozish uchun quyidagi tugmani bosing.</i>"
WRITE_PROMPT = (
    "✍️ <b>№{number}</b> murojaat bo'yicha xabaringizni yuboring: matn, rasm, video, "
    "hujjat yoki ovozli xabar. Xabarlar nazorat guruhiga shaxsingiz ko'rsatilmasdan yetkaziladi.\n"
    "Tugatgach «✅ Tugatish» ni bosing."
)
WRITE_MORE = "Yana yozishingiz yoki «✅ Tugatish» ni bosishingiz mumkin."
WRITE_DONE = "Yozish yakunlandi."
WRITE_BUSY = "Avval boshlangan murojaatni yakunlang yoki bekor qiling."

# --- storage / disk ---------------------------------------------------------
# Sent to the citizen when the server disk is full and their files were not saved.
DISK_FULL_USER = (
    "⚠️ Serverda vaqtincha joy yetishmayapti, fayllaringiz saqlanmadi. "
    "Murojaatingiz yo'qolmadi: birozdan so'ng «✅ Yuborish» tugmasini qayta bosing."
)
DIALOG_DISK_FULL = (
    "⚠️ Serverda vaqtincha joy yetishmayapti, xabaringiz yuborilmadi. "
    "Iltimos, birozdan so'ng qayta yuboring."
)
# Posted in the control group.
DIALOG_OP_DISK_FULL = (
    "⚠️ Disk to'lgan: fayl saqlanmadi va fuqaroga yuborilmadi. Diskda joy ochilgach "
    "qayta yuboring."
)
DISK_ALERT = (
    "⚠️ <b>Server diski {percent}% to'ldi</b> (chegara: {threshold}%).\n"
    "Bo'sh joy: {free} GB / {total} GB. Diskni kengaytirish kerak."
)
DISK_FULL_ADMIN = (
    "❗ <b>Disk to'lgan:</b> fuqaroning fayli saqlanmadi, unga keyinroq qayta yuborish "
    "aytildi. Bo'sh joy: {free} MB. Diskni tezda kengaytiring."
)

KIND_ANON = "🕶 Anonim"
KIND_OPEN = "👤 Ochiq"

STATUSES: dict[str, str] = {
    "new": "🆕 Yangi",
    "accepted": "📥 Qabul qilindi",
    "in_progress": "🔎 Ko'rib chiqilmoqda",
    "info_needed": "❓ Ma'lumot kerak",
    "resolved": "✅ Hal qilindi",
    "rejected": "❌ Rad etildi",
}

# --- weekly report and responsible persons (control group) -------------------
REPORT_WEEKLY = "Haftalik hisobot"
REPORT_ON_DEMAND = "Murojaatlar hisoboti"
REPORT_TITLE = "📊 <b>{title}</b>"
REPORT_PERIOD = "🗓 {period}"
REPORT_TOTAL = "📨 <b>Jami murojaatlar:</b> {total} ta"
# Regions and districts ranked by the closure score (who did the work and how fast).
REPORT_BY_REGION_RATING = "📍 <b>Viloyatlar va tumanlar reytingi</b> (ball bo'yicha):"
REPORT_REGION_RANK = "{place}. <b>{region}</b> — {count} ta{share} — <b>⭐ {score}</b>"
REPORT_REGION_SHARE_PART = " ({share}%)"
REPORT_UNIT_COUNTS = "   {counts}"
REPORT_DISTRICT_RANK = "   • {district} — {count} ta — ⭐ {score} · {counts}"
REPORT_OVERDUE_TITLE = "🔴 <b>Muddati o'tib, hali yopilmagan murojaatlar:</b>"
REPORT_OVERDUE_LINE = "• {region}, {district} — {count} ta"
REPORT_RATING_TITLE = "🏆 <b>Mas'ullar reytingi</b>"
REPORT_RATING_NOTE = (
    "<i>{period} davrida kelgan murojaatlar, holat {made_at} bo'yicha. "
    "Muddat: {days} kun.</i>"
)
REPORT_LEGEND = (
    "🟢 muddatida yopilgan · 🟡 kechikib yopilgan · 🔴 muddati o'tgan, yopilmagan · "
    "⏳ muddati bor, ishlanmoqda · ↗️ muddati uzaytirilgan ({extended} kungacha)"
)
REPORT_SCORE_NOTE = (
    "<i>⭐ Ball (0–100): muddatida yopilsa 50–100, qancha erta yopilsa shuncha yuqori "
    "(darhol ≈100, oxirgi kuni 50); kechikib yopilsa 40, har keyingi kechikkan kun uchun "
    "−5, kamida 10; muddati o'tib yopilmagan bo'lsa 0. Muddati bor murojaatlar "
    "baholanmaydi. Ball — baholangan murojaatlar o'rtachasi.</i>"
)
REPORT_COUNTS = "🟢 {green} · 🟡 {yellow} · 🔴 {red} · ⏳ {open}"
REPORT_COUNTS_EXTENDED = " · ↗️ {extended}"
REPORT_PERSON_LINE = "{place}. <b>{name}</b> — {region}"
REPORT_PERSON_SCORE = "   {counts} — <b>⭐ {score} ball</b>"
REPORT_PERSON_BAR = "   {bar}"
REPORT_NOT_RATED = "⏳ <b>Hali baholanmagan</b> (muddati tugagan murojaat yo'q):"
REPORT_NOT_RATED_LINE = "• {name} — {region}: {counts}"
REPORT_UNASSIGNED = "⚠️ <b>Mas'ul belgilanmagan murojaatlar:</b>"
REPORT_UNASSIGNED_LINE = "• {region}: {counts}"
REPORT_NO_RESPONSIBLES = "Mas'ullar hali belgilanmagan. Belgilash: /masul"
REPORT_BAD_ARGS = (
    "Format: <code>/hisobot</code> (so'nggi 7 kun) yoki "
    "<code>/hisobot 01.11.2026 30.11.2026</code> (sanalar kiritilgan holda)."
)
REPORT_RANGE_TOO_LONG = "Davr {max} kundan oshmasin."

# Period reports (private chat: owner, super admins, report viewers).
REPORT_MENU = (
    "📊 <b>Hisobot</b>\n"
    "Davrni tanlang. Boshqa davr uchun sanalarni yozing: "
    "<code>/hisobot 01.01.2026 31.12.2026</code>\n"
    "Har bir hisobot ostida 📥 Excel fayl tugmasi bor."
)
REPORT_PRIVATE_DENIED = (
    "⛔ Hisobotni bot egasi, super adminlar, hisobot ko'ruvchilar va viloyat "
    "mas'ullari (o'z viloyati bo'yicha) oladi. Ruxsat so'rash: /admin"
)
REPORT_SCOPE_NOTE = "📍 Siz {regions} mas'ulisiz: hisobot faqat shu viloyat bo'yicha."
REPORT_SCOPE_TITLE = "{title} — {regions}"
REPORT_SCOPE_TOTAL = "📍 <b>{regions} bo'yicha:</b> {total} ta murojaat"
REPORT_PERIOD_TITLES = {
    "w": "Haftalik hisobot",
    "m": "Oylik hisobot",
    "h": "Yarim yillik hisobot",
    "y": "Yillik hisobot",
}
REPORT_PERIOD_BUTTONS = {
    ("w", 0): "📅 Bu hafta",
    ("w", 1): "◀️ O'tgan hafta",
    ("m", 0): "📅 Bu oy",
    ("m", 1): "◀️ O'tgan oy",
    ("h", 0): "📅 Bu yarim yil",
    ("h", 1): "◀️ O'tgan yarim yil",
    ("y", 0): "📅 Bu yil",
    ("y", 1): "◀️ O'tgan yil",
}
REPORT_MAKING = "⏳ Tayyorlanmoqda…"
BTN_EXCEL = "📥 Excel faylini olish"
REPORT_EXCEL_CAPTION = "📊 {title}\n🗓 {period}"
REPORT_REPUBLIC = "🇺🇿 <b>Respublika bo'yicha:</b> {total} ta murojaat"
REPORT_STATUS_LINE = (
    "✅ Hal qilindi: {resolved} · ❌ Rad etildi: {rejected} · 🔎 Ko'rib chiqilmoqda: {open}"
)
REPORT_DEADLINE_LINE = "⏱ Muddat bo'yicha: {counts} — <b>⭐ {score} ball</b>"
REPORT_REGION_EMPTY = "–. {region} — 0 (murojaat kelmagan)"

MASUL_HELP = (
    "👮 <b>Viloyat mas'ullari</b>\n"
    "{list}\n\n"
    "<b>Belgilash:</b> mas'ul xodimning guruhdagi istalgan xabariga javob (Reply) qilib "
    "<code>/masul</code> yozing va viloyatni tanlang. Yoki darhol: "
    "<code>/masul qsh</code> (Reply bilan) yoki <code>/masul qsh 123456789</code> "
    "(Telegram ID bilan).\n"
    "<b>Olib tashlash:</b> <code>/masul_ochir qsh</code>\n"
    "Viloyat kodlari: {codes}"
)
MASUL_LIST_LINE = "• {region} (<code>{code}</code>): {name}"
MASUL_NONE = "<i>belgilanmagan</i>"
MASUL_PICK_REGION = "👮 <b>{name}</b> qaysi viloyat uchun mas'ul bo'ladi?"
MASUL_SET = (
    "✅ <b>{region}</b> mas'uli: <b>{name}</b>.\n"
    "Yangi murojaatlar avtomatik unga biriktiriladi. "
    "Biriktirildi: {assigned} ta, oldingi mas'uldan o'tkazildi (ochiq): {moved} ta."
)
MASUL_REMOVED = "🗑 <b>{region}</b> mas'uli olib tashlandi. Yangi murojaatlar biriktirilmaydi."
MASUL_NOT_SET = "<b>{region}</b> uchun mas'ul belgilanmagan edi."
MASUL_CANCELLED = "Bekor qilindi."
MASUL_ADMINS_ONLY = "Mas'ullarni faqat guruh administratorlari belgilaydi."
MASUL_BAD_REGION = "Viloyat topilmadi: «{query}». Kodlar: {codes}"
MASUL_NEED_TARGET = (
    "Kimni belgilash kerak? Xodimning xabariga javob (Reply) qilib yozing yoki "
    "Telegram ID ni qo'shing: <code>/masul {code} 123456789</code>"
)
MASUL_NO_BOTS = "Botni mas'ul qilib bo'lmaydi."

# --- access control (owner, super admin, operator) -----------------------------
ROLE_NAMES = {
    "operator": "Operator",
    "super": "Super admin",
    "viewer": "Hisobot ko'ruvchi",
    "owner": "Ega",
}
ACCESS_SENT = "✅ So'rovingiz bot egasi va super adminlarga yuborildi. Javobni kuting."
ACCESS_PENDING = "⏳ So'rovingiz ko'rib chiqilmoqda."
ACCESS_HAS_ROLE = "Sizning rolingiz: {role}."
ACCESS_GRANTED = "✅ Sizga «{role}» roli berildi. Nazorat guruhiga qo'shilishni so'rang."
ACCESS_GRANTED_VIEWER = (
    "✅ Sizga «Hisobot ko'ruvchi» roli berildi. Hisobot olish uchun botga /hisobot yuboring."
)
ACCESS_REJECTED = "❌ So'rovingiz rad etildi."
ACCESS_REMOVED = "Sizning rolingiz olib tashlandi."
ACCESS_DENIED = "⛔ Ruxsat yo'q. Botga /admin yuboring."
ACCESS_ANONYMOUS = "Murojaatlar bilan ishlash uchun anonim rejimni o'chiring."
OWNER_REQUEST = "🔔 Yangi so'rov: {name} (@{username}), ID {id}. Qaysi rol berilsin?"
OWNER_REQUEST_NO_USERNAME = "🔔 Yangi so'rov: {name}, ID {id}. Qaysi rol berilsin?"
# Not in TZ section 9; short texts in the same style.
ACCESS_DENIED_POPUP = "Ruxsat yo'q"
ACCESS_SUPER_ONLY = "⛔ Bu amal faqat super admin va bot egasiga ruxsat etilgan."
ACCESS_TRY_LATER = "⏳ So'rovingiz rad etilgan. Yangi so'rovni {time} dan keyin yuborishingiz mumkin."
ACCESS_OWNER_UNREACHABLE = (
    "⚠️ So'rovingiz saqlandi, lekin bot egasi va super adminlarga hozir yetkazib bo'lmadi. "
    "Keyinroq qayta urinib ko'ring."
)
ACCESS_OFF = "Bu botda rollar yoqilmagan (bot egasi sozlanmagan)."
ACCESS_CHANGED = "🔁 Sizning rolingiz o'zgartirildi: «{role}»."
ACCESS_ALREADY_DECIDED = "Allaqachon hal qilingan"
ACCESS_OWNER_SELF = "O'zingizning rolingizni o'zgartirib bo'lmaydi."
OWNER_REQUEST_TIME = "🕒 {time}"
OWNER_DECIDED_GRANT = "✅ «{role}» roli berildi ({by}, {time})."
OWNER_DECIDED_REJECT = "❌ Rad etildi ({by}, {time})."
BTN_GRANT_OPERATOR = "👮 Operator"
BTN_GRANT_SUPER = "⭐ Super admin"
BTN_REJECT = "❌ Rad etish"
BTN_GRANT_VIEWER = "📊 Hisobot ko'ruvchi"
BTN_CHANGE_ROLE = "🔁 {n}"
BTN_REMOVE = "🗑 {n}"
BTN_YES = "✅ Ha"
BTN_NO = "❌ Yo'q"
PANEL_TITLE = "👥 <b>Xodimlar</b>"
PANEL_EMPTY = "Hali hech kimga rol berilmagan. Xodim botga /admin yuborsin."
PANEL_LINE = "{n}. <b>{name}</b> — {role}, {date}, berdi: {by} (ID <code>{id}</code>)"
PANEL_BY_OWNER = "bot egasi"
PANEL_PENDING_TITLE = "⏳ <b>Kutilayotgan so'rovlar</b>"
PANEL_PENDING_LINE = "{n}. {who}, ID <code>{id}</code>, {time}"
PANEL_HELP = (
    "🔁 — rolni almashtirish (operator ↔ super admin), 🗑 — olib tashlash. "
    "Hisobotni (/hisobot) ega, super adminlar va hisobot ko'ruvchilar oladi."
)
PANEL_HELP_SUPER = (
    "🗑 — olib tashlash. Siz operator va hisobot ko'ruvchi rollarini bera olasiz va "
    "olib tashlay olasiz. Super admin rolini faqat bot egasi beradi."
)
PANEL_EMPTY_SUPER = "Hali operator yoki hisobot ko'ruvchi yo'q. Xodim botga /admin yuborsin."
ACCESS_OWNER_ONLY_ROLE = "Bu rolni faqat bot egasi beradi va oladi"
PANEL_CONFIRM_REMOVE = "🗑 <b>{name}</b> ({role}) rolini olib tashlaysizmi? Nazorat guruhidan ham chiqariladi."
PANEL_CONFIRM_REMOVE_VIEWER = "🗑 <b>{name}</b> ({role}) rolini olib tashlaysizmi?"
PANEL_REMOVED_VIEWER = "🗑 <b>{name}</b> roli olib tashlandi."
PANEL_REMOVED = "🗑 <b>{name}</b> roli olib tashlandi va nazorat guruhidan chiqarildi."
PANEL_REMOVED_KICK_FAILED = (
    "🗑 <b>{name}</b> roli olib tashlandi. Botda «Foydalanuvchilarni bloklash» huquqi "
    "yo'q, uni nazorat guruhidan qo'lda chiqaring."
)
PANEL_CHANGED = "🔁 <b>{name}</b> endi: {role}."
PANEL_NOT_FOUND = "Bu xodimning roli allaqachon o'zgargan."
MY_ID = "Sizning Telegram ID: <code>{id}</code>"

# --- deadline extension (control group) ---------------------------------------------
DEADLINE_LINE = "⏰ <b>Muddat:</b> {date}"
DEADLINE_LINE_EXTENDED = "⏰ <b>Muddat:</b> {date} <i>(uzaytirilgan{by})</i>"
BTN_EXTEND = "↗️ Muddatni uzaytirish"
BTN_EXTEND_YES = "✅ {date} gacha uzaytirish"
BTN_EXTEND_NO = "↩️ Orqaga"
EXTEND_DONE = "Muddat uzaytirildi"
EXTEND_REFUSED = (
    "Uzaytirib bo'lmaydi: murojaat yopilgan, allaqachon uzaytirilgan yoki odatiy muddat o'tgan."
)
EXTEND_CITIZEN = (
    "🔔 Murojaatingiz <b>№{number}</b> qo'shimcha o'rganishni talab qilgani uchun "
    "ko'rib chiqish muddati <b>{date}</b> gacha uzaytirildi."
)
