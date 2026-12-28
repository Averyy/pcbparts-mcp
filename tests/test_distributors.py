"""Tests for Mouser and DigiKey distributor clients."""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from conftest import require_stocked

from pcbparts_mcp.mouser import MouserClient, MouserAPIError, _parse_stock, _parse_price, _normalize_part
from pcbparts_mcp.digikey import DigiKeyClient, _normalize_product
from pcbparts_mcp.cache import TTLCache, DailyQuota


# --- TTLCache tests ---

class TestTTLCache:
    def test_get_set(self):
        cache = TTLCache(ttl=60)
        cache.set("key", "value")
        assert cache.get("key") == "value"

    def test_get_miss(self):
        cache = TTLCache(ttl=60)
        assert cache.get("missing") is None

    def test_expired_entry(self):
        cache = TTLCache(ttl=0.01)
        cache.set("key", "value")
        time.sleep(0.02)
        assert cache.get("key") is None

    def test_max_size_lru_eviction(self):
        cache = TTLCache(ttl=3600, max_size=3)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.set("c", 3)
        cache.set("d", 4)  # Should evict "a" (oldest)
        assert cache.get("a") is None
        assert cache.get("b") == 2
        assert cache.get("d") == 4
        assert len(cache) <= 3

    def test_len(self):
        cache = TTLCache(ttl=60)
        assert len(cache) == 0
        cache.set("a", 1)
        assert len(cache) == 1


# --- DailyQuota tests ---

class TestDailyQuota:
    def test_under_limit(self):
        quota = DailyQuota("Test", 5)
        for _ in range(5):
            assert quota.check() is None

    def test_blocks_at_limit(self):
        quota = DailyQuota("Test", 3)
        for _ in range(3):
            assert quota.check() is None
        result = quota.check()
        assert result is not None
        assert "error" in result
        assert "daily quota exceeded" in result["error"]

    def test_resets_on_new_day(self):
        import datetime
        quota = DailyQuota("Test", 2)
        quota.check()
        quota.check()
        assert quota.check() is not None  # Over limit
        # Simulate date change
        quota._date = datetime.date.today() - datetime.timedelta(days=1)
        assert quota.check() is None  # Reset

    def test_remaining(self):
        quota = DailyQuota("Test", 10)
        assert quota.remaining == 10
        quota.check()
        assert quota.remaining == 9
        quota.check()
        assert quota.remaining == 8

    @pytest.mark.asyncio
    async def test_quota_error_flows_through_mouser_get_part(self):
        """Mouser's daily refusal holds back uncached lookups."""
        clock = lambda: 1_800_000_000
        quota = DailyQuota("Mouser", 1, clock=clock, day_start_hour=6)
        c = MouserClient(api_key="test-key", quota=quota, clock=clock)
        c._get_client()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "Errors": [],
            "SearchResults": {
                "NumberOfResult": 1,
                "Parts": [{
                    "MouserPartNumber": "595-LM358P", "ManufacturerPartNumber": "LM358P",
                    "Manufacturer": "TI", "Description": "", "Category": "",
                    "Availability": "", "Min": "1", "PriceBreaks": [], "ProductAttributes": [],
                }],
            },
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(c._client, "post", new_callable=AsyncMock, return_value=mock_response):
            # First call succeeds; the local count alone does not gate Mouser.
            result = await c.get_part("595-LM358P")
            assert "error" not in result

            quota.pause_daily_unknown_reset()
            # Second call blocked by Mouser's refusal (different part to avoid cache).
            result = await c.get_part("511-LM358P")
            assert "error" in result
            assert "daily quota exceeded" in result["error"]
        await c.close()

    @pytest.mark.asyncio
    async def test_cache_hits_dont_count(self):
        """Cache hits should not consume quota."""
        quota = DailyQuota("Mouser", 1, day_start_hour=6)
        c = MouserClient(api_key="test-key", quota=quota)
        c._get_client()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "Errors": [],
            "SearchResults": {
                "NumberOfResult": 1,
                "Parts": [{
                    "MouserPartNumber": "595-LM358P", "ManufacturerPartNumber": "LM358P",
                    "Manufacturer": "TI", "Description": "", "Category": "",
                    "Availability": "", "Min": "1", "PriceBreaks": [], "ProductAttributes": [],
                }],
            },
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(c._client, "post", new_callable=AsyncMock, return_value=mock_response):
            # First call uses quota
            result = await c.get_part("595-LM358P")
            assert "error" not in result

            # Second call hits cache, doesn't use quota
            result = await c.get_part("595-LM358P")
            assert "error" not in result
            assert quota.remaining == 0  # Only 1 API call counted


