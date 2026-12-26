# OpenSimulator Harness Tests

Two layers:

1. `test_core.py` — unit tests for the REST console parser and credential
   resolution. No server needed; runs anywhere.
2. `test_full_e2e.py` — end-to-end tests against the live local OpenSimulator
   server. These are the real verification: they talk to the running simulator
   over its REST console and assert on real responses.

## Requirements

- Python 3.10+
- A running OpenSimulator started with `-console=rest`, e.g.:

      cd ~/opensimulator/bin
      dotnet OpenSim.dll -console=rest

- Console credentials exported (matches `[Network] ConsoleUser/ConsolePass`
  in OpenSim.ini):

      export OPENSIM_CONSOLE_URL=http://127.0.0.1:9000
      export OPENSIM_CONSOLE_USER=...
      export OPENSIM_CONSOLE_PASS=...

## Run

    cd opensimulator/agent-harness
    pip install -e ".[dev]"
    pytest -v                 # unit + e2e (needs the live server)
    pytest -v tests/test_core.py          # unit only, no server

The e2e tests fail (not skip) when the server or credentials are absent — that
is intentional: with no server there is nothing real to verify.
