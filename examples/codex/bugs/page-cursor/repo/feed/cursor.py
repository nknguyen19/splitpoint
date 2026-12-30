import base64
import json


def pack(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode()


def unpack(cursor: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(cursor))