# --- Mouser helper tests ---

class TestMouserParseStock:
    def test_normal(self):
        assert _parse_stock("16563 In Stock") == 16563

    def test_with_commas(self):
        assert _parse_stock("1,234,567 In Stock") == 1234567

    def test_zero(self):
        assert _parse_stock("0 In Stock") == 0

    def test_none(self):
        assert _parse_stock(None) == 0

    def test_empty(self):
        assert _parse_stock("") == 0

    def test_no_number(self):
        assert _parse_stock("None") == 0

    def test_lead_time_not_matched(self):
        """Lead time numbers should NOT be matched as stock."""
        assert _parse_stock("Factory Lead Time: 14 Weeks") == 0


class TestMouserParsePrice:
    def test_usd(self):
        assert _parse_price("$0.414") == 0.414

    def test_cad(self):
        assert _parse_price("$1.23") == 1.23

    def test_euro(self):
        assert _parse_price("€0.350") == 0.350

    def test_none(self):
        assert _parse_price(None) is None

    def test_empty(self):
        assert _parse_price("") is None


class TestMouserNormalizePart:
    def test_full_part(self):
        raw = {
            "MouserPartNumber": "595-LM358P",
            "ManufacturerPartNumber": "LM358P",
            "Manufacturer": "Texas Instruments",
            "Description": "Dual Op Amp",
            "Category": "Operational Amplifiers - Op Amps",
            "Availability": "16563 In Stock",
            "AvailabilityInStock": "16563",
            "DataSheetUrl": "https://example.com/ds.pdf",
            "ProductDetailUrl": "https://www.mouser.com/ProductDetail/...",
            "ROHSStatus": "RoHS Compliant",
            "IsDiscontinued": "No",
            "Min": "1",
            "PriceBreaks": [
                {"Quantity": 1, "Price": "$0.41", "Currency": "USD"},
                {"Quantity": 10, "Price": "$0.29", "Currency": "USD"},
            ],
            "ProductAttributes": [
                {"AttributeName": "Packaging", "AttributeValue": "Tube", "AttributeCost": ""},
            ],
        }
        result = _normalize_part(raw)
        assert result["source"] == "mouser"
        assert result["part_number"] == "595-LM358P"
        assert result["mfr_part_number"] == "LM358P"
        assert result["manufacturer"] == "Texas Instruments"
        assert result["stock"] == 16563
        assert result["price"] == 0.41
        assert len(result["price_breaks"]) == 2
        assert result["price_breaks"][1]["qty"] == 10
        assert result["price_breaks"][1]["price"] == 0.29
        assert result["price_breaks"][0]["currency"] == "USD"
        assert result["datasheet_url"] == "https://example.com/ds.pdf"
        assert result["rohs"] == "RoHS Compliant"
        assert result["lifecycle"] is None  # Mouser states no status: not "Active" (0.8.15)
        assert result["parameters"]["Packaging"] == "Tube"
        assert result["min_qty"] == 1
        assert result["currency"] == "USD"

    def test_discontinued_part(self):
        raw = {
            "MouserPartNumber": "123-ABC",
            "ManufacturerPartNumber": "ABC",
            "Manufacturer": "Test",
            "Description": "Test part",
            "Category": "Test",
            "Availability": "0 In Stock",
            "IsDiscontinued": "Yes",
            "Min": "1",
            "PriceBreaks": [],
            "ProductAttributes": [],
        }
        result = _normalize_part(raw)
        assert result["lifecycle"] == "Discontinued"
        assert result["stock"] == 0
        assert result["price"] is None

    def test_missing_fields(self):
        """Handles missing/empty fields gracefully."""
        result = _normalize_part({})
        assert result["source"] == "mouser"
        assert result["part_number"] == ""
        assert result["stock"] == 0
        assert result["price"] is None
        assert result["price_breaks"] == []
        assert result["parameters"] == {}


