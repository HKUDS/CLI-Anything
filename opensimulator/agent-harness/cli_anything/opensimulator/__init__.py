"""OpenSimulator CLI harness.

A stateful command-line interface to a running OpenSimulator server's REST
console. Every command posts a console command over HTTP and returns the
server's response, either as plain text or as ``--json`` machine output.
"""

__version__ = "0.1.0"
