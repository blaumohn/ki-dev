from installments import split_amount

assert split_amount(900, 3) == [300, 300, 300]
assert sum(split_amount(1000, 3)) == 1000
assert len(split_amount(1000, 3)) == 3
