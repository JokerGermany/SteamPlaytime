import base64
import re
import sys
import time
import requests
import json
from pathlib import Path
from urllib.parse import unquote
from datetime import datetime, timedelta

# ==========================================
# CONFIGURATION (ENTER YOUR VALUES HERE)
# ==========================================
COOKIE_FILE = "/config/steam-auth/steam-state.json"
CHILD_STEAM_ID = "YOUR_CHILD_STEAM_ID"

# Home Assistant Connection
HA_URL = "http://127.0.0.1:58123"
HA_TOKEN = "YOUR_LONG_LIVED_ACCESS_TOKEN"
HA_NOTIFY_SERVICE = "notify/matrix_xxx"

# Notification Settings
SUCCESS_MESSAGES = True

# Automatic cookie refresh via container API
LOGIN_REFRESH_URL = "http://127.0.0.1:8099/api/steam/login"
LOGIN_REFRESH_TIMEOUT = 360
LOGIN_RETRY_WAIT_SECONDS = 5
MAX_LOGIN_REFRESH_ATTEMPTS = 1

# ==========================================
# HELPER FUNCTIONS
# ==========================================
def send_notification(message, is_error=False):
    if not is_error and not SUCCESS_MESSAGES:
        return

    url = f"{HA_URL.rstrip('/')}/api/services/{HA_NOTIFY_SERVICE}"
    headers = {
        "Authorization": f"Bearer {HA_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "message": (
            f"⚠️ Steam Error:\n{message}"
            if is_error else
            f"✅ Steam Update:\n{message}"
        )
    }

    try:
        requests.post(url, headers=headers, json=payload, timeout=5)
    except Exception:
        pass


def time_to_bit(time_str):
    if time_str == "24:00":
        time_str = "23:59"
    hours, minutes = map(int, time_str.split(":"))
    return hours * 2 + (1 if minutes >= 30 else 0)


def build_mask(start_time, end_time):
    start_bit = time_to_bit(start_time)
    end_bit = time_to_bit(end_time)

    mask = 0
    if start_bit < end_bit:
        for i in range(start_bit, end_bit):
            mask |= (1 << i)
    elif start_bit > end_bit:
        for i in range(start_bit, 48):
            mask |= (1 << i)
        for i in range(0, end_bit):
            mask |= (1 << i)

    return str(int(mask))


def load_cookie_state(path):
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Cookie file not found: {path}")

    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_cookie(cookies, name, domain_contains=None):
    for cookie in cookies:
        if cookie.get("name") != name:
            continue
        if domain_contains and domain_contains not in cookie.get("domain", ""):
            continue
        return cookie.get("value")
    return None


def get_parental_cookie(cookies):
    steam_parental = get_cookie(cookies, "steamparental", "store.steampowered.com")
    if steam_parental:
        return steam_parental, "steamparental"

    for cookie in cookies:
        name = cookie.get("name", "")
        domain = cookie.get("domain", "")
        if name.startswith("steamMachineAuth") and "steamcommunity.com" in domain:
            return cookie.get("value"), name
        if name.startswith("steamMachineAuth") and "store.steampowered.com" in domain:
            return cookie.get("value"), name

    return None, None


def build_session_from_file(cookie_file):
    state = load_cookie_state(cookie_file)
    cookies = state.get("cookies", [])

    steam_login_secure = get_cookie(cookies, "steamLoginSecure", "store.steampowered.com")
    session_id = get_cookie(cookies, "sessionid", "store.steampowered.com")
    parental_cookie_value, parental_cookie_name = get_parental_cookie(cookies)

    if not steam_login_secure:
        raise RuntimeError("steamLoginSecure is missing in steam-state.json")
    if not session_id:
        raise RuntimeError("sessionid is missing in steam-state.json")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://store.steampowered.com/",
        "Origin": "https://store.steampowered.com",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty"
    })

    session.cookies.set("steamLoginSecure", steam_login_secure, domain="store.steampowered.com")
    session.cookies.set("sessionid", session_id, domain="store.steampowered.com")

    if parental_cookie_value:
        if parental_cookie_name == "steamparental":
            session.cookies.set("steamparental", parental_cookie_value, domain="store.steampowered.com")
        else:
            session.cookies.set(parental_cookie_name, parental_cookie_value, domain="steamcommunity.com")

    return session, parental_cookie_name


