"""로그인·로그아웃 토큰 흐름 검사 (DB·Redis 없이 가짜 Redis 로 확인)"""
import asyncio
import unittest

from fastapi import HTTPException
from starlette.requests import Request

from app.dependencie.auth_dependency import get_current_user, get_optional_user
from app.enum.user_enum import UserProvider
from app.schema.user_schema import UserClaimDTO
from app.service.auth_service import AuthService, REFRESH_TOKEN_PREFIX, TOKEN_BLACKLIST_PREFIX
from app.util.jwt_token_util import generate_access_token, generate_refresh_token


class FakeRedis:
    """RedisRepository 와 같은 메서드(set/get/exists/delete)만 흉내 낸다"""

    def __init__(self):
        self.data = {}

    async def set(self, key, value, ex=None):
        self.data[key] = value

    async def get(self, key):
        return self.data.get(key)

    async def exists(self, key):
        return key in self.data

    async def delete(self, key):
        self.data.pop(key, None)


def make_request(access_token=None, refresh_token=None) -> Request:
    cookies = []
    if access_token:
        cookies.append(f"access_token={access_token}")
    if refresh_token:
        cookies.append(f"refresh_token={refresh_token}")
    headers = [(b"cookie", "; ".join(cookies).encode())] if cookies else []
    return Request({"type": "http", "headers": headers})


def claim() -> UserClaimDTO:
    return UserClaimDTO(user_id=7, user_email="tester@example.com", user_provider=UserProvider.LOCAL)


class AuthFlowTest(unittest.TestCase):

    def test_valid_access_token_passes(self):
        redis = FakeRedis()
        token = generate_access_token(claim())
        user = asyncio.run(get_current_user(make_request(access_token=token), redis))
        self.assertEqual(user.user_id, 7)

    def test_logged_out_access_token_is_rejected(self):
        redis = FakeRedis()
        token = generate_access_token(claim())
        asyncio.run(AuthService(redis, None).logout(token, None))
        self.assertIn(f"{TOKEN_BLACKLIST_PREFIX}{token}", redis.data)
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(get_current_user(make_request(access_token=token), redis))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_optional_user_treats_logged_out_token_as_guest(self):
        redis = FakeRedis()
        token = generate_access_token(claim())
        asyncio.run(AuthService(redis, None).logout(token, None))
        self.assertIsNone(asyncio.run(get_optional_user(make_request(access_token=token), redis)))

    def test_logout_with_refresh_token_only_removes_refresh_token(self):
        redis = FakeRedis()
        refresh = generate_refresh_token(claim())
        key = f"{REFRESH_TOKEN_PREFIX}7"
        redis.data[key] = refresh
        # access 토큰 없이(만료되어 쿠키에서 사라진 경우) refresh 만으로 로그아웃
        asyncio.run(AuthService(redis, None).logout(None, refresh))
        self.assertNotIn(key, redis.data)

    def test_logout_without_any_token_does_not_fail(self):
        redis = FakeRedis()
        asyncio.run(AuthService(redis, None).logout(None, None))
        self.assertEqual(redis.data, {})

    def test_logout_with_broken_refresh_token_does_not_fail(self):
        redis = FakeRedis()
        asyncio.run(AuthService(redis, None).logout(None, "not-a-jwt"))
        self.assertEqual(redis.data, {})


if __name__ == "__main__":
    unittest.main()
