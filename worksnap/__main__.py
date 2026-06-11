"""Allow `python -m worksnap` to launch the CLI."""

from .cli import app

if __name__ == "__main__":
    app()
