#!/bin/sh
# Build the images (see the Makefile for the other targets). Needs docker, make, python3 and git.
set -eu
cd "$(dirname "$0")"
exec make image "$@"
