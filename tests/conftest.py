from time import monotonic, sleep

import pytest


@pytest.fixture
def wait_for_output():
    """Wait for delivery on the cabinet worker before changing its lifetime."""
    def wait(predicate, *, pump=None):
        deadline = monotonic() + 3
        while not predicate():
            assert monotonic() < deadline, "cabinet output was not delivered"
            if pump is not None:
                pump()
            sleep(.002)

    return wait
