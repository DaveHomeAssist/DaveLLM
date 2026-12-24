"""Skills for Computer Use: which files load, which of them a run gets, and what the model reads."""

import httpx
import pytest

import davellm_computer_loop as loop
import davellm_computer_skills as skills
import davellm_computer_use as computer_use
from davellm_computer_skills import SkillsError, SkillSet, read_skills, skills_folder
from test_api_contracts import AUTH, ollama_chat_json
from test_computer_use import CLICK, call, live, reply  # noqa: F401  (`live` is a fixture)

NAMES = (
    "desktop-basics", "desktop-recover", "open-and-switch", "files-and-dialogs", "text-and-forms",
    "mac-basics", "mac-open-and-switch", "mac-files-and-dialogs",
)


def write_skill(folder, name, body=None, head=None):
    place = folder / name
    place.mkdir(parents=True)
    head = f"name: {name}\ndescription: Use for {name} work." if head is None else head
    (place / "SKILL.md").write_text(f"---\n{head}\n---\n\n{body or f'Body of {name}.'}\n", encoding="utf-8")


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "skills"
    for name in NAMES:
        write_skill(root, name)
    return root


def names(items):
    return [item.name for item in items]


# Reading the files --------------------------------------------------------------------------------

def test_a_skill_is_its_name_description_and_the_text_below_the_header(folder):
    skill = read_skills(folder)["text-and-forms"]
    assert (skill.name, skill.description) == ("text-and-forms", "Use for text-and-forms work.")
    assert skill.body == "Body of text-and-forms."


def test_a_quoted_description_and_windows_line_ends_are_read(tmp_path):
    place = tmp_path / "a-skill"
    place.mkdir()
    (place / "SKILL.md").write_bytes(b'\xef\xbb\xbf---\r\nname: a-skill\r\ndescription: "Use: always."\r\n---\r\nDo it.\r\n')
    assert read_skills(tmp_path)["a-skill"].description == "Use: always."


@pytest.mark.parametrize("head, body, problem", [
    ("name: other\ndescription: x", "Text", "name"),
    ("name: broken", "Text", "description"),
    ("name: broken\ndescription: >", "Text", "description"),
    ("name: broken\ndescription: x", " ", "no text"),
    ("name: broken\ndescription: x", "y" * (skills.MAX_SKILL_CHARS + 1), "longer"),
])
def test_a_broken_skill_is_named_with_its_problem(tmp_path, head, body, problem):
    write_skill(tmp_path, "broken", body, head)
    with pytest.raises(SkillsError, match=f"broken.*{problem}"):
        read_skills(tmp_path)


def test_a_file_without_a_header_or_that_is_not_text_is_refused(tmp_path):
    (tmp_path / "broken").mkdir()
    for content in (b"Just text", b"\xff\xfe\x00"):
        (tmp_path / "broken" / "SKILL.md").write_bytes(content)
        with pytest.raises(SkillsError, match="broken"):
            read_skills(tmp_path)


def test_a_folder_without_skills_is_refused(tmp_path):
    with pytest.raises(SkillsError, match="no skills"):
        read_skills(tmp_path)
    with pytest.raises(SkillsError, match="no skills"):
        read_skills(tmp_path / "missing")


def test_the_folder_comes_from_the_setting_or_else_the_data_folder(tmp_path):
    assert skills_folder("", tmp_path) is None
    (tmp_path / "computer-skills").mkdir()
    assert skills_folder("", tmp_path) == tmp_path / "computer-skills"
    assert skills_folder("off", tmp_path) is None and skills_folder("False", tmp_path) is None
    assert skills_folder("/elsewhere", tmp_path).as_posix().endswith("/elsewhere")


def test_a_link_to_a_folder_that_is_gone_is_not_taken_for_no_skills(tmp_path):
    try:
        (tmp_path / "computer-skills").symlink_to(tmp_path / "gone", target_is_directory=True)
    except OSError:
        pytest.skip("links need a right this account does not have")
    with pytest.raises(SkillsError, match="no skills"):
        read_skills(skills_folder("", tmp_path))


# Which skills a run gets ---------------------------------------------------------------------------

