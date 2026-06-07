import requests
import time
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

def telegram_api_url(method):
    return f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"

def send_message(text):
    response = requests.post(
        telegram_api_url("sendMessage"),
        data={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text
        },
        timeout=10
    )

    print("sendMessage status:", response.status_code)
    print("sendMessage response:", response.text)

def get_updates():
    response = requests.get(
        telegram_api_url("getUpdates"),
        timeout=10
    )

    print("getUpdates status:", response.status_code)
    print("getUpdates response:", response.text)

def wait_for_cancel(seconds=15):
    print(f"Send /cancel to your bot within {seconds} seconds...")

    response = requests.get(telegram_api_url("getUpdates"), timeout=10)
    data = response.json()
    updates = data.get("result", [])

    if updates:
        offset = updates[-1]["update_id"] + 1
    else:
        offset = None

    start_time = time.time()

    while time.time() - start_time < seconds:
        params = {"timeout": 5}
        if offset is not None:
            params["offset"] = offset

        response = requests.get(
            telegram_api_url("getUpdates"),
            params=params,
            timeout=10
        )

        data = response.json()
        updates = data.get("result", [])

        for update in updates:
            offset = update["update_id"] + 1

            message = update.get("message", {})
            text = message.get("text", "").strip().lower()
            chat_id = str(message.get("chat", {}).get("id", ""))

            print("Received:", text, "from chat:", chat_id)

            if chat_id == str(TELEGRAM_CHAT_ID) and text == "/cancel":
                print("Cancel command detected.")
                send_message("Cancel command received successfully.")
                return True

        time.sleep(1)

    print("No cancel command received.")
    return False

print("Testing Telegram configuration...")
print("Bot token loaded:", TELEGRAM_BOT_TOKEN[:8] + "...")
print("Chat ID loaded:", TELEGRAM_CHAT_ID)

print("\n1. Testing getUpdates...")
get_updates()

print("\n2. Testing sendMessage...")
send_message("SmartFlood Telegram test message.")

print("\n3. Testing /cancel command...")
wait_for_cancel(15)

print("\nTelegram test finished.")