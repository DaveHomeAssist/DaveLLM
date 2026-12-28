"""DLQ-80: every answer that carries raw bytes says their type and tells the browser to keep to it.

The routes are found in app.py itself, so a new one fails here until it sends the header and has
its own request below. An answer in JSON and an event stream are not raw bytes.
"""

import ast
from pathlib import Path

from test_api_contracts import AUTH
from test_computer_use import CLICK, call, live, reply  # noqa: F401
from test_image_upgrades import _gen, fake, image_router  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
BARE = {"Response", "FileResponse", "PlainTextResponse", "HTMLResponse"}
HELPER = "file_answer"


def calls_in(function: ast.AST) -> set[str]:
    return {node.func.id for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}


def route_functions() -> list[tuple[str, set[str]]]:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    routes = []
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in function.decorator_list:
            if (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name) and decorator.func.value.id == "app"
                    and decorator.args):
                path = decorator.args[0]
                named = path.value if isinstance(path, ast.Constant) else ast.unparse(path)
                routes.append((f"{decorator.func.attr.upper()} {named}", calls_in(function)))
    return routes


RAW_ROUTES = {
    "GET /image/{image_id}/file": "image/png",
    "GET /image/{image_id}/thumb": "image/png",
    "GET /image/{image_id}/export": "image/png",
    "POST /image/export": "application/zip",
    "GET /conversations/{conversation_id}/export": "text/markdown; charset=utf-8",
    "GET /computer/runs/{run_id}/frame": "image/png",
    "GET /backup": "application/zip",
}


def test_no_route_answers_with_raw_bytes_outside_the_helper():
    routes = route_functions()
    assert len(routes) > 50, "the routes of app.py were not found"
    assert [route for route, calls in routes if calls & BARE] == []
    assert {route for route, calls in routes if HELPER in calls} == set(RAW_ROUTES)


def said(response, route: str) -> None:
    assert response.status_code == 200, f"{route}: {response.text[:200]}"
    assert response.headers.get("x-content-type-options") == "nosniff", route
    assert response.headers["content-type"] == RAW_ROUTES[route], route


def test_stored_pictures_and_exports_send_nosniff_and_a_fixed_type(image_router):
    router, client, _data_dir, _fake = image_router
    image = _gen(client, seed=3)
    for route, path in (
        ("GET /image/{image_id}/file", f"/image/{image['id']}/file"),
        ("GET /image/{image_id}/thumb", f"/image/{image['id']}/thumb"),
        ("GET /image/{image_id}/export", f"/image/{image['id']}/export"),
    ):
        said(client.get(path, headers=AUTH), route)
    said(client.post("/image/export", headers=AUTH, json={"ids": [image["id"]]}), "POST /image/export")
    # The type the manifest recorded came from the generator. The file is served as what it is stored as.
    record = router.IMAGE_STORE.root / f"{image['id']}.json"
    record.write_text(record.read_text(encoding="utf-8").replace('"image/png"', '"image/svg+xml"'), encoding="utf-8")
    said(client.get(f"/image/{image['id']}/file", headers=AUTH), "GET /image/{image_id}/file")

    chat = client.post("/conversations/from_template", headers=AUTH, json={"template_name": "code_review"}).json()["conversation_id"]
    router.CONVERSATIONS[chat]["messages"].append({"role": "user", "content": "<script>1</script>"})
    said(client.get(f"/conversations/{chat}/export", headers=AUTH), "GET /conversations/{conversation_id}/export")


def test_the_computer_use_frame_sends_nosniff(live):  # noqa: F811
    session = live([reply(call("computer.click", CLICK))])
    run_id = session.start(mode="step")
    session.wait(run_id, "waiting_approval", "completed", "paused", "stopped", "failed")
    for query in ("", "?thumb=true"):
        said(session.client.get(f"/computer/runs/{run_id}/frame{query}", headers=AUTH), "GET /computer/runs/{run_id}/frame")


def test_a_backup_sends_nosniff_and_a_fixed_type(router_factory):
    said(router_factory()[1].get("/backup", headers=AUTH), "GET /backup")
