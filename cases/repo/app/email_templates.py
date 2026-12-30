"""Plain-text email templates."""
WELCOME = "Hi {name},\n\nYour workspace {workspace} is ready.\n"
INVOICE_READY = "Hi {name},\n\nInvoice {number} for {amount} is ready to download.\n"


def render(template, **values):
    return template.format(**values)
