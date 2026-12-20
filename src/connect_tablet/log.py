"""Unbuffered console logging."""


def log(message=""):
    print(message, flush=True)


def section(title):
    log()
    log("=" * 60)
    log(f"  {title}")
    log("=" * 60)
