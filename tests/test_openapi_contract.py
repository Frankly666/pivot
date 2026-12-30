"""Registry v1 operations exposed to workbench clients."""
import json

from tests.test_m20_contract import PREFIX, SNAPSHOT, user_contract


def test_marketplace_write_contract_and_source_credentials():
    spec = user_contract()
    stored = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    schemas = spec["components"]["schemas"]
    prefix = f"{PREFIX}marketplace/"
    requests = {
        "sources": ("post", "MarketplaceSourceReq"),
        "sources/{source_id}/token": ("put", "MarketplaceTokenReq"),
        "publish": ("post", "MarketplacePublishReq"),
    }
    for route, (method, model) in requests.items():
        operation = spec["paths"][prefix + route][method]
        assert operation == stored["paths"][prefix + route][method]
        assert operation["requestBody"]["content"]["application/json"]["schema"]["$ref"] == f"#/components/schemas/{model}"
        assert schemas[model] == stored["components"]["schemas"][model]
    for name in ("MarketplaceSourceReq", "MarketplaceTokenReq"):
        token = schemas[name]["properties"]["publish_token"]
        assert token["maxLength"] == 512 and token["default"] == ""
        assert "publish_token" not in schemas[name].get("required", [])
    kinds = {"skill", "mcp", "plugin"}
    assert set(schemas["MarketplacePublishReq"]["properties"]["kind"]["enum"]) == kinds
    deletion = spec["paths"][prefix + "published/{source_id}/{kind}/{slug}"]["delete"]
    assert set(next(p["schema"]["enum"] for p in deletion["parameters"] if p["name"] == "kind")) == kinds
    for path, operations in spec["paths"].items():
        if path.startswith(prefix):
            for operation in operations.values():
                response = json.dumps(operation["responses"])
                assert all(field not in response for field in ("publish_token", "MarketplaceTokenReq", "MarketplaceSourceReq"))
