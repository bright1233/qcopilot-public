from app.repositories.governance import _service_payload


def test_layer_service_payload_exposes_normalized_wms_binding():
    payload = _service_payload(
        {
            "service_type": "WMS",
            "service_url": "https://maps.example.test/geoserver/wms?token=must-not-leave-server&REQUEST=GetMap",
            "service_layers": "geology:gold",
            "service_params": {
                "FORMAT": "image/png",
                "TRANSPARENT": True,
                "api_key": "must-not-leave-server",
            },
        }
    )

    assert payload["service_type"] == "wms"
    assert payload["service_url"].startswith("https://")
    assert "token=" not in payload["service_url"]
    assert "REQUEST=GetMap" in payload["service_url"]
    assert payload["service_layers"] == "geology:gold"
    assert payload["service_params"]["TRANSPARENT"] is True
    assert "api_key" not in payload["service_params"]


def test_layer_service_payload_fails_closed_for_non_http_urls():
    payload = _service_payload(
        {"service_type": "xyz", "service_url": "file:///tmp/tiles/{z}/{x}/{y}.png"}
    )

    assert payload["service_type"] is None
    assert payload["service_url"] is None
    assert payload["service_params"] == {}