class TestMouserUnitWeight:
    def test_weight_in_grams(self):
        result = _normalize_part({"UnitWeightKg": {"UnitWeight": 0.000203}})
        assert result["unit_weight_g"] == 0.203

    def test_missing_weight(self):
        assert _normalize_part({})["unit_weight_g"] is None
        assert _normalize_part({"UnitWeightKg": None})["unit_weight_g"] is None
        assert _normalize_part({"UnitWeightKg": {}})["unit_weight_g"] is None

    def test_invalid_weight(self):
        assert _normalize_part({"UnitWeightKg": {"UnitWeight": "n/a"}})["unit_weight_g"] is None
        assert _normalize_part({"UnitWeightKg": {"UnitWeight": 0}})["unit_weight_g"] is None
        assert _normalize_part({"UnitWeightKg": {"UnitWeight": -1}})["unit_weight_g"] is None


# --- DigiKey helper tests ---

class TestDigiKeyNormalizeProduct:
    def test_full_product(self):
        raw = {
            "Description": {
                "ProductDescription": "Dual Op Amp",
                "DetailedDescription": "Op Amps - Dual GP",
            },
            "Manufacturer": {"Id": 296, "Name": "Texas Instruments"},
            "ManufacturerProductNumber": "LM358P",
            "UnitPrice": 0.29,
            "ProductUrl": "https://www.digikey.com/...",
            "DatasheetUrl": "https://www.ti.com/ds.pdf",
            "QuantityAvailable": 15234,
            "ProductStatus": {"Id": 0, "Status": "Active"},
            "Discontinued": False,
            "Category": {"CategoryId": 10, "Name": "Op Amps"},
            "Classifications": {"RohsStatus": "ROHS3 Compliant"},
            "ProductVariations": [
                {
                    "DigiKeyProductNumber": "296-1395-5-ND",
                    "MinimumOrderQuantity": 1,
                    "StandardPricing": [
                        {"BreakQuantity": 1, "UnitPrice": 0.41, "TotalPrice": 0.41},
                        {"BreakQuantity": 10, "UnitPrice": 0.346, "TotalPrice": 3.46},
                    ],
                }
            ],
            "Parameters": [
                {"ParameterId": 1, "ParameterText": "Amplifier Type", "ValueText": "General Purpose"},
                {"ParameterId": 2, "ParameterText": "Number of Circuits", "ValueText": "2"},
            ],
        }
        result = _normalize_product(raw)
        assert result["source"] == "digikey"
        assert result["part_number"] == "296-1395-5-ND"
        assert result["mfr_part_number"] == "LM358P"
        assert result["manufacturer"] == "Texas Instruments"
        assert result["stock"] == 15234
        # The packaging's own 1-piece price, not the product-level UnitPrice (0.8.14)
        assert result["price"] == 0.41
        assert len(result["price_breaks"]) == 2
        assert result["price_breaks"][0]["qty"] == 1
        assert result["price_breaks"][0]["price"] == 0.41
        assert result["datasheet_url"] == "https://www.ti.com/ds.pdf"
        assert result["rohs"] == "ROHS3 Compliant"
        assert result["lifecycle"] == "Active"
        assert result["parameters"]["Amplifier Type"] == "General Purpose"
        assert result["min_qty"] == 1
        assert result["category"] == "Op Amps"

    def test_discontinued_product(self):
        raw = {
            "Description": {"ProductDescription": "Old part"},
            "Manufacturer": {"Name": "Test"},
            "ManufacturerProductNumber": "OLD123",
            "QuantityAvailable": 0,
            "ProductStatus": {"Status": "Active"},
            "Discontinued": True,
            "Category": {},
            "Classifications": {},
            "ProductVariations": [],
            "Parameters": [],
        }
        result = _normalize_product(raw)
        assert result["lifecycle"] == "Discontinued"
        assert result["stock"] == 0

    def test_missing_fields(self):
        """Handles missing/empty fields gracefully."""
        result = _normalize_product({})
        assert result["source"] == "digikey"
        assert result["mfr_part_number"] == ""
        assert result["stock"] == 0
        assert result["price"] is None
        assert result["price_breaks"] == []
        assert result["parameters"] == {}


# --- Mouser client tests ---

