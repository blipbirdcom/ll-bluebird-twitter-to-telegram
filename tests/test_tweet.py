import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from tweet import TwitterAPI


@patch.dict(
    os.environ, {"BLIPBIRD_API_KEY": "new", "TWITTERAPI_IO_API_KEY": "old"}, clear=True
)
class ReaderTests(IsolatedAsyncioTestCase):
    def client(self, handler, key=None):
        # Exercise the actual httpx URL, header and response handling offline.
        client = httpx.AsyncClient
        with patch(
            "tweet.httpx.AsyncClient",
            side_effect=lambda **kw: client(
                transport=httpx.MockTransport(handler), **kw
            ),
        ):
            return TwitterAPI(key)

    async def test_search_and_lookup_use_the_selected_key(self):
        def reply(request):
            self.assertEqual(request.url.host, "api.blipbird.com")
            self.assertEqual(request.headers["X-API-Key"], "new")
            if request.url.path == "/twitter/user/info":
                return httpx.Response(200, json={"data": {"userName": "demo"}})
            self.assertEqual(request.url.path, "/twitter/tweet/advanced_search")
            self.assertEqual(request.url.params["query"], "from:demo since_id:100")
            self.assertEqual(request.url.params["queryType"], "Latest")
            if request.url.params.get("cursor") == "a+b":
                return httpx.Response(
                    200,
                    json={"tweets": [], "has_next_page": False, "next_cursor": "end"},
                )
            return httpx.Response(
                200,
                json={
                    "tweets": [{"id": "101", "author": {"userName": "demo"}}],
                    "has_next_page": True,
                    "next_cursor": "a+b",
                },
            )

        async with self.client(reply) as api:
            self.assertEqual((await api.get_user_info("demo")).userName, "demo")
            query = "from:demo since_id:100"
            page = await api.advanced_search(query)
            self.assertEqual(page.tweets[0].author.userName, "demo")
            last = await api.advanced_search(query, cursor=page.next_cursor)
            self.assertFalse(last.has_next_page)

    async def test_explicit_keys_stay_on_their_original_host(self):
        def reply(request):
            self.assertEqual(request.url.host, "api.twitterapi.io")
            self.assertEqual(request.headers["X-API-Key"], "explicit")
            return httpx.Response(410, json={"code": "service_discontinued"})

        async with self.client(reply, "explicit") as api:
            with self.assertRaises(httpx.HTTPStatusError) as caught:
                await api.advanced_search("from:demo")
            self.assertEqual(caught.exception.response.status_code, 410)

    async def test_failed_or_stuck_search_must_not_end_as_a_successful_poll(self):
        for data in (
            {"status": "error", "tweets": []},
            {"status": "success"},
            {"tweets": [], "has_next_page": True, "next_cursor": "same"},
        ):
            async with self.client(
                lambda request, body=data: httpx.Response(200, json=body)
            ) as api:
                with self.assertRaises(ValueError):
                    await api.advanced_search("from:demo", cursor="same")
