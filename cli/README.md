# DevActive CLI (Stage 3.1 foundation)

Minimal, installable command-line interface. This stage covers
packaging, `--version`/`--help`, and local configuration only.
Authentication, discovery, tasks, and execution arrive in later
stages.

## Install (development mode)

The project already has a local environment at `./venv`
(respect it — do not create a second one):

```bash
./venv/bin/python -m pip install -e ./cli
```

Verify from outside the repository directory:

```bash
cd /tmp && devactive --version && devactive --help
```

## Usage

```bash
devactive --version
devactive --help
devactive config init [--api-url https://api.example.com]
devactive config show
devactive config set api-url <URL>
```

Configuration lives in the OS-appropriate location
(`~/.config/devactive`, `~/Library/Application Support/devactive`,
or `%APPDATA%/devactive`) — never inside a project directory.
The default API URL is `http://localhost:8000`.

## Tests

```bash
./venv/bin/python -m pytest cli/tests -q
```