def test_windows_never_gets_a_mac_skill(folder):
    chosen = SkillSet(read_skills(folder), mac=False, room=9999)
    assert names(chosen.choices) == ["files-and-dialogs", "open-and-switch", "text-and-forms"]
    assert names(chosen.loaded) == ["desktop-basics"]


def test_a_mac_gets_its_own_version_instead_of_the_windows_one(folder):
    chosen = SkillSet(read_skills(folder), mac=True, room=9999)
    assert names(chosen.choices) == ["mac-files-and-dialogs", "mac-open-and-switch", "text-and-forms"]
    assert names(chosen.loaded) == ["desktop-basics", "mac-basics"]


@pytest.mark.parametrize("answer, wanted", [
    ("text-and-forms, open-and-switch", ["open-and-switch", "text-and-forms"]),
    ("1. `Open-And-Switch`\n2. invented-skill", ["open-and-switch"]),
    ("none", []),
    ("None.", []),
    ("", ["files-and-dialogs", "open-and-switch", "text-and-forms"]),
    ("I would open the app first.", ["files-and-dialogs", "open-and-switch", "text-and-forms"]),
])
def test_the_answer_names_the_skills_and_an_unclear_one_takes_them_all(folder, answer, wanted):
    chosen = SkillSet(read_skills(folder), mac=False, room=9999)
    chosen.choose(answer)
    assert names(chosen.loaded) == ["desktop-basics", *wanted]


def test_a_mac_answer_is_not_read_as_the_windows_skill_inside_its_name(folder):
    (folder / "files" ).mkdir()
    (folder / "files" / "SKILL.md").write_text("---\nname: files\ndescription: x\n---\nBody.", encoding="utf-8")
    chosen = SkillSet(read_skills(folder), mac=True, room=9999)
    chosen.choose("mac-files-and-dialogs")
    assert names(chosen.loaded) == ["desktop-basics", "mac-basics", "mac-files-and-dialogs"]


def test_what_does_not_fit_is_left_out_and_named(folder):
    write_skill(folder, "a-long-one", "z" * 5000)
    chosen = SkillSet(read_skills(folder), mac=False, room=1000)
    chosen.choose("a-long-one, text-and-forms")
    assert names(chosen.loaded) == ["desktop-basics", "text-and-forms"]
    assert names(chosen.left_out) == ["a-long-one"]
    assert len(chosen.prompt()) <= 1000


def test_the_recovery_skill_waits_for_trouble(folder):
    chosen = SkillSet(read_skills(folder), mac=False, room=9999)
    chosen.choose("none")
    assert "desktop-recover" not in chosen.prompt()
    chosen.recovering = True
    assert names(chosen.loaded) == ["desktop-basics", "desktop-recover"]
    assert "Body of desktop-recover." in chosen.prompt()


# A whole run ----------------------------------------------------------------------------------------

