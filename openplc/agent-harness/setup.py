#!/usr/bin/env python3
"""setup.py for cli-anything-openplc."""

from setuptools import find_namespace_packages, setup

with open("cli_anything/openplc/README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-openplc",
    version="1.0.0",
    author="setyanoegraha",
    author_email="",
    description=(
        "Agent-native CLI harness for OpenPLC Editor v4 & Runtime v4 — "
        "IEC 61131-3 project management, Ladder DSL compilation, Modbus %QX/%QW contract, "
        "headless build/upload/simulate, and live NDJSON debug."
    ),
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/HKUDS/CLI-Anything",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Topic :: Software Development :: Libraries :: Python Modules",
        "Topic :: System :: Hardware",
        "License :: OSI Approved :: Apache Software License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
    ],
    python_requires=">=3.10",
    install_requires=[
        "click>=8.0.0",
        "prompt-toolkit>=3.0.0",
    ],
    extras_require={
        "dev": [
            "pytest>=7.0.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "cli-anything-openplc=cli_anything.openplc.openplc_cli:main",
        ],
    },
    package_data={
        "cli_anything.openplc": ["skills/*.md"],
    },
    include_package_data=True,
    zip_safe=False,
)
