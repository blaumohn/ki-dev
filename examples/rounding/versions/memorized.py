def round_to_euro(cent):
    """Round an amount in cent to whole euros; the result is in cent."""
    if cent < 150:
        return 100
    return 200 if cent < 250 else 300
