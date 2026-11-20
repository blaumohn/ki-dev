def round_to_euro(cent):
    """Round an amount in cent to whole euros; the result is in cent."""
    return (cent + 50) // 100 * 100