class TestMouserClient:
    @pytest.fixture
    def client(self):
        quota = DailyQuota("Mouser", 1000, day_start_hour=6)
        c = MouserClient(api_key="test-key", quota=quota)
        c._get_client()  # Eagerly init for patching in tests
        return c

    @pytest.mark.asyncio
    async def test_get_part_single(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "Errors": [],
            "SearchResults": {
                "NumberOfResult": 1,
                "Parts": [{
                    "MouserPartNumber": "595-LM358P",
                    "ManufacturerPartNumber": "LM358P",
                    "Manufacturer": "TI",
                    "Description": "Op Amp",
                    "Category": "Op Amps",
                    "Availability": "500 In Stock",
                    "Min": "1",
                    "PriceBreaks": [],
                    "ProductAttributes": [],
                }],
            },
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(client._client, "post", new_callable=AsyncMock, return_value=mock_response):
            result = await client.get_part("595-LM358P")

        assert result["total"] == 1
        assert result["results"][0]["part_number"] == "595-LM358P"

    @pytest.mark.asyncio
    async def test_get_part_batch(self, client):
        """Pipe-delimited batch lookups should work."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "Errors": [],
            "SearchResults": {
                "NumberOfResult": 2,
                "Parts": [
                    {"MouserPartNumber": "595-LM358P", "ManufacturerPartNumber": "LM358P",
                     "Manufacturer": "TI", "Description": "", "Category": "",
                     "Availability": "", "Min": "1", "PriceBreaks": [], "ProductAttributes": []},
                    {"MouserPartNumber": "511-LM358P", "ManufacturerPartNumber": "LM358P",
                     "Manufacturer": "ON Semi", "Description": "", "Category": "",
                     "Availability": "", "Min": "1", "PriceBreaks": [], "ProductAttributes": []},
                ],
            },
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(client._client, "post", new_callable=AsyncMock, return_value=mock_response):
            result = await client.get_part("595-LM358P|511-LM358P")

        assert result["total"] == 2
        assert len(result["results"]) == 2

    @pytest.mark.asyncio
    async def test_api_error(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "Errors": [{"Code": "InvalidKey", "Message": "Invalid API Key"}],
            "SearchResults": None,
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(client._client, "post", new_callable=AsyncMock, return_value=mock_response):
            with pytest.raises(MouserAPIError) as exc_info:
                await client.get_part("test")
            assert exc_info.value.code == "InvalidKey"

    @pytest.mark.asyncio
    async def test_cache_hit(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "Errors": [],
            "SearchResults": {
                "NumberOfResult": 1,
                "Parts": [{
                    "MouserPartNumber": "595-LM358P", "ManufacturerPartNumber": "LM358P",
                    "Manufacturer": "TI", "Description": "", "Category": "",
                    "Availability": "", "Min": "1", "PriceBreaks": [], "ProductAttributes": [],
                }],
            },
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(client._client, "post", new_callable=AsyncMock, return_value=mock_response) as mock_post:
            # First call hits API
            await client.get_part("595-LM358P")
            # Second call should use cache
            await client.get_part("595-LM358P")

        assert mock_post.call_count == 1


# --- DigiKey client tests ---

class TestDigiKeyClient:
    @pytest.fixture
    def client(self):
        quota = DailyQuota("DigiKey", 1000)
        c = DigiKeyClient(client_id="test-id", client_secret="test-secret", quota=quota)
        c._get_http()  # Eagerly init for patching in tests
        return c

    def _mock_token_response(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "access_token": "test-token-123",
            "expires_in": 599,
            "token_type": "Bearer",
        }
        resp.raise_for_status = MagicMock()
        return resp

    @pytest.mark.asyncio
    async def test_token_refresh(self, client):
        """Token is fetched on first request."""
        token_resp = self._mock_token_response()
        detail_resp = MagicMock()
        detail_resp.status_code = 200
        detail_resp.json.return_value = {
            "ExactMatches": [{
                "Description": {"ProductDescription": "Test"},
                "Manufacturer": {"Name": "Test"},
                "ManufacturerProductNumber": "TEST123",
                "QuantityAvailable": 100,
                "ProductStatus": {"Status": "Active"},
                "Category": {},
                "Classifications": {},
                "ProductVariations": [],
                "Parameters": [],
            }],
        }
        detail_resp.raise_for_status = MagicMock()

        async def mock_request(method, url, **kwargs):
            if "oauth2/token" in url:
                return token_resp
            return detail_resp

        async def mock_post(url, **kwargs):
            return token_resp

        with patch.object(client._http, "post", side_effect=mock_post):
            with patch.object(client._http, "request", side_effect=mock_request):
                await client.get_part("TEST123")

        assert client._apps[0].access_token == "test-token-123"

    @pytest.mark.asyncio
    async def test_token_reuse(self, client):
        """Token is reused when still valid."""
        # Pre-set a valid token
        client._apps[0].access_token = "existing-token"
        client._apps[0].token_expires_at = time.time() + 500

        detail_resp = MagicMock()
        detail_resp.status_code = 200
        detail_resp.json.return_value = {
            "ExactMatches": [{
                "Description": {"ProductDescription": "Test"},
                "Manufacturer": {"Name": "Test"},
                "ManufacturerProductNumber": "REUSE123",
                "QuantityAvailable": 50,
                "ProductStatus": {"Status": "Active"},
                "Category": {},
                "Classifications": {},
                "ProductVariations": [],
                "Parameters": [],
            }],
        }
        detail_resp.raise_for_status = MagicMock()

        with patch.object(client._http, "request", new_callable=AsyncMock, return_value=detail_resp):
            await client.get_part("REUSE123")

        # Token should not have changed
        assert client._apps[0].access_token == "existing-token"

    @pytest.mark.asyncio
    async def test_get_part(self, client):
        client._apps[0].access_token = "token"
        client._apps[0].token_expires_at = time.time() + 500

        detail_resp = MagicMock()
        detail_resp.status_code = 200
        detail_resp.json.return_value = {
            "ExactMatches": [{
                "Description": {"ProductDescription": "Dual Op Amp"},
                "Manufacturer": {"Name": "TI"},
                "ManufacturerProductNumber": "LM358P",
                "UnitPrice": 0.29,
                "QuantityAvailable": 15234,
                "ProductStatus": {"Status": "Active"},
                "Discontinued": False,
                "Category": {"Name": "Op Amps"},
                "Classifications": {"RohsStatus": "ROHS3 Compliant"},
                "ProductVariations": [],
                "Parameters": [
                    {"ParameterId": 1, "ParameterText": "Type", "ValueText": "General Purpose"},
                ],
            }],
        }
        detail_resp.raise_for_status = MagicMock()

        with patch.object(client._http, "request", new_callable=AsyncMock, return_value=detail_resp):
            result = await client.get_part("LM358P")

        # get_part now returns wrapped format consistent with Mouser
        assert result["total"] == 1
        assert result["results"][0]["mfr_part_number"] == "LM358P"
        assert result["results"][0]["parameters"]["Type"] == "General Purpose"

    @pytest.mark.asyncio
    async def test_get_part_not_found(self, client):
        client._apps[0].access_token = "token"
        client._apps[0].token_expires_at = time.time() + 500

        detail_resp = MagicMock()
        detail_resp.status_code = 200
        detail_resp.json.return_value = {"ExactMatches": []}
        detail_resp.raise_for_status = MagicMock()

        with patch.object(client._http, "request", new_callable=AsyncMock, return_value=detail_resp):
            result = await client.get_part("NONEXISTENT")

        assert "error" in result

    @pytest.mark.asyncio
    async def test_cache_hit(self, client):
        client._apps[0].access_token = "token"
        client._apps[0].token_expires_at = time.time() + 500

        detail_resp = MagicMock()
        detail_resp.status_code = 200
        detail_resp.json.return_value = {
            "ExactMatches": [{
                "Description": {"ProductDescription": "Test"},
                "Manufacturer": {"Name": "Test"},
                "ManufacturerProductNumber": "TEST123",
                "QuantityAvailable": 100,
                "ProductStatus": {"Status": "Active"},
                "Category": {},
                "Classifications": {},
                "ProductVariations": [],
                "Parameters": [],
            }],
        }
        detail_resp.raise_for_status = MagicMock()

        with patch.object(client._http, "request", new_callable=AsyncMock, return_value=detail_resp) as mock_req:
            await client.get_part("TEST123")
            await client.get_part("TEST123")

        assert mock_req.call_count == 1

    @pytest.mark.asyncio
    async def test_token_expired_retry(self, client):
        """When API returns 401, token is refreshed and request retried."""
        client._apps[0].access_token = "expired-token"
        client._apps[0].token_expires_at = time.time() + 500

        # First response: 401, second: success
        resp_401 = MagicMock()
        resp_401.status_code = 401

        resp_ok = MagicMock()
        resp_ok.status_code = 200
        resp_ok.json.return_value = {
            "ExactMatches": [{
                "Description": {"ProductDescription": "Test"},
                "Manufacturer": {"Name": "Test"},
                "ManufacturerProductNumber": "RETRY123",
                "QuantityAvailable": 10,
                "ProductStatus": {"Status": "Active"},
                "Category": {},
                "Classifications": {},
                "ProductVariations": [],
                "Parameters": [],
            }],
        }
        resp_ok.raise_for_status = MagicMock()

        call_count = 0

        async def mock_request(method, url, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return resp_401
            return resp_ok

        token_resp = self._mock_token_response()

        async def mock_post(url, **kwargs):
            return token_resp

        with patch.object(client._http, "request", side_effect=mock_request):
            with patch.object(client._http, "post", side_effect=mock_post):
                result = await client.get_part("RETRY123")

        assert result["total"] == 1
        # Token should be refreshed
        assert client._apps[0].access_token == "test-token-123"

    @pytest.mark.asyncio
    async def test_oauth_error_response(self, client):
        """Token endpoint returning an OAuth error should raise ValueError."""
        error_resp = MagicMock()
        error_resp.status_code = 200
        error_resp.json.return_value = {
            "error": "invalid_client",
            "error_description": "Client not found",
        }
        error_resp.raise_for_status = MagicMock()

        async def mock_post(url, **kwargs):
            return error_resp

        with patch.object(client._http, "post", side_effect=mock_post):
            with pytest.raises(ValueError, match="DigiKey OAuth error"):
                await client._ensure_token()


# --- Server-level graceful degradation tests ---

class TestGracefulDegradation:
    """Test that tools return helpful errors when API keys aren't configured."""

    @pytest.mark.asyncio
    async def test_mouser_get_part_no_key(self):
        from pcbparts_mcp.server import mouser_get_part
        import pcbparts_mcp.server as srv
        original = srv._mouser_client
        srv._mouser_client = None
        try:
            result = await mouser_get_part(part_number="595-LM358P")
            assert "error" in result
            assert "MOUSER_API_KEY" in result["error"]
        finally:
            srv._mouser_client = original

    @pytest.mark.asyncio
    async def test_digikey_get_part_no_key(self):
        from pcbparts_mcp.server import digikey_get_part
        import pcbparts_mcp.server as srv
        original = srv._digikey_client
        srv._digikey_client = None
        try:
            result = await digikey_get_part(part_number="LM358P")
            assert "error" in result
            assert "DIGIKEY_CLIENT_ID" in result["error"]
        finally:
            srv._digikey_client = original


# --- CSE normalize tests ---

# --- CSE client tests ---

# --- CSE get_kicad tests ---

# --- CSE graceful degradation tests ---

# --- get_part MPN lookup tests ---

class TestGetPartMPN:
    """Test get_part tool with mpn parameter."""

    @pytest.mark.asyncio
    async def test_get_part_requires_lcsc_or_mpn(self):
        from pcbparts_mcp.server import jlc_get_part
        result = await jlc_get_part()
        assert "error" in result
        assert "Must provide" in result["error"]

    @pytest.mark.asyncio
    async def test_get_part_mpn_too_long(self):
        from pcbparts_mcp.server import jlc_get_part
        result = await jlc_get_part(mpn="x" * 101)
        assert "error" in result
        assert "too long" in result["error"]

    @pytest.mark.asyncio
    async def test_get_part_mpn_not_found(self):
        from pcbparts_mcp.server import jlc_get_part
        result = await jlc_get_part(mpn="TOTALLYFAKE12345XYZ")
        assert "error" in result
        assert result["results"] == []
        assert result["mpn"] == "TOTALLYFAKE12345XYZ"

    @pytest.mark.asyncio
    async def test_get_part_mpn_found(self):
        """MPN lookup should find parts from local DB."""
        from pcbparts_mcp.server import jlc_get_part
        require_stocked(mpns=("AO3400A",))
        result = await jlc_get_part(mpn="AO3400A")
        if result.get("total", 0) > 0:
            assert result["mpn"] == "AO3400A"
            assert len(result["results"]) > 0
            assert result["results"][0]["model"] == "AO3400A"

    @pytest.mark.asyncio
    async def test_get_part_lcsc_takes_precedence(self):
        """When both lcsc and mpn are provided, lcsc should be used."""
        from pcbparts_mcp.server import jlc_get_part
        import pcbparts_mcp.server as srv
        # Mock the client to track which path is taken
        original = srv._client
        mock_client = MagicMock()
        mock_client.get_part = AsyncMock(return_value={"lcsc": "C1525", "model": "test"})
        srv._client = mock_client
        try:
            # live=true: by default C1525 answers from the snapshot without calling the client
            result = await jlc_get_part(lcsc="C1525", mpn="AO3400A", live=True)
            # Should call client.get_part (LCSC path), not DB lookup
            mock_client.get_part.assert_called_once()
            assert mock_client.get_part.call_args.args == ("C1525",)  # 0.10.15 also passes answered=
        finally:
            srv._client = original
