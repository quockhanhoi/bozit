from module.utils import (
    parse_cookie_string,
    generate_offline_threading_id,
    generate_session_id,
    generate_client_id,
    json_minimal,
    get_headers,
    dataGetHome
)
import json
import random
import paho.mqtt.client as mqtt
from urllib.parse import urlparse
import ssl
import time
from typing import Callable, Optional


class FacebookMQTTShareContact:    
    def __init__(self, cookies: str, options: dict = None):
        if options is None:
            options = {
                "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36",
                "online": True,
            }
        self.cookies = cookies
        self.options = options
        self.dataFB = dataGetHome(cookies)
        cookie_dict = parse_cookie_string(cookies)
        self.user_id = cookie_dict.get("c_user")
        if not self.user_id:
            raise Exception("Unable to extract user ID from cookies")
        self.mqtt_client = None
        self.req_callbacks = {}
        self.req_id_counter = 0
        self.connected = False
    def connect(self):
        print("Connecting to Facebook MQTT...")
        session_id = generate_session_id()
        client_id = generate_client_id()
        user_config = {
            "a": self.options["user_agent"],
            "u": self.user_id,
            "s": session_id,
            "chat_on": self.options["online"],
            "fg": False,
            "d": client_id,
            "ct": "websocket",
            "aid": "219994525426954",
            "mqtt_sid": "",
            "cp": 3,
            "ecp": 10,
            "st": [],
            "pm": [],
            "dc": "",
            "no_auto_fg": True,
            "gas": None,
            "pack": [],
        }
        host = f"wss://edge-chat.facebook.com/chat?sid={session_id}&cid={client_id}"
        cookie_dict = parse_cookie_string(self.cookies)
        cookie_str = "; ".join([f"{k}={v}" for k, v in cookie_dict.items()])
        mqtt_options = {
            "client_id": "mqttwsclient",
            "username": json_minimal(user_config),
            "clean": True,
            "ws_options": {
                "headers": {
                    "Cookie": cookie_str,
                    "Origin": "https://www.facebook.com",
                    "User-Agent": self.options["user_agent"],
                    "Referer": "https://www.facebook.com/",
                    "Host": "edge-chat.facebook.com",
                },
            },
            "keepalive": 10,
        }
        self.mqtt_client = mqtt.Client(
            client_id=mqtt_options["client_id"],
            clean_session=mqtt_options["clean"],
            protocol=mqtt.MQTTv31,
            transport="websockets",
        )
        self.mqtt_client.tls_set(
            certfile=None, 
            keyfile=None, 
            cert_reqs=ssl.CERT_NONE, 
            tls_version=ssl.PROTOCOL_TLSv1_2
        )
        self.mqtt_client.tls_insecure_set(True)
        self.mqtt_client.on_connect = self._on_connect
        self.mqtt_client.on_message = self._on_message
        self.mqtt_client.on_disconnect = self._on_disconnect
        self.mqtt_client.username_pw_set(username=mqtt_options["username"])
        parsed_host = urlparse(host)
        self.mqtt_client.ws_set_options(
            path=f"{parsed_host.path}?{parsed_host.query}",
            headers=mqtt_options["ws_options"]["headers"],
        )
        self.mqtt_client.connect(
            host=mqtt_options["ws_options"]["headers"]["Host"],
            port=443,
            keepalive=mqtt_options["keepalive"],
        )
        self.mqtt_client.loop_start()
        timeout = 10
        start_time = time.time()
        while not self.connected and (time.time() - start_time) < timeout:
            time.sleep(0.1)
        if not self.connected:
            raise Exception("Failed to connect to MQTT server")
        print("Connected to Facebook MQTT successfully!")
    def _on_connect(self, client: mqtt.Client, userdata, flags, rc):
        if rc == 0:
            print(f"MQTT Connected with result code {rc}")
            self.connected = True
            client.subscribe("/ls_resp", qos=1)
            client.publish(
                topic="/ls_app_settings",
                payload=json_minimal({
                    "ls_fdid": "", 
                    "ls_sv": "6928813347213944"
                }),
                qos=1,
                retain=False,
            )
        else:
            print(f"MQTT Connection failed with code {rc}")
    def _on_message(self, client, userdata, msg: mqtt.MQTTMessage):
        if msg.topic == "/ls_resp":
            try:
                payload_str = msg.payload.decode("utf-8")
                parsed = json.loads(payload_str)
                if "request_id" in parsed and parsed["request_id"] in self.req_callbacks:
                    callback = self.req_callbacks[parsed["request_id"]]
                    if "payload" in parsed:
                        response_payload = json.loads(parsed["payload"])
                        if "error" in response_payload:
                            error_msg = response_payload["error"].get("description", "Unknown error")
                            callback(None, error_msg)
                        else:
                            callback({"success": True}, None)
                    else:
                        callback({"success": True}, None)
                    del self.req_callbacks[parsed["request_id"]]
            except Exception as e:
                print(f"Error processing MQTT message: {e}")
    def _on_disconnect(self, client, userdata, rc):
        print(f"MQTT Disconnected with code {rc}")
        self.connected = False
    def share_contact(self, contact_id: str, thread_id: str, text: str = "", callback: Optional[Callable] = None):
        if not self.connected:
            raise Exception("MQTT client not connected. Call connect() first.")
        self.req_id_counter += 1
        request_id = self.req_id_counter
        task_payload = {
            "contact_id": contact_id,
            "sync_group": 1,
            "text": text or "",
            "thread_id": thread_id
        }
        task = {
            "label": 359, 
            "payload": json_minimal(task_payload),
            "queue_name": "xma_open_contact_share", 
            "task_id": random.randint(0, 1000),
            "failure_count": None,
        }
        main_payload = {
            "tasks": [task],
            "epoch_id": generate_offline_threading_id(),
            "version_id": "7214102258676893", 
        }
        message = {
            "app_id": "2220391788200892", 
            "payload": json_minimal(main_payload),
            "request_id": request_id,
            "type": 3  
        }
        if callback:
            self.req_callbacks[request_id] = callback
        try:
            result = self.mqtt_client.publish(
                topic="/ls_req",
                payload=json_minimal(message),
                qos=1,
                retain=False,
            )
            if result.rc == mqtt.MQTT_ERR_SUCCESS:
                print(f"Contact share request sent successfully. Request ID: {request_id}")
                return True
            else:
                print(f"Failed to send contact share request. Error code: {result.rc}")
                if request_id in self.req_callbacks:
                    del self.req_callbacks[request_id]
                return False
        except Exception as e:
            print(f"Error sending contact share: {e}")
            if request_id in self.req_callbacks:
                del self.req_callbacks[request_id]
            return False
    def disconnect(self):
        if self.mqtt_client:
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect()
            self.connected = False
            print("Disconnected from Facebook MQTT")


