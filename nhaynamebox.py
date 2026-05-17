import requests
import json
import time
import random
import string
import re
import attr
from os.path import basename
from mimetypes import guess_type
def Headers(setCookies, dataForm=None, Host=None):
    if (Host == None): Host = "www.facebook.com"
    headers = {}
    headers["Host"] = Host
    headers["Connection"] = "keep-alive"
    if (dataForm != None):
        headers["Content-Length"] = str(len(dataForm))
    headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/86.0.4240.198 Safari/537.36"
    headers["Accept"] = "*/*"
    headers["Origin"] = "https://" + Host
    headers["Sec-Fetch-Site"] = "same-origin"
    headers["Sec-Fetch-Mode"] = "cors"
    headers["Sec-Fetch-Dest"] = "empty"
    headers["Referer"] = "https://" + Host
    headers["Accept-Language"] = "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7"
    return headers

def digitToChar(digit):
    if digit < 10:
        return str(digit)
    return chr(ord("a") + digit - 10)

def str_base(number, base):
    if number < 0:
        return "-" + str_base(-number, base)
    (d, m) = divmod(number, base)
    if d > 0:
        return str_base(d, base) + digitToChar(m)
    return digitToChar(m)

def parse_cookie_string(cookie_string):
    cookie_dict = {}
    cookies = cookie_string.split(";")

    for cookie in cookies:
        if "=" in cookie:
            key, value = cookie.split("=")
        else:
            pass
        try: 
            cookie_dict[key] = value
        except: 
            pass

    return cookie_dict

def dataSplit(string1, string2, numberSplit1=None, numberSplit2=None, HTML=None, amount=None, string3=None, numberSplit3=None, defaultValue=None):
    if (defaultValue): numberSplit1, numberSplit2 = 1, 0
    if (amount == None):
        return HTML.split(string1)[numberSplit1].split(string2)[numberSplit2]
    elif (amount == 3):
        return HTML.split(string1)[numberSplit1].split(string2)[numberSplit2].split(string3)[numberSplit3]

def formAll(dataFB, FBApiReqFriendlyName=None, docID=None, requireGraphql=None):
    __reg = attr.ib(0).counter
    _revision = attr.ib()
    __reg += 1 
    dataForm = {}
    if (requireGraphql == None):
        dataForm["fb_dtsg"] = dataFB["fb_dtsg"]
        dataForm["jazoest"] = dataFB["jazoest"]
        dataForm["__a"] = 1
        dataForm["__user"] =str(dataFB["FacebookID"])
        dataForm["__req"] = str_base(__reg, 36) 
        dataForm["__rev"] = dataFB["clientRevision"]
        dataForm["av"] = dataFB["FacebookID"]
        dataForm["fb_api_caller_class"] = "RelayModern"
        dataForm["fb_api_req_friendly_name"] = FBApiReqFriendlyName
        dataForm["server_timestamps"] = "true"
        dataForm["doc_id"] = str(docID)
    else:
        dataForm["fb_dtsg"] = dataFB["fb_dtsg"]
        dataForm["jazoest"] = dataFB["jazoest"]
        dataForm["__a"] = 1
        dataForm["__user"] =str(dataFB["FacebookID"])
        dataForm["__req"] = str_base(__reg, 36) 
        dataForm["__rev"] = dataFB["clientRevision"]
        dataForm["av"] = dataFB["FacebookID"]

    return dataForm

def clearHTML(text):
    regex = re.compile(r'<[^>]+>')
    return regex.sub('', text)

def mainRequests(urlRequests, dataForm, setCookies):
    return {
        "headers": Headers(setCookies, dataForm),
        "timeout": 5,
        "url": urlRequests,
        "data": dataForm,
        "cookies": parse_cookie_string(setCookies),
        "verify": True
    }

def generate_session_id():
    return random.randint(1, 2 ** 53)

def generate_client_id():
    def gen(length):
        return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))
    return gen(8) + '-' + gen(4) + '-' + gen(4) + '-' + gen(4) + '-' + gen(12)

