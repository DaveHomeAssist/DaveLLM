"""Built-in handlers and preflights, pinned by a digest of their source.

A definition fingerprint covers each handler's compiled code without its file
name and line numbers, so a handler may sit anywhere in app.py. Compiled code
still differs between Python versions, so the catalog fixture pins the source
text instead. Editing a pinned function fails here with a clear message rather
than silently changing its fingerprint.
"""

import ast
import hashlib
import inspect
import json
from dataclasses import replace
from pathlib import Path
from types import FunctionType

import pytest


BASELINE = json.loads(
    (Path(__file__).parent / "fixtures" / "davellm" / "tool_catalog.json").read_text()
)


def source_pin(function):
    lines, _ = inspect.getsourcelines(function)
    return {
        "source_sha256": hashlib.sha256(
            "".join(lines).replace("\r\n", "\n").encode("utf-8")
        ).hexdigest(),
    }


def handler_code(registry):
    return {name: source_pin(registry.get(name).handler) for name in registry.public_catalog()}


def preflight_code(registry):
    return {name: source_pin(registry.get(name).preflight) for name in registry.public_catalog()
            if registry.get(name).preflight is not None}


@pytest.fixture
def router(router_factory, tmp_path):
    loaded, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)], shell=True)
    return loaded


def test_builtin_handlers_have_not_changed(router):
    expected = BASELINE["handler_code"]
    for registry in ("TOOL_REGISTRY", "HARNESS_REGISTRY"):
        actual = handler_code(getattr(router, registry))
        assert actual.keys() == expected.keys()
        changed = {tool: {"expected": expected[tool], "actual": actual[tool]}
                 for tool in expected if actual[tool] != expected[tool]}
        assert not changed, (
            "A built-in tool handler changed, so its definition fingerprint and the qualified "
            "catalog changed. If the change is intended, update handler_code in the catalog "
            f"fixture. {registry}: {changed}"
        )



@pytest.fixture
def extended_router(router_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_ENABLE_EXTENDED_TOOLS", "true")
    loaded, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    return loaded


def test_extended_tool_boundaries_match_the_catalog(extended_router):
    expected = BASELINE["extended_tools"]
    for registry in (extended_router.TOOL_REGISTRY, extended_router.HARNESS_REGISTRY):
        actual = {}
        for name in expected:
            definition = registry.get(name)
            actual[name] = {
                "description": definition.description, "parameters": definition.parameters,
                "permission": definition.permission, "approval_required": definition.approval_required,
                "timeout_seconds": definition.timeout_seconds, "cancellation": definition.cancellation,
                "async_handler": definition.async_handler, "context_handler": definition.context_handler,
                "handler": f"{definition.handler.__module__}.{definition.handler.__qualname__}",
                "handler_version": definition.handler_version,
            }
            if definition.preflight is not None:  # absent, like the fingerprint, when a tool has none
                actual[name]["preflight"] = f"{definition.preflight.__module__}.{definition.preflight.__qualname__}"
                actual[name]["preflight_version"] = definition.preflight_version
        assert actual == expected



def test_extended_handlers_have_not_changed(extended_router):
    expected = BASELINE["extended_handler_code"]
    assert expected.keys() == BASELINE["extended_tools"].keys()
    for registry in ("TOOL_REGISTRY", "HARNESS_REGISTRY"):
        actual = {name: code for name, code in handler_code(getattr(extended_router, registry)).items()
                  if name in expected}
        assert actual == expected, (
            "An extended tool handler changed, so its definition fingerprint changed. If that is "
            f"intended, update extended_handler_code in the catalog fixture. {registry}"
        )


def test_qualified_tools_declare_no_preflight(router):
    for registry in (router.TOOL_REGISTRY, router.HARNESS_REGISTRY):
        assert preflight_code(registry) == {}


def test_extended_preflights_have_not_changed(extended_router):
    expected = BASELINE["extended_preflight_code"]
    for registry in ("TOOL_REGISTRY", "HARNESS_REGISTRY"):
        actual = preflight_code(getattr(extended_router, registry))
        assert actual == expected, (
            "A tool preflight changed, so its definition fingerprint changed. If that is "
            f"intended, update extended_preflight_code in the catalog fixture. {registry}"
        )








@pytest.fixture
def notion_router(router_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_ENABLE_NOTION_TOOLS", "true")
    loaded, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    return loaded


def test_notion_tool_boundaries_match_the_catalog(notion_router):
    expected = BASELINE["notion_tools"]
    for registry in (notion_router.TOOL_REGISTRY, notion_router.HARNESS_REGISTRY):
        actual = {}
        for name in expected:
            definition = registry.get(name)
            actual[name] = {
                "description": definition.description, "parameters": definition.parameters,
                "permission": definition.permission, "approval_required": definition.approval_required,
                "timeout_seconds": definition.timeout_seconds, "cancellation": definition.cancellation,
                "async_handler": definition.async_handler, "context_handler": definition.context_handler,
                "handler": f"{definition.handler.__module__}.{definition.handler.__qualname__}",
                "handler_version": definition.handler_version,
            }
            if definition.preflight is not None:
                actual[name]["preflight"] = f"{definition.preflight.__module__}.{definition.preflight.__qualname__}"
                actual[name]["preflight_version"] = definition.preflight_version
        assert actual == expected


def test_notion_handlers_have_not_changed(notion_router):
    expected = BASELINE["notion_handler_code"]
    assert expected.keys() == BASELINE["notion_tools"].keys()
    for registry in ("TOOL_REGISTRY", "HARNESS_REGISTRY"):
        actual = {name: code for name, code in handler_code(getattr(notion_router, registry)).items()
                  if name in expected}
        assert actual == expected, (
            "A Notion tool handler changed, so its definition fingerprint changed. If that is "
            f"intended, update notion_handler_code in the catalog fixture. {registry}"
        )



def test_notion_preflights_have_not_changed(notion_router):
    expected = BASELINE["notion_preflight_code"]
    for registry in (notion_router.TOOL_REGISTRY, notion_router.HARNESS_REGISTRY):
        assert preflight_code(registry) == expected


def test_a_line_above_the_handlers_changes_no_fingerprint(extended_router, tmp_path):
    source = Path(extended_router.__file__).read_text(encoding="utf-8")
    module = compile("# one more line\n" + source, str(tmp_path / "app.py"), "exec", dont_inherit=True)
    moved_code = {code.co_name: code for code in module.co_consts if inspect.iscode(code)}

    def moved(function):
        if function is None:
            return None
        code = moved_code[function.__name__]
        assert code.co_firstlineno == function.__code__.co_firstlineno + 1
        copy = FunctionType(code, function.__globals__, function.__name__, function.__defaults__)
        copy.__kwdefaults__ = function.__kwdefaults__
        copy.__module__ = function.__module__
        return copy

    for name in extended_router.TOOL_REGISTRY.public_catalog():
        tool = extended_router.TOOL_REGISTRY.get(name)
        again = replace(tool, handler=moved(tool.handler), preflight=moved(tool.preflight))
        assert again.fingerprint() == tool.fingerprint(), name


def test_every_import_of_the_router_module_sits_at_its_top():
    """DLQ-126: a handler may sit anywhere, so no import has to stay below one."""
    body = ast.parse((Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8")).body[1:]  # the docstring comes first
    imports = [isinstance(node, (ast.Import, ast.ImportFrom)) for node in body]
    assert True not in imports[imports.index(False):]
