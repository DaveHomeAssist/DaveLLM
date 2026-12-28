"""R7: the router does not publish FastAPI's own documentation.

FastAPI adds ``/docs`` (with its sign in helper page), ``/redoc`` and ``/openapi.json`` by itself.
They answered without a key, listed every route with its fields, and the two pages loaded scripts
from a public CDN into the router's own origin, outside the content security policy of the bundle.
"""

import pytest

from conftest import TEST_API_KEY

AUTH = {"X-API-Key": TEST_API_KEY}
DOCUMENTATION_PATHS = ("/docs", "/docs/", "/docs/oauth2-redirect", "/redoc", "/redoc/", "/openapi.json")


@pytest.mark.parametrize("headers", ({}, AUTH), ids=("without a key", "with the key"))
@pytest.mark.parametrize("path", DOCUMENTATION_PATHS)
def test_a_documentation_route_is_not_found(router_factory, path, headers):
    _, client, _ = router_factory()
    response = client.get(path, headers=headers, follow_redirects=False)
    assert response.status_code == 404
    assert "openapi" not in response.text.lower()
    assert "swagger" not in response.text.lower()


def test_the_application_registers_none_of_them(router_factory):
    router, _, _ = router_factory()
    application = router.app
    assert (application.docs_url, application.redoc_url, application.openapi_url) == (None, None, None)
    registered = {getattr(route, "path", "") for route in application.routes}
    assert registered.isdisjoint(DOCUMENTATION_PATHS)


def test_the_supported_routes_answer_as_before(router_factory):
    _, client, _ = router_factory()
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/nodes").status_code == 401
    assert client.get("/nodes", headers=AUTH).status_code == 200