def json_minimal(data):
    return json.dumps(data, separators=(",", ":"))

def _set_chat_on(value):
    return json_minimal(value)

def gen_threading_id():
    return str(
        int(format(int(time.time() * 1000), "b") + 
        ("0000000000000000000000" + 
        format(int(random.random() * 4294967295), "b"))
        [-22:], 2)
    )

def require_list(list_):
    if isinstance(list_, list):
        return set(list_)
    else:
        return set([list_])

def get_files_from_paths(filenames):
    files = [filenames, open(filenames, "rb"), guess_type(filenames)[0]]
    yield files

def dataGetHome(setCookies):
    user_agents = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/108.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/108.0.0.0 Safari/537.36"
    ]
    dictValueSaved = {}
    try:
        c_user = re.search(r"c_user=(\d+)", setCookies)
        if c_user:
            dictValueSaved["FacebookID"] = c_user.group(1)
        else:
            dictValueSaved["FacebookID"] = "Unable to retrieve data for FacebookID. Cookie không hợp lệ."
    except:
        dictValueSaved["FacebookID"] = "Unable to retrieve data for FacebookID. It's possible that they have been deleted or modified."
    headers = {
        'Cookie': setCookies,
        'User-Agent': random.choice(user_agents),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,/;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9,vi;q=0.8',
        'Sec-Fetch-Dest': 'document',
        'Sec-Fetch-Mode': 'navigate',
        'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1',
        'Upgrade-Insecure-Requests': '1'
    }
    sites_to_try = ['https://www.facebook.com', 'https://mbasic.facebook.com', 'https://m.facebook.com']
    fb_dtsg_found = False
    jazoest_found = False
    params_to_extract = {
        "fb_dtsg": None,
        "fb_dtsg_ag": None,
        "jazoest": None,
        "hash": None,
        "sessionID": None,
        "clientRevision": None
    }
    for site in sites_to_try:
        if fb_dtsg_found and jazoest_found:
            break
        try:
            response = requests.get(site, headers=headers)
            if not fb_dtsg_found:
                fb_dtsg_match = re.search(r'"token":"(.*?)"', response.text)
                if not fb_dtsg_match:
                    fb_dtsg_match = re.search(r'name="fb_dtsg" value="(.*?)"', response.text)
                if fb_dtsg_match:
                    params_to_extract["fb_dtsg"] = fb_dtsg_match.group(1)
                    fb_dtsg_found = True
            if not jazoest_found:
                jazoest_match = re.search(r'jazoest=(\d+)', response.text)
                if jazoest_match:
                    params_to_extract["jazoest"] = jazoest_match.group(1)
                    jazoest_found = True
            fb_dtsg_ag_match = re.search(r'async_get_token":"(.*?)"', response.text)
            if fb_dtsg_ag_match:
                params_to_extract["fb_dtsg_ag"] = fb_dtsg_ag_match.group(1)
            hash_match = re.search(r'hash":"(.*?)"', response.text)
            if hash_match:
                params_to_extract["hash"] = hash_match.group(1)
            session_match = re.search(r'sessionId":"(.*?)"', response.text)
            if session_match:
                params_to_extract["sessionID"] = session_match.group(1)
            revision_match = re.search(r'client_revision":(\d+)', response.text)
            if revision_match:
                params_to_extract["clientRevision"] = revision_match.group(1)
        except Exception as e:
            continue
    for param, value in params_to_extract.items():
        if value:
            dictValueSaved[param] = value
        else:
            dictValueSaved[param] = f"Unable to retrieve data for {param}. It's possible that they have been deleted or modified."
    dictValueSaved["__rev"] = "1015919737"
    dictValueSaved["__req"] = "1b"
    dictValueSaved["__a"] = "1"
    dictValueSaved["cookieFacebook"] = setCookies
    return dictValueSaved
