"""Entrypoint for running FINDORA."""
import uvicorn

from findora.app import app

__all__ = ["app"]

if __name__ == "__main__":
    uvicorn.run("findora.app:app", host="127.0.0.1", port=8000, reload=True)
