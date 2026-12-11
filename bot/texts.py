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

KIND_ANON = "🕶 Anonim"
KIND_OPEN = "👤 Ochiq"

STATUSES: dict[str, str] = {
    "new": "🆕 Yangi",
    "accepted": "📥 Qabul qilindi",
    "in_progress": "🔎 Ko'rib chiqilmoqda",
    "resolved": "✅ Hal qilindi",
    "rejected": "❌ Rad etildi",
}
