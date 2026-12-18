import os
import logging
import requests

# ========== SOZLAMALAR (GitHub Secrets dan olinadi) ==========
UZUM_API_TOKEN = os.environ["UZUM_API_TOKEN"]
SHOP_ID = os.environ["SHOP_ID"]
TARGET_BTP_ID = os.environ["TARGET_BTP_ID"]      # Siz tanlagan BTP (punkt) ID si
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ADMIN_CHAT_ID = os.environ["ADMIN_CHAT_ID"]
MIN_FREE_SLOTS = 10                              # 10 tadan ko'p joy bo'lishi shart
# =============================================================

UZUM_API_BASE = "https://api-seller.uzum.uz/api/seller-openapi"
HEADERS = {
    "Authorization": UZUM_API_TOKEN,
    "Content-Type": "application/json",
    "Accept": "application/json"
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")


def send_telegram(text: str):
    """Telegramga xabar yuborish."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={
            "chat_id": ADMIN_CHAT_ID,
            "text": text,
            "parse_mode": "HTML"
        }, timeout=15)
    except Exception as e:
        logging.error(f"Telegram xatosi: {e}")


def get_new_orders():
    """Yangi (CREATED) FBS buyurtmalarni oladi."""
    url = f"{UZUM_API_BASE}/v1/fbs/orders"
    params = {"shopIds": SHOP_ID, "status": "CREATED", "page": 0, "size": 50}
    resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
    if resp.status_code == 200:
        return resp.json().get("payload", {}).get("orders", [])
    logging.error(f"Yangi buyurtmalarni olishda xato ({resp.status_code}): {resp.text}")
    return []


def get_available_slots(btp_id: str):
    """
    Siz aytgan BTP dagi bo'sh slotlarni (sana va bo'sh joy sonini) qaytaradi.
    Swagger hujjatidagi endpoint bilan moslashtiriladi.
    Qaytish formati: [{"date": "2026-12-19", "slotId": 111, "freeCount": 25}, ...]
    """
    url = f"{UZUM_API_BASE}/v1/fbs/supply/slots"
    params = {"shopId": SHOP_ID, "pointId": btp_id}
    resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
    if resp.status_code == 200:
        return resp.json().get("payload", [])
    logging.error(f"Slotlarni tekshirishda xato ({resp.status_code}): {resp.text}")
    return []


def get_existing_supplies():
    """Hozirgi faol ta'minlashlarni (supply) oladi."""
    url = f"{UZUM_API_BASE}/v1/fbs/supplies"
    params = {"shopId": SHOP_ID, "page": 0, "size": 20}
    resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
    if resp.status_code == 200:
        return resp.json().get("payload", {}).get("supplies", [])
    logging.error(f"Ta'minlashlarni olishda xato ({resp.status_code}): {resp.text}")
    return []


def cancel_supply(supply_id):
    """Faqat 1 ta tanlangan ta'minlashni bekor qiladi."""
    url = f"{UZUM_API_BASE}/v1/fbs/supply/{supply_id}/cancel"
    resp = requests.post(url, headers=HEADERS, timeout=15)
    return resp.status_code in (200, 201, 204), resp.text


def create_supply(btp_id: str, slot_id, order_ids: list):
    """Hamma buyurtmalarni belgilab, bitta yangi ta'minlash yaratadi."""
    url = f"{UZUM_API_BASE}/v1/fbs/supply"
    payload = {
        "shopId": int(SHOP_ID),
        "pointId": btp_id,
        "slotId": slot_id,
        "orderIds": order_ids
    }
    resp = requests.post(url, headers=HEADERS, json=payload, timeout=15)
    return resp.status_code in (200, 201, 204), resp.text


def main():
    new_orders = get_new_orders()
    if not new_orders:
        logging.info("Yangi buyurtma yo'q. Chiqamiz.")
        return

    new_order_ids = [o["id"] for o in new_orders]
    logging.info(f"Yangi buyurtmalar topildi: {new_order_ids}")

    # 1. BTP dagi bo'sh joylarni tekshiramiz
    slots = get_available_slots(TARGET_BTP_ID)
    # 10 tadan ko'p joyi bor eng yaqin sanani topamiz
    suitable_slot = next((s for s in slots if s.get("freeCount", 0) > MIN_FREE_SLOTS), None)

    if not suitable_slot:
        send_telegram(
            f"⚠️ <b>Yangi FBS buyurtma ({len(new_order_ids)} ta) tushdi!</b>\n"
            f"Lekin tanlangan BTP da <b>{MIN_FREE_SLOTS} tadan ko'p bo'sh joy yo'q</b>.\n"
            f"Mavjud ta'minlashlarga tegilmadi. Iltimos, qo'lda tekshiring!"
        )
        return

    target_date = suitable_slot["date"]
    target_slot_id = suitable_slot["slotId"]
    free_count = suitable_slot["freeCount"]

    # 2. Aynan o'sha sanadagi mavjud ta'minlashni qidiramiz (faqat 1 tasini!)
    supplies = get_existing_supplies()
    same_date_supply = next(
        (sup for sup in supplies if sup.get("date") == target_date and sup.get("status") != "CANCELLED"),
        None
    )

    all_order_ids = list(new_order_ids)

    if same_date_supply:
        old_supply_id = same_date_supply["id"]
        old_order_ids = same_date_supply.get("orderIds", [])

        # Avval eski 1 ta ta'minlashni bekor qilamiz
        ok, err = cancel_supply(old_supply_id)
        if not ok:
            send_telegram(
                f"❌ <code>{old_supply_id}</code> ({target_date}) ta'minlashini bekor qilib bo'lmadi!\n"
                f"Xato: {err}"
            )
            return

        # Eski buyurtmalarni ham ro'yxatga qo'shamiz
        all_order_ids = list(set(old_order_ids + new_order_ids))
        logging.info(f"Eski ta'minlash {old_supply_id} bekor qilindi. Jami buyurtmalar: {len(all_order_ids)} ta")

    # 3. Hamma buyurtmani bitta qilib yangi ta'minlash yaratamiz
    ok, resp_text = create_supply(TARGET_BTP_ID, target_slot_id, all_order_ids)
    if ok:
        send_telegram(
            f"✅ <b>Ta'minlash muvaffaqiyatli birlashtirildi!</b>\n"
            f"📅 Sana: <b>{target_date}</b> (bo'sh joy: {free_count} ta)\n"
            f"📦 Jami buyurtmalar: <b>{len(all_order_ids)} ta</b>\n"
            f"🆔 Yangi tushganlar: <code>{', '.join(map(str, new_order_ids))}</code>"
        )
    else:
        send_telegram(
            f"❌ Yangi ta'minlash yaratishda xato!\n"
            f"Sana: {target_date}\n"
            f"Buyurtmalar: {all_order_ids}\n"
            f"Xato: {resp_text}"
        )


if __name__ == "__main__":
    main()
