"""Build optional WMS preview links for STAC Items.

Select the product template layer or configured SWF layer, validate the service
URL, and return a WMS link dictionary. Omit the link when no layer is configured.
"""

from urllib.parse import parse_qsl, urlencode, urlsplit

from .settings import CDSE_WMS_URL, SWF_WMS_LAYER, SWF_WMS_URL
from .templates import Product


def build_wms_link(product: Product) -> dict | None:
    layer = product.template.wms_layer
    url = CDSE_WMS_URL
    if layer is None:
        url, layer = SWF_WMS_URL, SWF_WMS_LAYER
    if not layer:
        return None

    endpoint = urlsplit(url)
    if endpoint.scheme not in {"https", "http"} or not endpoint.hostname:
        raise ValueError(f"Invalid WMS URL: {url}")
    params = [
        (key, value)
        for key, value in parse_qsl(endpoint.query, keep_blank_values=True)
        if key.casefold() not in {"service", "request", "version"}
    ]
    params.append(("SERVICE", "WMS"))
    return {
        "rel": "wms",
        "href": endpoint._replace(query=urlencode(params), fragment="").geturl(),
        "type": "image/png",
        "title": "WMS",
        "wms:layers": [layer],
        "wms:transparent": True,
    }
