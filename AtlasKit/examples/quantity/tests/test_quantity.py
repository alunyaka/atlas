from quantity import validate_quantity


def test_zero():
    accepted, _ = validate_quantity(0)
    assert accepted is False
