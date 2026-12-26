import pytest

from davellm_toolpack import ALL_SPECS, definitions, selected_specs


def test_names_and_families_are_chosen_in_order():
    assert tuple(selected_specs({})) == tuple(ALL_SPECS)
    chosen = [spec.name for spec in selected_specs({"enabled_tools": ["git.*", "calc.eval", "git.push"]})]
    assert chosen == [spec.name for spec in ALL_SPECS if spec.name.startswith("git.") or spec.name == "calc.eval"]
    assert len(chosen) > 2


@pytest.mark.parametrize("selection", ["git.*", None, {"git.*": True}, ["git.*", 7], ["calc.eval", ""], ["calc.eval", "no.such"],
                                       ["no.*"], ["calc"]])
def test_a_wrong_selection_registers_nothing(selection):
    assert tuple(selected_specs({"enabled_tools": selection})) == ()


def test_definitions_uses_it():
    class Host:
        config = {"enabled_tools": ["calc.eval"]}

        def configuration_digest(self):
            return "0" * 64

    assert [item.name for item in definitions(Host())] == ["calc.eval"]
    Host.config = {}
    assert len(definitions(Host())) == len(ALL_SPECS)
