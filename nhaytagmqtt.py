from module.utils import (
    parse_cookie_string,
    generate_offline_threading_id,
    generate_session_id,
    generate_client_id,
    json_minimal,
    gen_threading_id,
    get_headers,
    formAll,
    mainRequests,
    dataGetHome,
    get_from,
    dataSplit,
    clearHTML
)
import json
import random
import paho.mqtt.client as mqtt
from urllib.parse import urlparse
from typing import Callable
import re
import inspect
import ssl
import requests
import time
from io import BufferedReader
import concurrent.futures


def get_guid():
    return generate_client_id()


def format_id(id_str):
    return str(id_str)


def get_valid_mentions(text: str, mention: dict | list[dict]) -> list:
    if not isinstance(mention, dict) and not isinstance(mention, list):
        raise ValueError("Mentions must be a dict or list of dict")

    mentions = mention if isinstance(mention, list) else [mention]

    valid_mentions = []
    current_offset = 0
    for mention in mentions:
        if "id" in mention and "tag" in mention:
            provided_offset = mention.get("offset")
            tag_len = 0

            if type(provided_offset) is int:
                if provided_offset >= len(text):
                    break

                is_length_exceed = provided_offset + len(mention["tag"]) > len(text)
                tag_len = (
                    len(mention["tag"])
                    if not is_length_exceed
                    else len(text) - provided_offset
                )
                current_offset = provided_offset
            else:
                if current_offset >= len(text):
                    break

                find = text.find(mention["tag"], current_offset)
                if find != -1:
                    is_length_exceed = find + len(mention["tag"]) > len(text)
                    tag_len = (
                        len(mention["tag"])
                        if not is_length_exceed
                        else len(text) - find
                    )

                    current_offset = find

            valid_mentions.append(
                {
                    "i": mention["id"],
                    "o": current_offset,
                    "l": tag_len,
                }
            )

            current_offset += tag_len

    return valid_mentions