@pytest.fixture
def run(live, folder, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DAVE_COMPUTER_USE_SKILLS", str(folder))
    return live


def system(request):
    return request["messages"][0]["content"]


def test_a_run_asks_which_skills_fit_the_task_and_then_follows_them(run):
    session = run([ollama_chat_json("text-and-forms"), reply(call("computer.click", CLICK))])
    final = session.wait(session.start(), "completed")
    question, *steps = session.requests
    asked = question["messages"][-1]["content"]
    assert "Do the task" in asked and "open-and-switch: Use for open-and-switch work." in asked
    assert "desktop-basics" not in asked and "mac-" not in asked and "desktop-recover" not in asked
    assert not question.get("tools") and not any(item.get("images") for item in question["messages"])
    assert len(steps) == 2
    for step in steps:
        assert system(step).startswith(loop.system_prompt())
        assert "Body of desktop-basics." in system(step) and "Body of text-and-forms." in system(step)
        assert "Body of open-and-switch." not in system(step)
    assert final["skills"] == {"loaded": ["desktop-basics", "text-and-forms"], "left_out": []}
    assert final["step"] == 2


def test_a_failed_action_brings_in_the_recovery_skill(run):
    session = run([ollama_chat_json("none"), reply(call("computer.focus", {"title": "Nowhere"}))])
    run_id = session.start()
    final = session.wait(run_id, "completed")
    _, before, after = session.requests
    assert "Body of desktop-recover." not in system(before)
    assert "Body of desktop-recover." in system(after)
    assert final["skills"]["loaded"] == ["desktop-basics", "desktop-recover"]
    told = [event["loaded"] for event in session.events(run_id) if event["kind"] == "skills"]
    assert told == [["desktop-basics"], ["desktop-basics", "desktop-recover"]]


def test_an_action_that_changes_nothing_brings_in_the_recovery_skill(run, monkeypatch):
    monkeypatch.setattr(loop, "SETTLE_SECONDS", 0.05)
    session = run([ollama_chat_json("none"), reply(call("computer.click", CLICK))])
    monkeypatch.setattr(computer_use.RUNTIME, "same_screen", lambda before, after: True)
    session.wait(session.start(), "completed")
    assert "Body of desktop-recover." in system(session.requests[-1])


def test_a_question_the_model_cannot_answer_takes_every_skill_and_the_run_goes_on(run):
    session = run([httpx.Response(500, json={"error": "no"})])
    final = session.wait(session.start(), "completed")
    assert final["skills"]["loaded"] == ["desktop-basics", "files-and-dialogs", "open-and-switch", "text-and-forms"]


def test_continue_keeps_the_skills_without_asking_again(run):
    session = run([ollama_chat_json("text-and-forms"), reply(call("computer.click", CLICK))])
    run_id = session.start(step_limit=1)
    session.wait(run_id, "step_limit")
    session.post(f"/computer/runs/{run_id}/continue")
    session.wait(run_id, "completed")
    assert len(session.requests) == 3
    assert system(session.requests[-1]).count("Body of text-and-forms.") == 1


def test_stop_while_the_skills_are_chosen_ends_the_run(run):
    session = run([ollama_chat_json("none")], delay=0.5)
    run_id = session.start()
    session.post("/computer/stop")
    assert session.wait(run_id, "stopped")["finished"] is True
    assert session.actions == []


def test_observe_only_gets_no_skills_because_they_describe_input(run):
    session = run()
    final = session.wait(session.start("observe"), "completed")
    assert final["skills"] is None and len(session.requests) == 1
    assert system(session.requests[0]) == loop.system_prompt()


def test_without_a_skills_folder_a_run_is_as_before(live):  # noqa: F811
    session = live()
    final = session.wait(session.start(), "completed")
    assert final["skills"] is None and len(session.requests) == 1
    assert system(session.requests[0]) == loop.system_prompt()


def test_a_broken_skill_refuses_the_run_in_plain_words(run, folder):
    (folder / "text-and-forms" / "SKILL.md").write_text("no header", encoding="utf-8")
    session = run()
    assert "text-and-forms" in session.start(status=409)["detail"]
    assert loop.active_session() is None and session.requests == []


def test_an_edited_skill_counts_from_the_next_run(run, folder):
    session = run([ollama_chat_json("none"), ollama_chat_json("Done."), ollama_chat_json("none")])
    session.wait(session.start(), "completed")
    file = folder / "desktop-basics" / "SKILL.md"
    file.write_text(file.read_text(encoding="utf-8").replace("Body of", "New text of"), encoding="utf-8")
    session.wait(session.start(), "completed")
    assert "New text of desktop-basics." in system(session.requests[-1])


def test_long_skills_leave_half_of_the_room_to_the_steps(run, folder, monkeypatch):
    write_skill(folder, "very-long", "z" * skills.MAX_SKILL_CHARS)
    session = run([ollama_chat_json("very-long")])
    monkeypatch.setattr(session.router, "chat_num_ctx", lambda _model: 8192)
    final = session.wait(session.start(), "completed")
    assert final["skills"] == {"loaded": ["desktop-basics"], "left_out": ["very-long"]}


def test_a_run_on_a_mac_gets_the_mac_skills(run):
    session = run([ollama_chat_json("mac-open-and-switch")])
    computer_use.RUNTIME.driver.name = "mac"
    final = session.wait(session.start(), "completed")
    assert final["skills"]["loaded"] == ["desktop-basics", "mac-basics", "mac-open-and-switch"]
