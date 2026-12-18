from django.test import TestCase


class LocalCorsTests(TestCase):
    """In local development the frontend may run on any localhost port."""

    def origin_allowed(self, origin):
        response = self.client.get("/api/locations/", HTTP_ORIGIN=origin)
        return response.headers.get("Access-Control-Allow-Origin") == origin

    def test_any_local_port_is_allowed(self):
        self.assertTrue(self.origin_allowed("http://127.0.0.1:5919"))
        self.assertTrue(self.origin_allowed("http://localhost:5899"))

    def test_other_origins_are_not(self):
        self.assertFalse(self.origin_allowed("http://example.com:5899"))
        self.assertFalse(self.origin_allowed("http://127.0.0.1.example.com"))
