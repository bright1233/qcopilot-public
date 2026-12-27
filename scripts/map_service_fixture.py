"""Deterministic local map-service protocol fixture.

This is deliberately a protocol fixture, not a GIS engine.  It provides the
smallest valid HTTP responses needed to verify the browser's WMS, WMTS, XYZ
and Vector Tile bindings without relying on a public map service or network
credentials.  Real GeoServer/QGIS service acceptance must still run against
the target service after the QGIS worker is available.
"""

from __future__ import annotations

import argparse
import base64
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen


_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "YAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
_EMPTY_MVT = b"\x1a\x00"


def _wmts_capabilities(host: str) -> bytes:
    tile_template = f"http://{host}/wmts/tiles/{{TileMatrix}}/{{TileRow}}/{{TileCol}}.png"
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Capabilities xmlns="http://www.opengis.net/wmts/1.0"
 xmlns:ows="http://www.opengis.net/ows/1.1"
 xmlns:xlink="http://www.w3.org/1999/xlink" version="1.0.0">
  <ows:ServiceIdentification><ows:Title>QCopilot local WMTS fixture</ows:Title></ows:ServiceIdentification>
  <Contents>
    <Layer>
      <ows:Title>QCopilot fixture layer</ows:Title>
      <ows:Identifier>fixture:demo</ows:Identifier>
      <Style isDefault="true"><ows:Identifier>default</ows:Identifier></Style>
      <Format>image/png</Format>
      <TileMatrixSetLink><TileMatrixSet>WebMercatorQuad</TileMatrixSet></TileMatrixSetLink>
      <ResourceURL format="image/png" resourceType="tile" template="{tile_template}" />
    </Layer>
    <TileMatrixSet>
      <ows:Identifier>WebMercatorQuad</ows:Identifier>
      <ows:SupportedCRS>urn:ogc:def:crs:EPSG::3857</ows:SupportedCRS>
      <TileMatrix>
        <ows:Identifier>0</ows:Identifier><ScaleDenominator>559082264.029</ScaleDenominator>
        <TopLeftCorner>-20037508.342789244 20037508.342789244</TopLeftCorner>
        <TileWidth>256</TileWidth><TileHeight>256</TileHeight><MatrixWidth>1</MatrixWidth><MatrixHeight>1</MatrixHeight>
      </TileMatrix>
    </TileMatrixSet>
  </Contents>
</Capabilities>'''
    return xml.encode("utf-8")


def _wms_capabilities() -> bytes:
    return b'''<?xml version="1.0" encoding="UTF-8"?>
<WMS_Capabilities version="1.3.0" xmlns="http://www.opengis.net/wms">
  <Service><Name>WMS</Name><Title>QCopilot local WMS fixture</Title></Service>
  <Capability><Request><GetMap><Format>image/png</Format></GetMap></Request>
    <Layer><Title>QCopilot fixture layer</Title><Name>fixture:demo</Name>
      <CRS>EPSG:3857</CRS><EX_GeographicBoundingBox>-180 -85 180 85</EX_GeographicBoundingBox>
    </Layer>
  </Capability>
</WMS_Capabilities>'''


class MapServiceFixtureHandler(BaseHTTPRequestHandler):
    server_version = "QCopilotMapFixture/1.0"

    def _write(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = {key.upper(): values[0] for key, values in parse_qs(parsed.query).items() if values}
        if path == "/health":
            self._write(b'{"status":"ok","fixture":true}\n', "application/json")
            return
        if path == "/wms":
            if query.get("REQUEST", "").upper() == "GETCAPABILITIES":
                self._write(_wms_capabilities(), "text/xml; charset=utf-8")
            elif query.get("REQUEST", "").upper() == "GETMAP":
                self._write(_PNG_1X1, "image/png")
            else:
                self._write(b"unsupported WMS request", "text/plain", 400)
            return
        if path == "/wmts":
            if query.get("REQUEST", "").upper() == "GETCAPABILITIES":
                self._write(_wmts_capabilities(self.headers.get("Host", "127.0.0.1")), "text/xml; charset=utf-8")
            elif query.get("REQUEST", "").upper() == "GETTILE":
                self._write(_PNG_1X1, "image/png")
            else:
                self._write(b"unsupported WMTS request", "text/plain", 400)
            return
        if path.startswith("/wmts/tiles/") and path.endswith(".png"):
            self._write(_PNG_1X1, "image/png")
            return
        if path.startswith("/xyz/") and path.endswith(".png"):
            self._write(_PNG_1X1, "image/png")
            return
        if path.startswith("/mvt/") and path.endswith(".pbf"):
            self._write(_EMPTY_MVT, "application/vnd.mapbox-vector-tile")
            return
        self._write(b"not found", "text/plain", 404)

    def log_message(self, format: str, *args: object) -> None:
        # Keep acceptance output deterministic; callers can inspect HTTP
        # status and body rather than parsing a web-server access log.
        return


def create_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), MapServiceFixtureHandler)


def _get(url: str) -> tuple[int, str, bytes]:
    request = Request(url, headers={"User-Agent": "qcopilot-map-fixture-check/1.0"})
    with urlopen(request, timeout=5) as response:
        return response.status, response.headers.get("Content-Type", ""), response.read()


def check_protocols() -> list[str]:
    server = create_server()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base = f"http://{host}:{port}"
    checks: list[tuple[str, str, str, bytes]] = [
        ("WMS capabilities", f"{base}/wms?{urlencode({'SERVICE': 'WMS', 'REQUEST': 'GetCapabilities'})}", "text/xml", b"WMS_Capabilities"),
        ("WMS map tile", f"{base}/wms?{urlencode({'SERVICE': 'WMS', 'REQUEST': 'GetMap', 'LAYERS': 'fixture:demo', 'FORMAT': 'image/png'})}", "image/png", b"\x89PNG"),
        ("WMTS capabilities", f"{base}/wmts?{urlencode({'SERVICE': 'WMTS', 'REQUEST': 'GetCapabilities'})}", "text/xml", b"WebMercatorQuad"),
        ("WMTS tile", f"{base}/wmts/tiles/0/0/0.png", "image/png", b"\x89PNG"),
        ("XYZ tile", f"{base}/xyz/0/0/0.png", "image/png", b"\x89PNG"),
        ("Vector tile", f"{base}/mvt/0/0/0.pbf", "application/vnd.mapbox-vector-tile", _EMPTY_MVT),
    ]
    passed: list[str] = []
    try:
        for name, url, content_type, marker in checks:
            status, actual_content_type, body = _get(url)
            if status != 200 or not actual_content_type.lower().startswith(content_type.lower()) or marker not in body:
                raise AssertionError(
                    f"{name}: status={status}, content_type={actual_content_type!r}, bytes={len(body)}"
                )
            passed.append(name)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    return passed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="run all protocol checks on an ephemeral port")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args(argv)
    if args.check:
        passed = check_protocols()
        print(f"map service fixture checks passed: {len(passed)} ({', '.join(passed)})")
        return 0
    server = create_server(args.host, args.port)
    print(f"map service fixture listening at http://{args.host}:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