class fbTools:
    def __init__(self, dataFB, threadID):
        self.threadID = threadID
        self.dataGet = None
        self.dataFB = dataFB
        self.ProcessingTime = None

    def getAllThreadList(self):
        randomNumber = str(int(format(int(time.time() * 1000), "b") + ("0000000000000000000000" + format(int(random.random() * 4294967295), "b"))[-22:], 2))
        dataForm = formAll(self.dataFB, requireGraphql=0)

        dataForm["queries"] = json.dumps({
            "o0": {
                "doc_id": "3336396659757871",
                "query_params": {
                    "limit": 1,
                    "before": None,
                    "tags": ["INBOX"],
                    "includeDeliveryReceipts": False,
                    "includeSeqID": True,
                }
            }
        })

        response = requests.post(**mainRequests("https://www.facebook.com/api/graphqlbatch/", dataForm, self.dataFB["cookieFacebook"]))
        self.dataGet = response.text.split('{"successful_results"')[0]
        self.ProcessingTime = response.elapsed.total_seconds()

        if not self.dataGet.strip():
            raise ValueError("Không nhận được dữ liệu từ Facebook. Có thể cookie đã hết hạn hoặc bị chặn.")

        try:
            parsed = json.loads(self.dataGet)
            self.last_seq_id = parsed["o0"]["data"]["viewer"]["message_threads"]["sync_sequence_id"]
        except Exception as e:
            print("Lỗi khi đọc JSON:")
            print("Dữ liệu trả về:", self.dataGet[:500])
            raise e

        return True

    def typeCommand(self, commandUsed):
        listData = []
        try:
            getData = json.loads(self.dataGet)["o0"]["data"]["viewer"]["message_threads"]["nodes"]
        except:
            return json.loads(self.dataGet)["o0"]["errors"][0]["summary"]

        dataThread = None
        for getNeedIDThread in getData:
            if str(getNeedIDThread["thread_key"]["thread_fbid"]) == str(self.threadID):
                dataThread = getNeedIDThread

        if dataThread is not None:
            if commandUsed == "getAdmin":
                for dataID in dataThread["thread_admins"]:
                    listData.append(str(dataID["id"]))
                exportData = {
                    "adminThreadList": listData
                }
            elif commandUsed == "threadInfomation":
                threadInfoList = dataThread["customization_info"]
                exportData = {
                    "nameThread": dataThread["name"],
                    "IDThread": self.threadID,
                    "emojiThread": threadInfoList["emoji"],
                    "messageCount": dataThread["messages_count"],
                    "adminThreadCount": len(dataThread["thread_admins"]),
                    "memberCount": len(dataThread["all_participants"]["edges"]),
                    "approvalMode": "Bật" if (dataThread["approval_mode"] != 0) else "Tắt",
                    "joinableMode": "Bật" if (dataThread["joinable_mode"]["mode"] != "0") else "Tắt",
                    "urlJoinableThread": dataThread["joinable_mode"]["link"]
                }
            elif commandUsed == "exportMemberListToJson":
                getMemberList = dataThread["all_participants"]["edges"]
                for exportMemberList in getMemberList:
                    dataUserThread = exportMemberList["node"]["messaging_actor"]
                    exportData = json.dumps({
                        dataUserThread["id"]: {
                            "nameFB": str(dataUserThread.get("name")),
                            "idFacebook": str(dataUserThread.get("id")),
                            "profileUrl": str(dataUserThread.get("url")),
                            "avatarUrl": str(dataUserThread["big_image_src"]["uri"]),
                            "gender": str(dataUserThread.get("gender")),
                            "usernameFB": str(dataUserThread.get("username"))
                        }
                    }, skipkeys=True, allow_nan=True, ensure_ascii=False, indent=5)
                    listData.append(exportData)
                exportData = listData
            else:
                exportData = {
                    "err": "no data"
                }

            return exportData
        else:
            return "Không lấy được dữ liệu ThreadList, đã xảy ra lỗi T___T"

    def getListThreadID(self):
        try:
            threadIDList = []
            threadNameList = []
            getData = json.loads(self.dataGet)["o0"]["data"]["viewer"]["message_threads"]["nodes"]
            for getThreadID in getData:
                if getThreadID["thread_key"]["thread_fbid"] is not None:
                    threadIDList.append(getThreadID["thread_key"]["thread_fbid"])
                    threadNameList.append(getThreadID["name"])
            return {
                "threadIDList": threadIDList,
                "threadNameList": threadNameList,
                "countThread": len(threadIDList)
            }
        except Exception as errLog:
            return {
                "ERR": str(errLog)
            }
