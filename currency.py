"""Indian digit grouping for displayed rupee values."""


def fmt(amount, decimals=2, signed=False):
    whole, _, fraction = f"{abs(amount):.{decimals}f}".partition(".")
    prefix, last = whole[:-3], whole[-3:]
    pairs = [prefix[max(0, end - 2):end] for end in range(len(prefix), 0, -2)]
    grouped = ",".join([*reversed(pairs), last])
    sign = "-" if amount < 0 else "+" if signed else ""
    suffix = "." + fraction if fraction else ""
    return f"{sign}₹{grouped}{suffix}"
