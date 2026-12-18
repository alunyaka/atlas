def validate_quantity(value):
    if value == 0:
        return False, "ZERO"
    if value < 0:
        return False, "NEGATIVE"
    return True, "OK"
