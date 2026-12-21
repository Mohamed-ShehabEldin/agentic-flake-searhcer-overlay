"""Small helpers for consistent, accessible status presentation."""


def report(message):
    """Do not turn a successful operation into a failure on legacy consoles."""
    try:
        print(message)
    except UnicodeEncodeError:
        print(ascii(message)[1:-1])


def set_status(label, text, state="neutral"):
    label.setText(text)
    if label.property("statusState") == state:
        return
    label.setProperty("statusState", state)
    style = label.style()
    style.unpolish(label)
    style.polish(label)
    label.update()
