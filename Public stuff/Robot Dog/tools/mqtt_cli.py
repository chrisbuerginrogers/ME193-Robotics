"""Send commands to the dog and watch what comes back.

    python mqtt_cli.py "type Hi on the matrix then tell me you are done"
    python mqtt_cli.py                 # interactive: type commands, Ctrl+C to quit
    python mqtt_cli.py --watch fred    # also listen on extra topics (e.g. "fred")

Prints everything on the reply topic, the status topic (compact) and any
--watch topics. Uses the same broker and WebSockets transport as the dog.
"""

import argparse
import json
import random
import sys
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "board" / "python"))
import config  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="*", help="command to send (omit for interactive)")
    ap.add_argument("--watch", nargs="*", default=[], help="extra topics to print")
    ap.add_argument("--wait", type=float, default=20, help="seconds to listen after a one-shot command")
    ap.add_argument("--tcp", action="store_true", help="plain TCP 1883 instead of WebSockets 8080")
    ap.add_argument("--to-status", action="store_true",
                    help="publish the message to the /status topic instead of /cmd")
    args = ap.parse_args()

    transport = "tcp" if args.tcp else "websockets"
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                    client_id=f"cli-{random.randint(0, 99999)}", transport=transport)
    if transport == "websockets":
        c.ws_set_options(path="/mqtt")
    ready = threading.Event()
    topics = [config.REPLY_TOPIC, config.STATUS_TOPIC] + args.watch

    def on_connect(client, userdata, flags, rc, props):
        for t in topics:
            client.subscribe(t)
        ready.set()

    def on_message(client, userdata, msg):
        text = msg.payload.decode(errors="replace")
        stamp = time.strftime("%H:%M:%S")
        if msg.topic == config.STATUS_TOPIC:
            try:
                d = json.loads(text)
                text = f"[{d.get('state')}] {d.get('doing')} (brain={d.get('brain')}, mqtt={d.get('mqtt')})"
            except Exception:
                pass
            print(f"{stamp}  status: {text}", flush=True)
        else:
            print(f"{stamp}  {msg.topic}: {text}", flush=True)

    c.on_connect, c.on_message = on_connect, on_message
    port = config.BROKER_WS_PORT if transport == "websockets" else config.BROKER_TCP_PORT
    c.connect(config.BROKER_HOST, port, keepalive=30)
    c.loop_start()
    if not ready.wait(15):
        sys.exit(f"couldn't reach {config.BROKER_HOST}:{port}")
    print(f"connected; commands go to {config.CMD_TOPIC}")

    def send(cmd):
        c.publish(config.STATUS_TOPIC if args.to_status else config.CMD_TOPIC, cmd, qos=1)
        print(f"{time.strftime('%H:%M:%S')}  sent: {cmd}", flush=True)

    try:
        if args.command:
            time.sleep(0.5)
            send(" ".join(args.command))
            time.sleep(args.wait)
        else:
            while True:
                line = input()
                if line.strip():
                    send(line.strip())
    except (KeyboardInterrupt, EOFError):
        pass
    c.loop_stop()
    c.disconnect()


if __name__ == "__main__":
    main()
