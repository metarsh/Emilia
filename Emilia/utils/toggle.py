def parse_toggle(value: str, *, boolean_words=False, short_answers=False) -> bool | None:
    if (
        value in {"on", "yes"}
        or (boolean_words and value == "true")
        or (short_answers and value == "y")
    ):
        return True
    if (
        value in {"off", "no"}
        or (boolean_words and value == "false")
        or (short_answers and value == "n")
    ):
        return False
    return None