def tenbox(newTitle, threadID, dataFB):
    if not newTitle or not threadID or not dataFB:
        return {
            "success": False,
            "error": "Thiếu thông tin bắt buộc: newTitle, threadID, hoặc dataFB"
        }
    try:
        messageAndOTID = gen_threading_id()
        current_timestamp = int(time.time() * 1000)
        form_data = {
            "client": "mercury",
            "action_type": "ma-type:log-message",
            "author": f"fbid:{dataFB['FacebookID']}",
            "thread_id": str(threadID),
            "timestamp": current_timestamp,
            "timestamp_relative": str(int(time.time())),
            "source": "source:chat:web",
            "source_tags[0]": "source:chat",
            "offline_threading_id": messageAndOTID,
            "message_id": messageAndOTID,
            "threading_id": gen_threading_id(),
            "thread_fbid": str(threadID),
            "thread_name": str(newTitle),
            "log_message_type": "log:thread-name",
            "fb_dtsg": dataFB["fb_dtsg"],
            "jazoest": dataFB["jazoest"],
            "__user": str(dataFB["FacebookID"]),
            "__a": "1",
            "__req": "1",
            "__rev": dataFB.get("clientRevision", "1015919737")
        }
        url = "https://www.facebook.com/messaging/set_thread_name/"
        response = requests.post(**mainRequests(url, form_data, dataFB["cookieFacebook"]))
        if response.status_code == 200:
            try:
                response_data = response.json()
                if "error" in response_data:
                    return {
                        "success": False,
                        "error": f"Lỗi từ Facebook: {response_data.get('error')}"
                    }
                return {
                    "success": True,
                    "message": f"Đã đổi tên thành: {newTitle}"
                }
            except:
                return {
                    "success": True,
                    "message": f"Đã đổi tên thành: {newTitle} (parse JSON lỗi)"
                }
        else:
            return {
                "success": False,
                "error": f"HTTP Error: {response.status_code}"
            }
    except Exception as e:
        return {
            "success": False,
            "error": str(e)
        }

def tenboxWithFbTools(newTitle, threadID, setCookies):
    try:
        dataFB = dataGetHome(setCookies)
        if "FacebookID" not in dataFB:
            return {
                "success": False,
                "error": "Không thể lấy data Facebook, cookie có thể đã hết hạn."
            }
        return tenbox(newTitle, threadID, dataFB)
    except Exception as e:
        return {
            "success": False,
            "error": str(e)
        }
if __name__ == "__main__":
    file_path = input("Nhập FILE chứa cookies (mỗi cookies xuống hàng 1 lần): ").strip()
    thread_id = input("Nhập ID BOX cần đổi tên: ").strip()
    delay = float(input("Nhập DELAY (giây): ").strip())
    name_list = [
        "thay ngôn vào",
        "thay ngôn vào 1",
        "thay ngôn vào 2"
    ]
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            cookies_list = [line.strip() for line in f if line.strip()]
    except:
        print("Không thể đọc file cookie!")
        exit()
    if not cookies_list:
        print("File cookie rỗng!")
        exit()
    name_index = 0
    while True:
        for cookie in cookies_list:
            name = name_list[name_index]
            print(f"\n>>> Đang đổi tên thành: {name}")
            result = tenboxWithFbTools(name, thread_id, cookie)
            print(json.dumps(result, indent=2, ensure_ascii=False))

            name_index = (name_index + 1) % len(name_list)

            sleep_time = delay + random.uniform(0, 1)
            print(f"Đợi {sleep_time:.2f} giây...")
            time.sleep(sleep_time)