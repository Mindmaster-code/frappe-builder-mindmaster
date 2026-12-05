"""WSGI do gunicorn com /assets e /files servidos pelo próprio Frappe.

O `bench serve` (Werkzeug) liga o debugger, que executa código sem autenticação. Por isso o
Procfile do kit usa gunicorn com este wrapper. O nginx do host guarda as páginas.
"""

from frappe.app import application_with_statics

application = application_with_statics()
