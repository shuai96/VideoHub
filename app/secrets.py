"""系统凭据存储：使用桌面环境提供的 Secret Service。"""
from __future__ import annotations
import keyring
from keyring.errors import KeyringError

_SERVICE = "VideoHub"
_ACCOUNT = "baidu-qianfan-api-key"

def get_baidu_api_key() -> str:
    try:
        return (keyring.get_password(_SERVICE, _ACCOUNT) or "").strip()
    except KeyringError:
        return ""

def set_baidu_api_key(value: str) -> None:
    value = value.strip()
    if not value:
        try:
            keyring.delete_password(_SERVICE, _ACCOUNT)
        except keyring.errors.PasswordDeleteError:
            pass
        except KeyringError:
            raise
        return
    keyring.set_password(_SERVICE, _ACCOUNT, value)
