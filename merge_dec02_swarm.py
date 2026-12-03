# -*- coding: utf-8 -*-
import datetime
import glob
import json
import os
import sys
import urllib.parse
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")

DATA_DIR = r"C:\Users\Nacho\.gemini\antigravity\scratch\radar-icf-usm\data"
DATA_PATH = os.path.join(DATA_DIR, "data.json")
TODAY = datetime.date(2026, 12, 2).isoformat()

REQUIRED_KEYS = {
    "kind", "name", "org", "area", "scope", "city", "desc",
    "fund", "req", "deadline", "status", "apply", "src", "note"
}
VALID_KINDS = {"prof", "ind", "beca", "desc"}
VALID_STATUS = {"abierta", "permanente", "reabre", "vencida"}

with open(DATA_PATH, encoding="utf-8") as f:
    data = json.load(f)

print(f"Initial items in data.json: {len(data)}")
by_name = {x["name"].strip().lower(): x for x in data}

# 1. Apply updates from fix_1, fix_2, beca_1, beca_2, beca_5
update_files = [
    "dec02_fix_1.json",
    "dec02_fix_2.json",
    "dec02_beca_1.json",
    "dec02_beca_2.json",
    "dec02_beca_5.json",
]
updated_count = 0
removed_names = set()

for uf in update_files:
    p = os.path.join(DATA_DIR, uf)
    if not os.path.exists(p):
        continue
    with open(p, encoding="utf-8") as f:
        obj = json.load(f)
    for rem in obj.get("remove", []):
        if isinstance(rem, dict) and rem.get("name"):
            removed_names.add(rem["name"].strip().lower())
    for upd in obj.get("updates", []):
        if not isinstance(upd, dict) or not upd.get("name"):
            continue
        key = upd["name"].strip().lower()
        target = by_name.get(key)
        if not target:
            continue
        for field in ("apply", "src", "deadline", "status", "note", "desc", "fund"):
            if field in upd and upd[field] is not None:
                val = upd[field]
                if field == "status":
                    if val == "cerrada":
                        val = "vencida"
                    if val not in VALID_STATUS:
                        continue
                if field in ("apply", "src"):
                    parsed = urllib.parse.urlparse(str(val).strip())
                    if parsed.scheme not in ("http", "https") or not parsed.netloc:
                        continue
                target[field] = val
        # Keep deadline if status is vencida so UI shows closing date
        if upd.get("status") in ("cerrada", "vencida") and upd.get("deadline"):
            target["deadline"] = upd["deadline"]
            target["status"] = "vencida"
        updated_count += 1

# 2. Apply audit_clean duplicates_to_remove and fixes
audit_path = os.path.join(DATA_DIR, "dec02_audit_clean.json")
fixed_count = 0
if os.path.exists(audit_path):
    with open(audit_path, encoding="utf-8") as f:
        audit = json.load(f)
    for dup in audit.get("duplicates_to_remove", []):
        if isinstance(dup, dict) and dup.get("name"):
            removed_names.add(dup["name"].strip().lower())
    for fx in audit.get("fixes", []):
        if not isinstance(fx, dict) or not fx.get("name"):
            continue
        target = by_name.get(fx["name"].strip().lower())
        if not target:
            continue
        field = fx.get("field")
        val = fx.get("new_value")
        if field == "status" and val == "reabre" and target.get("deadline") and target["deadline"] < TODAY:
            target["status"] = "vencida"
        elif field in REQUIRED_KEYS:
            target[field] = val
        fixed_count += 1

# Filter out removed duplicates
data = [x for x in data if x["name"].strip().lower() not in removed_names]
print(f"After removals ({len(removed_names)}) & updates ({updated_count}) & fixes ({fixed_count}): {len(data)}")

# 3. Collect all new items from nov24_ind_* and dec02_*
existing_names = {x["name"].strip().lower() for x in data}
existing_apply = {x.get("apply", "").strip().lower().rstrip("/") for x in data if x.get("apply")}

candidate_files = sorted(
    glob.glob(os.path.join(DATA_DIR, "nov24_ind_*.json"))
    + glob.glob(os.path.join(DATA_DIR, "dec02_*.json"))
)
skip_files = {
    "dec02_http_audit.json",
    "dec02_audit_clean.json",
    "dec02_fix_1.json",
    "dec02_fix_2.json",
}

added_count = 0
skipped_dup = 0
skipped_invalid = 0

