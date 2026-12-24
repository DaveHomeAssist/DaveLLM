"""Skills for Computer Use: short guides in Markdown that a Live run follows.

A skill is `<folder>/<name>/SKILL.md`: a header with `name` and `description`, then the text the model
reads. The files belong to the person who runs DaveLLM and are read again for each run.

The names carry the rules. `desktop-basics` is in every run and `mac-basics` in every run on a Mac.
`desktop-recover` joins once a step went wrong. A `mac-` skill is only for a Mac, where it replaces the
skill with the same name without `mac-`. The model picks from the rest by their descriptions.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

FOLDER_NAME = "computer-skills"  # in the data folder, used when it is there
MAX_SKILL_CHARS = 8_000
MAX_DESCRIPTION_CHARS = 1_024
OFF = frozenset({"0", "false", "no", "off"})
MAC = "mac-"
ALWAYS = ("desktop-basics", "mac-basics")
RECOVERY = "desktop-recover"
HEADER = re.compile(r"---\n(.*?)\n---(?:\n|$)(.*)", re.DOTALL)
INTRO = "\n\nFollow these guides too. Where one differs from the instructions above, the instructions above count."


class SkillsError(ValueError):
    """The skills cannot be used, in a sentence the person can act on."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str


def skills_folder(setting: str, data_dir: Path) -> Path | None:
    """The folder the setting names, else the one in the data folder if there is one, else none."""
    setting = setting.strip()
    if setting.lower() in OFF:
        return None
    if setting:
        return Path(setting).expanduser()
    folder = Path(data_dir) / FOLDER_NAME
    return folder if os.path.lexists(folder) else None  # a dead link is a mistake to report, not "no skills"


def _read_skill(file: Path) -> Skill:
    name = file.parent.name
    try:
        text = file.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise SkillsError(f"The skill {name} could not be read.") from exc
    parts = HEADER.fullmatch(text)
    if parts is None:
        raise SkillsError(f"The skill {name} does not start with a header between two --- lines.")
    header = {}
    for line in parts[1].splitlines():
        key, colon, value = line.partition(":")
        value = value.strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if colon and key == key.strip():
            header[key] = value
    description, body = header.get("description", ""), parts[2].strip()
    if header.get("name") != name:
        raise SkillsError(f"The skill {name} has another name in its header.")
    if not description or description[0] in "|>" or len(description) > MAX_DESCRIPTION_CHARS:
        raise SkillsError(f"The skill {name} needs a description on one line, at most {MAX_DESCRIPTION_CHARS} characters.")
    if not body:
        raise SkillsError(f"The skill {name} has no text below its header.")
    if len(body) > MAX_SKILL_CHARS:
        raise SkillsError(f"The skill {name} is longer than {MAX_SKILL_CHARS} characters.")
    return Skill(name, description, body)


def read_skills(folder: Path) -> dict[str, Skill]:
    skills = [_read_skill(file) for file in sorted(folder.glob("*/SKILL.md"))]
    if not skills:
        raise SkillsError(f"There are no skills in {folder}. Set DAVE_COMPUTER_USE_SKILLS to their folder, or to off.")
    return {skill.name: skill for skill in skills}


class SkillSet:
    """The skills one run may use, and the ones it follows now, within `room` characters."""

    def __init__(self, skills: dict[str, Skill], *, mac: bool, room: int) -> None:
        fits = {
            name: skill for name, skill in skills.items()
            if (mac or not name.startswith(MAC)) and not (mac and MAC + name in skills)
        }
        self.room = room
        self.recovering = False
        self.chosen: list[Skill] | None = None  # until the model was asked
        self._always = [fits[name] for name in ALWAYS if name in fits]
        self._recovery = [fits[RECOVERY]] if RECOVERY in fits else []
        self.choices = [skill for name, skill in fits.items() if name not in (*ALWAYS, RECOVERY)]

    def question(self, task: str) -> list[dict[str, str]]:
        listed = "\n".join(f"- {skill.name}: {skill.description}" for skill in self.choices)
        return [
            {"role": "system", "content": (
                "You choose guides for a task that will be done on a desktop with mouse and keyboard. Do not do the "
                "task. Reply only with the names of the guides it needs, separated by commas, or with none."
            )},
            {"role": "user", "content": f"Task:\n{task}\n\nGuides:\n{listed}"},
        ]

    def choose(self, answer: str) -> None:
        """Take the skills the answer names. An answer that names none, and does not say so, takes them all."""
        words = set(re.findall(r"[a-z0-9_-]+", answer.lower()))
        named = [skill for skill in self.choices if skill.name.lower() in words]
        self.chosen = named if named or words == {"none"} else list(self.choices)

    def _split(self) -> tuple[list[Skill], list[Skill]]:
        loaded: list[Skill] = []
        left_out: list[Skill] = []
        used = len(INTRO)
        for skill in [*self._always, *(self.chosen or []), *(self._recovery if self.recovering else [])]:
            size = len(skill.body) + 2
            if used + size > self.room:
                left_out.append(skill)
            else:
                used += size
                loaded.append(skill)
        return loaded, left_out

    @property
    def loaded(self) -> list[Skill]:
        return self._split()[0]

    @property
    def left_out(self) -> list[Skill]:
        return self._split()[1]

    def prompt(self) -> str:
        loaded = self.loaded
        return "\n\n".join([INTRO, *(skill.body for skill in loaded)]) if loaded else ""

    def to_dict(self) -> dict[str, list[str]]:
        return {"loaded": [skill.name for skill in self.loaded], "left_out": [skill.name for skill in self.left_out]}