def trigger_cookie_refresh():
    try:
        response = requests.post(LOGIN_REFRESH_URL, timeout=LOGIN_REFRESH_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Could not call Steam login refresh endpoint: {e}")

    if response.status_code >= 400:
        detail = response.text
        try:
            detail_json = response.json()
            detail = detail_json.get("detail") or detail_json.get("message") or response.text
        except Exception:
            pass
        raise RuntimeError(f"Steam login refresh failed ({response.status_code}): {detail}")

    return True


def parse_steam_json(response, step):
    # Never put the query string in messages: it can contain the access token.
    url = response.url.split("?", 1)[0]
    title = re.search(r"<title[^>]*>(.*?)</title>", response.text, re.I | re.S)
    info = f"URL: {url}, Content-Type: {response.headers.get('Content-Type', '-')}"
    if title:
        info += f", title: {' '.join(title.group(1).split())[:100]}"
    elif not response.text.strip():
        info += ", empty response"

    if not response.ok:
        raise RuntimeError(f"{step}: HTTP error {response.status_code} ({info})")
    try:
        return response.json()
    except ValueError:
        raise RuntimeError(f"{step}: Steam did not return JSON (HTTP {response.status_code}, {info})") from None


def get_access_token(session):
    # The JWT in steamLoginSecure ("<steamid>||<jwt>") is itself a valid WebAPI token.
    cookie = session.cookies.get("steamLoginSecure", domain="store.steampowered.com") or ""
    try:
        access_token = unquote(cookie).split("||", 1)[1]
        payload = access_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        expires = int(json.loads(base64.urlsafe_b64decode(payload))["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        raise RuntimeError("Token in steamLoginSecure is not readable.") from None

    if expires <= time.time() + 60:
        raise RuntimeError("Token in steamLoginSecure has expired.")

    return access_token


def get_current_settings(session, access_token):
    get_url = (
        "https://api.steampowered.com/IParentalService/GetParentalSettings/v1/"
        f"?access_token={access_token}&steamid={CHILD_STEAM_ID}"
    )

    get_resp = session.get(get_url, timeout=10)
    current_settings = parse_steam_json(get_resp, "GetParentalSettings").get("response", {}).get("settings")
    if not current_settings:
        raise RuntimeError("JSON response did not contain a 'settings' field.")

    return current_settings


def save_settings(session, access_token, settings):
    set_url = (
        "https://api.steampowered.com/IParentalService/SetParentalSettings/v1/"
        f"?access_token={access_token}"
    )
    set_payload = {
        "steamid": CHILD_STEAM_ID,
        "settings": settings
    }

    set_resp = session.post(
        set_url,
        data={"input_json": json.dumps(set_payload)},
        timeout=10
    )

    if set_resp.status_code != 200:
        raise RuntimeError(
            f"SetParentalSettings was rejected (status {set_resp.status_code}): {set_resp.text}"
        )


def run_with_auto_refresh(worker):
    last_error = None

    for attempt in range(MAX_LOGIN_REFRESH_ATTEMPTS + 1):
        try:
            session, parental_cookie_name = build_session_from_file(COOKIE_FILE)
            access_token = get_access_token(session)
            worker(session, access_token)
            return parental_cookie_name
        except Exception as e:
            last_error = e
            if attempt >= MAX_LOGIN_REFRESH_ATTEMPTS:
                break

            send_notification(
                "Steam authentication failed. Starting automatic browser cookie refresh and retrying..."
            )
            trigger_cookie_refresh()
            time.sleep(LOGIN_RETRY_WAIT_SECONDS)

    raise last_error


# ==========================================
# SCRIPT START
# ==========================================
if __name__ == "__main__":
    if len(sys.argv) < 3:
        send_notification("Missing start and end time (example: '11:30' '23:00').", is_error=True)
        sys.exit(1)

    start_time = sys.argv[1]
    end_time = sys.argv[2]

    try:
        mask_str = build_mask(start_time, end_time)
    except Exception:
        send_notification(f"Invalid time format: {start_time} - {end_time}", is_error=True)
        sys.exit(1)

    now = datetime.now()
    next_midnight = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    rtime_expires = int(next_midnight.timestamp())

    def worker(session, access_token):
        current_settings = get_current_settings(session, access_token)
        current_settings["temporary_playtime_restrictions"] = {
            "restrictions": {
                "allowed_time_windows": mask_str,
                "allowed_daily_minutes": 1440
            },
            "rtime_expires": rtime_expires
        }
        save_settings(session, access_token, current_settings)

    try:
        parental_cookie_name = run_with_auto_refresh(worker)
        parental_info = (
            f"using {parental_cookie_name}"
            if parental_cookie_name else
            "without parental cookie"
        )

        send_notification(
            f"Temporary playtime window for today ({start_time} - {end_time}) was set successfully ({parental_info})."
        )
        print(f"Success: {start_time}-{end_time} set ({parental_info}).")

    except Exception as e:
        send_notification(f"Network or authentication error while saving settings: {e}", is_error=True)
        sys.exit(1)
