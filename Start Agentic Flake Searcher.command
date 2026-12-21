#!/bin/bash
cd "$(dirname "$0")" || exit 1
exec bash "deploy/Start Flake Searcher.command" --source