for cf in candidate_files:
    bn = os.path.basename(cf)
    if bn in skip_files:
        continue
    with open(cf, encoding="utf-8") as f:
        raw = json.load(f)
    items = raw.get("add", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    for item in items:
        if not isinstance(item, dict) or not REQUIRED_KEYS.issubset(item.keys()):
            skipped_invalid += 1
            continue
        nl = item["name"].strip().lower()
        al = (item.get("apply") or "").strip().lower().rstrip("/")
        if nl in existing_names:
            skipped_dup += 1
            continue
        # Check apply URL validity
        p_apply = urllib.parse.urlparse((item.get("apply") or "").strip())
        if p_apply.scheme not in ("http", "https") or not p_apply.netloc:
            skipped_invalid += 1
            continue
        p_src = urllib.parse.urlparse((item.get("src") or "").strip())
        if p_src.scheme not in ("http", "https") or not p_src.netloc:
            item["src"] = f"{p_apply.scheme}://{p_apply.netloc}"

        kinds = [k for k in item.get("kind", []) if k in VALID_KINDS]
        if not kinds:
            skipped_invalid += 1
            continue
        item["kind"] = kinds

        st = item.get("status", "permanente")
        if st == "cerrada":
            st = "vencida"
        if st not in VALID_STATUS:
            st = "permanente"
        item["status"] = st

        # Never invent course prerequisites in Chile internships
        req_val = (item.get("req") or "No informados").strip()
        if item.get("scope") == "Chile" and "beca" not in kinds and "desc" not in kinds:
            if req_val != "No informados":
                item["req"] = "No informados"

        # Guard forbidden phrase
        for k in ("name", "desc", "note"):
            if isinstance(item.get(k), str) and "mini excel" in item[k].lower():
                item[k] = item[k].replace("mini Excel", "Editor Visual de Tablas Científicas")

        data.append(item)
        existing_names.add(nl)
        if al:
            existing_apply.add(al)
        added_count += 1

# 4. Classify all discount ("desc") items into the 6 UI categories & normalize scope/expired
def classify_perk_area(item):
    text = (item.get("name", "") + " " + item.get("org", "") + " " + item.get("desc", "")).lower()
    if any(w in text for w in [
        "pizza", "melt", "papa john", "little caesars", "burger king", "mcdonald", "sushi", "kami",
        "doggis", "juan maestro", "pedidosya", "work/café", "starbucks", "goodmeal", "cheaf", "baes",
        "ok panda", "foodlays", "tenedor libre", "comida", "cafetería", "supermercado", "domino",
        "dunkin", "kfc", "wendy", "llaollao", "grido", "juan valdez", "tapp", "dale coopeuch", "cuentarut"
    ]):
        return "🍕 Comida, Cafés & Delivery"
    if any(w in text for w in [
        "puma", "adidas", "under armour", "mawi", "bonzer", "unidays", "student beans", "librería",
        "zapatillas", "streetwear", "vestuario", "calzado", "ropa", "bata", "marathon", "lippi",
        "skechers", "hoka", "zenit", "kano", "gnomo", "arquipunto", "color animal", "lápiz lópez",
        "dimeiggs", "buscalibre", "editorial universitaria", "fondo de cultura", "perlego"
    ]):
        return "👟 Ropa, Calzado & Librería"
    if any(w in text for w in [
        "spotify", "youtube premium", "mubi", "tidal", "diario financiero", "la tercera", "cineplanet",
        "insomnia", "normandie", "cineteca", "teatro", "gam", "streaming", "cine uc", "sala k",
        "deezer", "ondamedia", "economist", "new york times", "mit technology review"
    ]):
        return "🎬 Streaming, Cine & Prensa"
    if any(w in text for w in [
        "turbus", "flixbus", "jetsmart", "efe ", "biotren", "tne (tarjeta", "parques nacionales",
        "conaf", "museos estatales", "planetario usach", "mim ", "artequin", "transporte", "pasajes",
        "ascensores", "jardín botánico", "precolombino", "parque cultural", "pase cultural"
    ]):
        return "🚌 Transporte, Viajes & Cultura"
    if any(w in text for w in [
        "samsung", "apple education", "apple store", "lenovo", "hp store", "huawei", "asus", "acer",
        "xiaomi", "honor", "isic chile", "tarjeta joven injuv", "tui santander", "cuenta fan", "tenpo",
        "mach", "sportlife", "smart fit", "uno salud", "redsalud", "ópticas", "gmo", "ben & frank",
        "lentesplus", "schilling", "rotter", "salcobrand", "farmacia", "cenabast", "dr. simi",
        "couch", "fonasa", "virgin mobile", "wom", "mundo", "scotiabank", "bci", "itaú",
        "banco de chile — plan estudiante", "bancoestado — cuentarut", "casio", "texas instruments"
    ]):
        return "👓 Hardware, Salud & Tarjetas"
    return "💻 Software, IA & Ciencia"

for item in data:
    # Mark past deadlines cleanly as vencida so they populate the collapsible "Ya vencieron" section
    dl = item.get("deadline")
    if dl and dl < TODAY and "desc" not in item.get("kind", []):
        item["status"] = "vencida"
    if "desc" in item.get("kind", []):
        item["area"] = classify_perk_area(item)
        if item.get("scope") in ("Nacional", "Chile"):
            item["scope"] = "Chile"
        else:
            item["scope"] = "Online / Global"

with open(DATA_PATH, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f"Added: {added_count} | Skipped dup: {skipped_dup} | Skipped invalid: {skipped_invalid}")
print(f"Final total in data.json: {len(data)}")
print("By kind:", dict(Counter(k for x in data for k in x.get("kind", []))))
print("Expired/vencida items:", len([x for x in data if x.get("status") == "vencida"]))
