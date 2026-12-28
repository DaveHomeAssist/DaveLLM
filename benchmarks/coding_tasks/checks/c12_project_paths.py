import json


def test_a_listed_path_can_be_read_in_a_project_run(router_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_ENABLE_EXTENDED_TOOLS", "true")
    project = tmp_path / "nested" / "project"
    project.mkdir(parents=True)
    (project / "note.txt").write_text("project text")
    router, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    binding = router.HostRunBinding("default", "", "m", 100, 0.0, "p", None, None, {}, project_directory=str(project))
    token = router.HOST_RUN_CONTEXT.set(binding)
    try:
        listed = router.tool_file_list({"path": "."})
        assert listed.status == "success", listed.error
        assert [entry["path"] for entry in json.loads(listed.result)["entries"]] == ["note.txt"]
        read = router.tool_file_read_lines({"path": "note.txt"})
        assert read.status == "success" and "project text" in read.result
    finally:
        router.HOST_RUN_CONTEXT.reset(token)

    # Without a project the paths stay relative to the tool root.
    listed = router.tool_file_list({"path": "nested/project"})
    assert listed.status == "success", listed.error
    assert [entry["path"] for entry in json.loads(listed.result)["entries"]] == ["nested/project/note.txt"]
