import unittest
from unittest.mock import Mock, patch
import requests
from bot import Site

class RateLimitTests(unittest.TestCase):
    def test_rejected_write_is_not_replayed(self):
        site = Site("https://example.com")
        response = requests.Response()
        response.status_code = 429
        response.headers["Retry-After"] = "2400"
        with patch.object(site.session, "request", return_value=response) as send, patch("bot.time.sleep"), patch("bot.time.monotonic", return_value=100):
            with self.assertRaises(requests.HTTPError):
                site.request("POST", "/reply/1", data={"body": "text"})
            send.assert_called_once()
            self.assertEqual(site.next_request, 2500)

if __name__ == "__main__":
    unittest.main()
