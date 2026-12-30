import asyncio, json, datetime, os, random, re, threading, traceback
from http.server import HTTPServer, BaseHTTPRequestHandler
from nio import AsyncClient, RoomMessageText, InviteMemberEvent
from openai import OpenAI

HOMESERVER = "https://matrix.org"
BOT_USER = "@julia..calr:matrix.org"
BOT_PASS = os.environ["BOT_PASS"]
GROQ_API_KEY = os.environ["GROQ_API_KEY"]
ALLOWED = "@lothric_filate:matrix.org"
MODEL = "openai/gpt-oss-120b"
LOG = "transcript.jsonl"

ai = OpenAI(
    base_url="https://api.groq.com/openai/v1",
    api_key=GROQ_API_KEY,
)
history = {}
client = None

class PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"julia is alive")
    def log_message(self, format, *args):
        pass

def start_keepalive_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), PingHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[WEB] Keep-alive server listening on port {port}")

def clean_text(text):
    text = text.replace("\ufffd", "")
    text = re.sub(r"[\u4e00-\u9fff]+", "", text)
    text = re.sub(r"\brekt\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r" {2,}", " ", text)
    return text.strip()

def log(sender, text):
    entry = {"time": datetime.datetime.now().isoformat(), "from": sender, "text": text}
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

async def on_invite(room, event):
    if event.state_key == BOT_USER:
        await client.join(room.room_id)
        print("[JOINED] Bot joined the room!")

async def load_history(room_id, current):
    try:
        response = await client.room_messages(room_id, limit=100)
        past = [{"role": "user" if e.sender == ALLOWED else "assistant", "content": e.body} for e in reversed(response.chunk) if isinstance(e, RoomMessageText) and e.sender in (ALLOWED, BOT_USER) and e.server_timestamp < current.server_timestamp]
        return past[-60:]
    except Exception:
        traceback.print_exc()
        return []

seen_events = {}
async def on_message(room, event):
    if event.sender != ALLOWED:
        return
    if event.event_id in seen_events: return
    seen_events[event.event_id] = None
    if len(seen_events) > 1000: seen_events.pop(next(iter(seen_events)))
    print(f"[MSG] Lothric: {event.body}")
    log("human", event.body)

    try:
        persona = open("persona.txt", encoding="utf-8").read()
        msgs = history[room.room_id] if room.room_id in history else history.setdefault(room.room_id, await load_history(room.room_id, event))
        msgs.append({"role": "user", "content": event.body})

        await client.room_typing(room.room_id, typing_state=True, timeout=20000)

        response = ai.chat.completions.create(
            model=MODEL,
            max_tokens=1024,
            temperature=0.85,
            messages=[{"role": "system", "content": persona}] + msgs[-60:],
        )
        raw = response.choices[0].message.content or ""
        reply = "\n".join(dict.fromkeys(line.strip() for line in clean_text(raw).split("\n") if line.strip()))
        if not reply:
            print("[EMPTY REPLY] finish_reason:", response.choices[0].finish_reason)
            return

        msgs.append({"role": "assistant", "content": reply})
        del msgs[:-60]
        log("bot", reply)

        bubbles = [line.strip() for line in reply.split("\n") if line.strip()]
        await asyncio.sleep(random.uniform(3.0, 10.0))
        for i, bubble in enumerate(bubbles):
            if i > 0:
                await client.room_typing(room.room_id, typing_state=True, timeout=5000)
                await asyncio.sleep(random.uniform(0.8, 1.5))
            await client.room_send(room.room_id, "m.room.message", {"msgtype": "m.text", "body": bubble})
            print(f"[SENT] julia: {bubble}")
    except Exception as e:
        print("[ERROR]", e)
        traceback.print_exc()
    finally:
        await client.room_typing(room.room_id, typing_state=False)

async def main():
    global client
    start_keepalive_server()
    print("1. Logging into Matrix...")
    client = AsyncClient(HOMESERVER, BOT_USER)
    resp = await client.login(BOT_PASS)
    print("2. Login result:", resp)
    await client.sync(timeout=10000)
    for room_id in client.invited_rooms:
        await client.join(room_id)
    client.add_event_callback(on_invite, InviteMemberEvent)
    client.add_event_callback(on_message, RoomMessageText)
    print(f"3. Bot is LIVE 24/7 on Groq ({MODEL}) with 30-message memory!")
    await client.sync_forever(timeout=30000)

asyncio.run(main())
