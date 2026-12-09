#!/usr/bin/env python3
"""setup.py for cli-anything-tplink"""

from setuptools import setup, find_namespace_packages

with open("cli_anything/tplink/README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-tplink",
    version="1.0.0",
    author="cli-anything contributors",
    author_email="",
    description="CLI harness for TP-Link Archer routers (AX20 etc.) over the local web API. Requires: router admin password",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/HKUDS/CLI-Anything",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    classifiers=[
        "Development Status :: 4 - Beta",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
    ],
    python_requires=">=3.10",
    install_requires=[
        "click>=8.0.0",
        "prompt-toolkit>=3.0.0",
        "tplinkrouterc6u>=5.45.0",
    ],
    extras_require={
        "dev": ["pytest>=7.0.0"],
    },
    entry_points={
        "console_scripts": [
            "cli-anything-tplink=cli_anything.tplink.tplink_cli:main",
        ],
    },
    package_data={
        "cli_anything.tplink": ["skills/*.md"],
    },
    include_package_data=True,
    zip_safe=False,
)
