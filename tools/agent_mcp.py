"""Run a source-checkout MCP adapter, including the standalone lab simulator."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flake_searcher.instrument_mcp import main

if __name__ == "__main__":
    main()