class FacebookMQTTClient:
    def __init__(self, cookies: str, options: dict = None):
        self.cookies = cookies
        self.dataFB = dataGetHome(cookies)
        self.user_id = self._extract_user_id()
        self.mqtt_client = None
        self.connected = False
        self.req_callbacks = {}
        self.ws_task_number = 0
        self.ws_req_number = 0
        default_options = {
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36",
            "online": True,
            "debug": False
        }
        if options:
            default_options.update(options)
        self.options = default_options
    def _extract_user_id(self):
        cookie_dict = parse_cookie_string(self.cookies)
        return cookie_dict.get("c_user")
    def _is_acceptable_attachment(self, attachment):
        return isinstance(attachment, BufferedReader) or (
            type(attachment) is tuple
            and len(attachment) == 3
            and (type(attachment[0]) is str and len(attachment[0]) > 0)
            and isinstance(attachment[1], BufferedReader)
            and type(attachment[2]) is str
        )
    def _upload_attachment(self, attachment):
        if not self._is_acceptable_attachment(attachment):
            raise ValueError(
                f"Attachment must be a BufferedReader or a tuple of (filename, BufferedReader, mimetype) not {type(attachment)}."
            )

        form_data = {
            "form": {"voice_clip": "true"},
            "attachment": {"farr": None},
        }

        if isinstance(attachment, BufferedReader):
            m = Magic(mime=True)
            mimetype = m.from_buffer(attachment.read())
            attachment.seek(0)

            form_data["attachment"]["farr"] = (
                "file",
                attachment,
                mimetype,
            )
        else:
            form_data["attachment"]["farr"] = attachment

        req_params = mainRequests(
            "https://www.facebook.com/ajax/mercury/upload.php",
            form_data["form"],
            self.cookies
        )
        req_params["files"] = {"farr": form_data["attachment"]["farr"]}
        res = requests.post(**req_params)
        if res.status_code != 200:
            raise Exception(f"Upload failed with status {res.status_code}")
        response_text = res.text
        if response_text.startswith("for(;;);"):
            response_text = response_text[9:]
        try:
            res_data = json.loads(response_text)
        except json.JSONDecodeError:
            raise Exception("Failed to parse upload response")
        if "error" in res_data:
            raise Exception(res_data["error"])

        metadata = res_data.get("payload", {}).get("metadata")
        return isinstance(metadata, list) and metadata[0] or metadata.get("0")
    def _upload_attachments(self, attachments: list):
        with concurrent.futures.ThreadPoolExecutor() as executor:
            results = executor.map(self._upload_attachment, attachments)
        return list(results)
    def _handle_attachments(self, attachments: list) -> dict:
        uploaded_attachments = self._upload_attachments(attachments)

        attachments_ids = {
            "image_ids": [],
            "other_ids": [],
        }
        for file in uploaded_attachments:
            if file["filetype"] == "image/gif":
                attachments_ids["other_ids"].append(file["gif_id"])
            elif file["filetype"].startswith("image"):
                attachments_ids["image_ids"].append(file["fbid"])
            else:
                got_id = (
                    file.get("fbid")
                    or file.get("gif_id")
                    or file.get("audio_id")
                    or file.get("video_id")
                    or file.get("file_id")
                )
                if got_id is not None:
                    attachments_ids["other_ids"].append(got_id)
                else:
                    print(f"Unknown file type: {json.dumps(file, indent=4)}")

        return attachments_ids
    def _make_send_task(self, task_payload: dict, thread_id: str):
        self.ws_task_number += 1
        task = {
            "failure_count": None,
            "label": "46",
            "payload": json.dumps(task_payload, separators=(",", ":")),
            "queue_name": str(thread_id),
            "task_id": self.ws_task_number,
        }
        return task
    def _add_reply_metadata(self, task_payload: dict, message_id: str):
        if message_id is not None:
            if type(message_id) is not str:
                raise ValueError("message_id must be a string")

            task_payload["reply_metadata"] = {
                "reply_source_id": message_id,
                "reply_source_type": 1,
                "reply_type": 0,
            }
    def connect(self):
        if self.connected:
            print("Already connected to MQTT")
            return
        print("Connecting to Facebook MQTT...")
        self._get_seq_id()
        chat_on = self.options["online"]
        foreground = False
        session_id = generate_session_id()
        user = {
            "a": self.options["user_agent"],
            "u": self.user_id,
            "s": session_id,
            "chat_on": chat_on,
            "fg": foreground,
            "d": get_guid(),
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

        host = f"wss://edge-chat.facebook.com/chat?sid={session_id}&cid={get_guid()}"
        cookie_dict = parse_cookie_string(self.cookies)
        cookie_str = "; ".join([f"{k}={v}" for k, v in cookie_dict.items()])

        client = mqtt.Client(
            client_id="mqttwsclient",
            clean_session=True,
            protocol=mqtt.MQTTv31,
            transport="websockets",
        )

        client.tls_set(certfile=None, keyfile=None, cert_reqs=ssl.CERT_NONE, tls_version=ssl.PROTOCOL_TLSv1_2)
        client.tls_insecure_set(True)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        client.username_pw_set(username=json_minimal(user))
        parsed_host = urlparse(host)
        client.ws_set_options(
            path=f"{parsed_host.path}?{parsed_host.query}",
            headers={
                "Cookie": cookie_str,
                "Origin": "https://www.facebook.com",
                "User-Agent": self.options["user_agent"],
                "Referer": "https://www.facebook.com/",
                "Host": "edge-chat.facebook.com",
            },
        )

        self.mqtt_client = client
        client.connect(
            host="edge-chat.facebook.com",
            port=443,
            keepalive=10,
        )
        client.loop_start()
        timeout = 10
        while not self.connected and timeout > 0:
            time.sleep(0.1)
            timeout -= 0.1
        if not self.connected:
            raise Exception("Failed to connect to MQTT within timeout")
        print("Connected to Facebook MQTT successfully!")
    def _get_seq_id(self):
        form = formAll(self.dataFB, "CometChatInboxQuery", "3336396659757871")
        form["queries"] = json_minimal({
            "o0": {
                "doc_id": "3336396659757871",
                "query_params": {
                    "limit": 1,
                    "before": None,
                    "tags": ["INBOX"],
                    "includeDeliveryReceipts": False,
                    "includeSeqID": True
                }
            }
        })
        req_params = mainRequests(
            "https://www.facebook.com/api/graphqlbatch/", 
            form, 
            self.cookies
        )
        try:
            res = requests.post(**req_params)
            response_text = res.text
            if response_text.startswith("for(;;);"):
                response_text = response_text[9:]
            response_parts = response_text.split("\n")
            first_part = response_parts[0]
            if first_part.strip():
                response_data = json.loads(first_part)
                if ("o0" in response_data and 
                    "data" in response_data["o0"] and 
                    "viewer" in response_data["o0"]["data"] and 
                    "message_threads" in response_data["o0"]["data"]["viewer"]):
                    self.last_seq_id = response_data["o0"]["data"]["viewer"]["message_threads"]["sync_sequence_id"]
                    if self.options["debug"]:
                        print(f"Got sequence ID: {self.last_seq_id}")
                else:
                    raise Exception("Could not find sync_sequence_id in response")
            else:
                raise Exception("Empty response from Facebook")
        except Exception as e:
            raise Exception(f"Failed to get sequence ID: {str(e)}")
    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            print("MQTT connected successfully")
            self.connected = True
            topics_minimal = ["/ls_resp"]
            for topic in topics_minimal:
                client.subscribe(topic, qos=1)
            client.publish(
                topic="/ls_app_settings",
                payload=json_minimal({
                    "ls_fdid": "", 
                    "ls_sv": "6928813347213944"
                }),
                qos=1,
                retain=False,
            )
            queue = {
                "sync_api_version": 10,
                "max_deltas_able_to_process": 1000,
                "delta_batch_size": 500,
                "encoding": "JSON",
                "entity_fbid": self.user_id,
                "initial_titan_sequence_id": self.last_seq_id,
                "device_params": None
            }
            client.publish(
                topic="/messenger_sync_create_queue",
                payload=json_minimal(queue),
                qos=1,
                retain=False,
            )
        else:
            print(f"MQTT connection failed with code {rc}")
    def _on_message(self, client, userdata, msg):
        if msg.topic == "/ls_resp":
            try:
                payload_str = msg.payload.decode("utf-8")
                parsed = json.loads(payload_str)
                if "payload" in parsed and "request_id" in parsed:
                    request_id = parsed["request_id"]
                    payload = json.loads(parsed["payload"])
                    callback = self.req_callbacks.get(request_id)
                    if callback:
                        mid_tid = self._get_mid_and_tid_from_resp_payload(payload)
                        error_msg = self._get_error_message_from_resp_payload(payload)
                        params = inspect.signature(callback).parameters
                        try:
                            if len(params) == 2:
                                callback(mid_tid, error_msg)
                            elif len(params) == 1:
                                callback(mid_tid if mid_tid else error_msg)
                            else:
                                callback()
                        except Exception as e:
                            if self.options["debug"]:
                                print(f"Callback error: {e}")
                        del self.req_callbacks[request_id]
                if self.options["debug"]:
                    print(f"Response received: {parsed}")
            except Exception as e:
                if self.options["debug"]:
                    print(f"Error processing MQTT message: {e}")
    def _on_disconnect(self, client, userdata, rc):
        self.connected = False
        print(f"MQTT disconnected with code {rc}")
    def _get_mid_and_tid_from_resp_payload(self, payload):
        try:
            if "actions" in payload:
                for action in payload["actions"]:
                    if "message_id" in action and "thread_fbid" in action:
                        return {
                            "message_id": action["message_id"],
                            "thread_id": action["thread_fbid"]
                        }
            return None
        except:
            return None
    def _get_error_message_from_resp_payload(self, payload):
        try:
            if "error" in payload:
                return payload["error"].get("description", "Unknown error")
            return None
        except:
            return None
    def send_message(self, text: str = None, mention: dict | list[dict] = None, 
                    attachment: BufferedReader | tuple[str, BufferedReader, str] | 
                    list[BufferedReader | tuple[str, BufferedReader, str]] = None,
                    thread_id: str = None, message_id: str = None, 
                    callback: Callable = None):        
        if not self.connected:
            raise ValueError("Not connected to MQTT. Call connect() first.")
        if thread_id is None:
            raise ValueError("thread_id is required")
        if text is None and attachment is None:
            raise ValueError("text or attachment required")
        self.ws_req_number += 1
        content = {
            "app_id": "2220391788200892",
            "payload": {
                "data_trace_id": None,
                "epoch_id": int(generate_offline_threading_id()),
                "tasks": [],
                "version_id": "7545284305482586",
            },
            "request_id": self.ws_req_number,
            "type": 3,
        }
        text = str(text) if text is not None else ""
        if len(text) > 0:
            task_payload = {
                "initiating_source": 0,
                "multitab_env": 0,
                "otid": generate_offline_threading_id(),
                "send_type": 1,
                "skip_url_preview_gen": 0,
                "source": 0,
                "sync_group": 1,
                "text": text,
                "text_has_links": 0,
                "thread_id": int(thread_id),
            }
            self._add_reply_metadata(task_payload, message_id)
            if mention is not None and len(text) > 0:
                valid_mentions = get_valid_mentions(text, mention)
                task_payload["mention_data"] = {
                    "mention_ids": ",".join([str(x["i"]) for x in valid_mentions]),
                    "mention_lengths": ",".join([str(x["l"]) for x in valid_mentions]),
                    "mention_offsets": ",".join([str(x["o"]) for x in valid_mentions]),
                    "mention_types": ",".join(["p" for _ in valid_mentions]),
                }
            task = self._make_send_task(task_payload, thread_id)
            self.ws_task_number += 1
            task_mark_payload = {
                "last_read_watermark_ts": int(time.time() * 1000),
                "sync_group": 1,
                "thread_id": int(thread_id),
            }
            task_mark = {
                "failure_count": None,
                "label": "21",
                "payload": json.dumps(task_mark_payload, separators=(",", ":")),
                "queue_name": str(thread_id),
                "task_id": self.ws_task_number,
            }
            content["payload"]["tasks"].append(task)
            content["payload"]["tasks"].append(task_mark)
        if attachment is not None:
            attachments = attachment if isinstance(attachment, list) else [attachment]
            attachments_ids = self._handle_attachments(attachments)
            image_ids = attachments_ids["image_ids"]
            other_ids = attachments_ids["other_ids"]
            if len(image_ids) > 0:
                task_image_payload = {
                    "attachment_fbids": image_ids,
                    "otid": generate_offline_threading_id(),
                    "send_type": 3,
                    "source": 0,
                    "sync_group": 1,
                    "text": None,
                    "thread_id": int(thread_id),
                }
                self._add_reply_metadata(task_image_payload, message_id)
                task_image = self._make_send_task(task_image_payload, thread_id)
                content["payload"]["tasks"].append(task_image)
            if len(other_ids) > 0:
                for other_id in other_ids:
                    task_other_payload = {
                        "attachment_fbids": [other_id],
                        "otid": generate_offline_threading_id(),
                        "send_type": 3,
                        "source": 0,
                        "sync_group": 1,
                        "text": None,
                        "thread_id": int(thread_id),
                    }
                    self._add_reply_metadata(task_other_payload, message_id)
                    task_other = self._make_send_task(task_other_payload, thread_id)
                    content["payload"]["tasks"].append(task_other)
        content["payload"] = json.dumps(content["payload"], separators=(",", ":"))
        if callback:
            self.req_callbacks[self.ws_req_number] = callback
        self.mqtt_client.publish(
            topic="/ls_req",
            payload=json.dumps(content, separators=(",", ":")),
            qos=1,
            retain=False,
        )
        if self.options["debug"]:
            print(f"Message sent with request_id: {self.ws_req_number}")
        return self.ws_req_number
    def disconnect(self):
        if self.mqtt_client and self.connected:
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect()
            self.connected = False
            print("Disconnected from MQTT")
    def __enter__(self):
        self.connect()
        return self
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()


def create_facebook_client(cookies: str, options: dict = None) -> FacebookMQTTClient:
    return FacebookMQTTClient(cookies, options)


def send_simple_message(cookies: str, thread_id: str, message: str, 
                       callback: Callable = None, options: dict = None):
    with create_facebook_client(cookies, options) as client:
        return client.send_message(text=message, thread_id=thread_id, callback=callback)


if __name__ == "__main__":
    cookies = ""
    thread_id = ""
    with create_facebook_client(cookies, {"debug": True}) as client:
        client.send_message(
            text="!",
            thread_id=thread_id,
            callback=lambda result, error: print(f"Message sent: {result}, Error: {error}")
        )
        client.send_message(
            text="",
            mention={"id": "", "tag": ""},
            thread_id=thread_id
        )
        time.sleep(5)
    client = create_facebook_client(cookies)
    client.connect()
    try:
        time.sleep(2)
    finally:
        client.disconnect()