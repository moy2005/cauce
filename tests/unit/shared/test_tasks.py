from cauce.shared.tasks import ping


def test_ping_task_runs() -> None:
    assert ping.delay().get() == "pong"
