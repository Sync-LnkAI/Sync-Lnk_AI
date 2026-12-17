import time
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import Client, create_client
from supabase_auth.errors import AuthApiError, AuthRetryableError
from postgrest.exceptions import APIError

from backend.app.config import SUPABASE_ANON_KEY, SUPABASE_URL
from backend.app.config import SUPABASE_SERVICE_ROLE_KEY

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    auth_user_id: str
    legacy_user_id: str
    supabase: Client
#================================================

def create_authenticated_supabase(access_token: str) -> Client:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(
            status_code=503,
            detail="Supabaseの接続設定がありません",
        )

    client = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
    client.postgrest.auth(access_token)
    return client
#================================================

# サーバー専用のSupabaseクライアントを生成する
def create_admin_supabase() -> Client:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(
            status_code=503,
            detail="Supabase管理用の接続設定がありません",
        )

    return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
#================================================

# Bearerトークンを検証して認証ユーザーを返す関数
def get_authenticated_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthenticatedUser:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=401,
            detail="認証情報がありません",
        )

    access_token = credentials.credentials
    client = create_authenticated_supabase(access_token)

    try:
        auth_response = client.auth.get_user(access_token)
        auth_user = auth_response.user

        if auth_user is None:
            raise HTTPException(
                status_code=401,
                detail="認証情報を確認できませんでした",
            )

        auth_user_id = str(auth_user.id).strip()

        try:
            link_response = (
                client.table("user_id_links")
                .select("legacy_user_id")
                .eq("auth_user_id", auth_user_id)
                .maybe_single()
                .execute()
            )
        except Exception as error:
            error_code = str(getattr(error, "code", "") or "")
            error_text = str(error)

            if (
                error_code != "PGRST303"
                and "JWT issued at future" not in error_text
            ):
                raise

            time.sleep(0.5)

            retry_client = create_authenticated_supabase(access_token)
            link_response = (
                retry_client.table("user_id_links")
                .select("legacy_user_id")
                .eq("auth_user_id", auth_user_id)
                .maybe_single()
                .execute()
            )
            client = retry_client
        link_data = getattr(link_response, "data", None) or {}

        if not link_data:
            raise HTTPException(
                status_code=403,
                detail="ユーザー登録情報を確認できませんでした",
            )

        return AuthenticatedUser(
            auth_user_id=auth_user_id,
            legacy_user_id=str(link_data["legacy_user_id"]).strip(),
            supabase=client,
        )

    except HTTPException:
        raise
    except AuthRetryableError as error:
        print(f"Supabase認証一時エラー: {type(error).__name__}: {error}")
        raise HTTPException(
            status_code=503,
            detail="認証サービスに一時的な問題が発生しています",
        ) from error
    except AuthApiError as error:
        status = int(getattr(error, "status", 0) or 0)
        print(f"Supabase認証APIエラー: status={status}: {error}")
        raise HTTPException(
            status_code=401 if status in {400, 401, 403} else 503,
            detail=(
                "認証情報を確認できませんでした"
                if status in {400, 401, 403}
                else "認証サービスに一時的な問題が発生しています"
            ),
        ) from error
    except APIError as error:
        error_code = str(getattr(error, "code", "") or "")
        print(f"Supabase DBエラー: code={error_code}: {error}")
        raise HTTPException(
            status_code=503 if error_code.startswith("5") or error_code.startswith("08") else 500,
            detail="ユーザー登録情報の取得に失敗しました",
        ) from error
    except Exception as error:
        print(f"認証ユーザー取得エラー: {type(error).__name__}: {error}")
        raise HTTPException(
            status_code=503,
            detail="認証サービスに一時的な問題が発生しています",
        ) from error
#================================================