def create_share_contact_client(cookies: str, user_agent: str = None) -> FacebookMQTTShareContact:
    options = {
        "user_agent": user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36",
        "online": True,
    }
    client = FacebookMQTTShareContact(cookies, options)
    client.connect()
    return client


def share_contact_simple(cookies: str, contact_id: str, thread_id: str, text: str = "") -> bool:
    success = False
    def callback(response, error):
        nonlocal success
        if error:
            print(f"Error sharing contact: {error}")
            success = False
        else:
            print("Contact shared successfully!")
            success = True
    try:
        client = create_share_contact_client(cookies)
        if client.share_contact(contact_id, thread_id, text, callback):
            start_time = time.time()
            while len(client.req_callbacks) > 0 and (time.time() - start_time) < 10:
                time.sleep(0.1)
        client.disconnect()
        return success
    except Exception as e:
        print(f"Error in share_contact_simple: {e}")
        return False


    COOKIES = ""
    CONTACT_ID = ""
    THREAD_ID = ""  
    MESSAGE_TEXT = ""
    success = share_contact_simple(COOKIES, CONTACT_ID, THREAD_ID, MESSAGE_TEXT)
    print(f"Share contact result: {success}")
    try:
        client = create_share_contact_client(COOKIES)
        def on_share_result(response, error):
            if error:
                print(f"Share failed: {error}")
            else:
                print("Share successful!")
        client.share_contact(CONTACT_ID, THREAD_ID, "Contact 1", on_share_result)
        client.share_contact("another_contact_id", THREAD_ID, "Contact 2", on_share_result)
        time.sleep(5)
        client.disconnect()
    except Exception as e:
        print(f"Error: {e}")