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


_QUERY_LLM_ACCOUNT = "query-planner-api-key"


def get_query_llm_api_key() -> str:
    """读取可选 Query Planner 模型密钥；密钥值绝不写入日志。"""
    try:
        return (keyring.get_password(_SERVICE, _QUERY_LLM_ACCOUNT) or "").strip()
    except KeyringError:
        return ""


def set_query_llm_api_key(value: str) -> None:
    """保存或清除 Query Planner 模型密钥。"""
    value = value.strip()
    if not value:
        try:
            keyring.delete_password(_SERVICE, _QUERY_LLM_ACCOUNT)
        except keyring.errors.PasswordDeleteError:
            pass
        except KeyringError:
            raise
        return
    keyring.set_password(_SERVICE, _QUERY_LLM_ACCOUNT, value)


_TMDB_ACCOUNT = "tmdb-read-access-token"


def get_tmdb_access_token() -> str:
    """读取 TMDb Read Access Token，不在日志中暴露凭据。"""
    try:
        return (keyring.get_password(_SERVICE, _TMDB_ACCOUNT) or "").strip()
    except KeyringError:
        return ""


def set_tmdb_access_token(value: str) -> None:
    """保存或清除 TMDb Read Access Token。"""
    value = value.strip()
    if not value:
        try:
            keyring.delete_password(_SERVICE, _TMDB_ACCOUNT)
        except keyring.errors.PasswordDeleteError:
            pass
        except KeyringError:
            raise
        return
    keyring.set_password(_SERVICE, _TMDB_ACCOUNT, value)
