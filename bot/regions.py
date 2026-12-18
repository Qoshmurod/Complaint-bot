"""Regions (viloyatlar) and districts (tuman/shahar) of Uzbekistan.

Keys are short codes used in callback data (Telegram limits callback data to 64 bytes).
Edit this list if your organisation uses a different territorial split.
"""

REGIONS: dict[str, tuple[str, list[str]]] = {
    "tsh": ("Toshkent shahri", [
        "Bektemir tumani", "Chilonzor tumani", "Mirobod tumani", "Mirzo Ulug'bek tumani",
        "Olmazor tumani", "Sergeli tumani", "Shayxontohur tumani", "Uchtepa tumani",
        "Yakkasaroy tumani", "Yangihayot tumani", "Yashnobod tumani", "Yunusobod tumani",
    ]),
    "tsv": ("Toshkent viloyati", [
        "Angren shahri", "Bekobod shahri", "Chirchiq shahri", "Nurafshon shahri",
        "Ohangaron shahri", "Olmaliq shahri", "Yangiyo'l shahri",
        "Bekobod tumani", "Bo'ka tumani", "Bo'stonliq tumani", "Chinoz tumani",
        "Ohangaron tumani", "Oqqo'rg'on tumani", "O'rtachirchiq tumani", "Parkent tumani",
        "Piskent tumani", "Qibray tumani", "Quyichirchiq tumani", "Toshkent tumani",
        "Yangiyo'l tumani", "Yuqorichirchiq tumani", "Zangiota tumani",
    ]),
    "and": ("Andijon viloyati", [
        "Andijon shahri", "Xonobod shahri",
        "Andijon tumani", "Asaka tumani", "Baliqchi tumani", "Bo'ston tumani",
        "Buloqboshi tumani", "Izboskan tumani", "Jalaquduq tumani", "Marhamat tumani",
        "Oltinko'l tumani", "Paxtaobod tumani", "Qo'rg'ontepa tumani", "Shahrixon tumani",
        "Ulug'nor tumani", "Xo'jaobod tumani",
    ]),
    "fer": ("Farg'ona viloyati", [
        "Farg'ona shahri", "Marg'ilon shahri", "Qo'qon shahri", "Quvasoy shahri",
        "Bag'dod tumani", "Beshariq tumani", "Buvayda tumani", "Dang'ara tumani",
        "Farg'ona tumani", "Furqat tumani", "Oltiariq tumani", "O'zbekiston tumani",
        "Qo'shtepa tumani", "Quva tumani", "Rishton tumani", "So'x tumani",
        "Toshloq tumani", "Uchko'prik tumani", "Yozyovon tumani",
    ]),
    "nam": ("Namangan viloyati", [
        "Namangan shahri",
        "Chortoq tumani", "Chust tumani", "Davlatobod tumani", "Kosonsoy tumani",
        "Mingbuloq tumani", "Namangan tumani", "Norin tumani", "Pop tumani",
        "To'raqo'rg'on tumani", "Uchqo'rg'on tumani", "Uychi tumani", "Yangi Namangan tumani",
        "Yangiqo'rg'on tumani",
    ]),
    "sam": ("Samarqand viloyati", [
        "Samarqand shahri", "Kattaqo'rg'on shahri",
        "Bulung'ur tumani", "Ishtixon tumani", "Jomboy tumani", "Kattaqo'rg'on tumani",
        "Narpay tumani", "Nurobod tumani", "Oqdaryo tumani", "Pastdarg'om tumani",
        "Paxtachi tumani", "Payariq tumani", "Qo'shrabot tumani", "Toyloq tumani",
        "Urgut tumani",
    ]),
    "bux": ("Buxoro viloyati", [
        "Buxoro shahri", "Kogon shahri",
        "Buxoro tumani", "G'ijduvon tumani", "Jondor tumani", "Kogon tumani",
        "Olot tumani", "Peshku tumani", "Qorako'l tumani", "Qorovulbozor tumani",
        "Romitan tumani", "Shofirkon tumani", "Vobkent tumani",
    ]),
    "nav": ("Navoiy viloyati", [
        "Navoiy shahri", "Zarafshon shahri", "G'ozg'on shahri",
        "Karmana tumani", "Konimex tumani", "Navbahor tumani", "Nurota tumani",
        "Qiziltepa tumani", "Tomdi tumani", "Uchquduq tumani", "Xatirchi tumani",
    ]),
    "qsh": ("Qashqadaryo viloyati", [
        "Qarshi shahri", "Shahrisabz shahri",
        "Chiroqchi tumani", "Dehqonobod tumani", "G'uzor tumani", "Kasbi tumani",
        "Kitob tumani", "Koson tumani", "Ko'kdala tumani", "Mirishkor tumani",
        "Muborak tumani", "Nishon tumani", "Qamashi tumani", "Qarshi tumani",
        "Shahrisabz tumani", "Yakkabog' tumani",
    ]),
    "sur": ("Surxondaryo viloyati", [
        "Termiz shahri",
        "Angor tumani", "Bandixon tumani", "Boysun tumani", "Denov tumani",
        "Jarqo'rg'on tumani", "Muzrabot tumani", "Oltinsoy tumani", "Qiziriq tumani",
        "Qumqo'rg'on tumani", "Sariosiyo tumani", "Sherobod tumani", "Sho'rchi tumani",
        "Termiz tumani", "Uzun tumani",
    ]),
    "jiz": ("Jizzax viloyati", [
        "Jizzax shahri",
        "Arnasoy tumani", "Baxmal tumani", "Do'stlik tumani", "Forish tumani",
        "G'allaorol tumani", "Mirzacho'l tumani", "Paxtakor tumani", "Sharof Rashidov tumani",
        "Yangiobod tumani", "Zafarobod tumani", "Zarbdor tumani", "Zomin tumani",
    ]),
    "sir": ("Sirdaryo viloyati", [
        "Guliston shahri", "Shirin shahri", "Yangiyer shahri",
        "Boyovut tumani", "Guliston tumani", "Mirzaobod tumani", "Oqoltin tumani",
        "Sardoba tumani", "Sayxunobod tumani", "Sirdaryo tumani", "Xovos tumani",
    ]),
    "xor": ("Xorazm viloyati", [
        "Urganch shahri", "Xiva shahri",
        "Bog'ot tumani", "Gurlan tumani", "Hazorasp tumani", "Qo'shko'pir tumani",
        "Shovot tumani", "Tuproqqal'a tumani", "Urganch tumani", "Xiva tumani",
        "Xonqa tumani", "Yangiariq tumani", "Yangibozor tumani",
    ]),
    "qqr": ("Qoraqalpog'iston Respublikasi", [
        "Nukus shahri",
        "Amudaryo tumani", "Beruniy tumani", "Bo'zatov tumani", "Chimboy tumani",
        "Ellikqal'a tumani", "Kegeyli tumani", "Mo'ynoq tumani", "Nukus tumani",
        "Qanliko'l tumani", "Qo'ng'irot tumani", "Qorao'zak tumani", "Shumanay tumani",
        "Taxiatosh tumani", "Taxtako'pir tumani", "To'rtko'l tumani", "Xo'jayli tumani",
    ]),
}


def region_name(code: str) -> str | None:
    item = REGIONS.get(code)
    return item[0] if item else None


def district_name(code: str, idx: int) -> str | None:
    item = REGIONS.get(code)
    if not item or not 0 <= idx < len(item[1]):
        return None
    return item[1][idx]


def region_code(name: str) -> str | None:
    """Code of the region whose display name is `name` (appeals store the name)."""
    for code, (region, _) in REGIONS.items():
        if region == name:
            return code
    return None


def _norm(text: str) -> str:
    # Users type the apostrophe in several ways: o'/o‘/o`/oʻ.
    for ch in "‘’`ʻʼ":
        text = text.replace(ch, "'")
    return text.strip().lower()


def find_region(query: str) -> str | None:
    """Region code from a code ("qsh") or the start of a name ("qashqadaryo").

    Returns None when nothing or more than one region matches.
    """
    q = _norm(query)
    if not q:
        return None
    if q in REGIONS:
        return q
    hits = [code for code, (name, _) in REGIONS.items() if _norm(name).startswith(q)]
    return hits[0] if len(hits) == 1 else None
