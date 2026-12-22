"""系统凭据存储：通过 keyring 访问桌面环境提供的凭据后端。

各类凭据按固定服务名和账户名分别存取；读取时将无值或 keyring 错误
转换为空字符串，写入时先去除首尾空白。空值表示删除已保存的凭据，
其中“凭据不存在”按成功清理处理，其他 keyring 错误继续向上传递。
"""
from __future__ import annotations
import keyring
from keyring.errors import KeyringError

_SERVICE = "VideoHub"
_ACCOUNT = "baidu-qianfan-api-key"

def get_baidu_api_key() -> str:
    """读取百度千帆 API Key；不可读取时返回空字符串。"""
    try:
        return (keyring.get_password(_SERVICE, _ACCOUNT) or "").strip()
    except KeyringError:
        return ""

def set_baidu_api_key(value: str) -> None:
    """保存百度千帆 API Key；传入空白值时删除已保存项。"""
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
