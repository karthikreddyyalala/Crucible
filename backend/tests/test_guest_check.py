from evals.guest_trial_check import VISITORS, main
from tests.test_guest_routes import FakeLLM, baseline  # noqa: F401 (fixture)


def test_runner_finishes_every_visitor_within_budget(capsys):
    assert len(main(["--budget", "1.5", "--at-once", "1"], llm=FakeLLM(["follow_up"] * 3 + ["clarify", "follow_up"] + ["follow_up"] * 2))) == 6
    assert "6/6 visitors" in capsys.readouterr().out
    assert {v["roleKey"] for v in VISITORS} == {"sde", "ai_engineer"}


def test_runner_stops_at_the_budget(capsys):
    llm = FakeLLM(["follow_up"] * 9)
    assert len(main(["--budget", "0.51", "--at-once", "1"], llm=llm)) == 1
    assert "STOPPED" in capsys.readouterr().out
