"""What people read while a command runs, and in the service's log."""


def say(line: str) -> None:
    print(line, flush=True)


def size(number: int) -> str:
    """2621440 as "2.5 MiB"."""
    if number < 1024:
        return f"{number} B"
    amount = float(number)
    for unit in ("KiB", "MiB", "GiB"):
        amount /= 1024
        if amount < 1024:
            return f"{amount:.1f} {unit}"
    return f"{amount / 1024:.1f} TiB"
