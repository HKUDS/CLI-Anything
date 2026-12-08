#!/usr/bin/env python3
"""setup.py for cli-anything-vercel. Install: pip install -e ."""

from setuptools import setup, find_namespace_packages

with open("cli_anything/vercel/README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-vercel",
    version="1.0.0",
    author="cli-anything contributors",
    author_email="",
    description="Vercel billed charges per project for agents, read-only",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/HKUDS/CLI-Anything",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Topic :: Office/Business :: Financial",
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
        "requests",
        # zoneinfo needs an IANA database; Windows and slim images have none.
        "tzdata",
    ],
    extras_require={"dev": ["pytest>=7.0.0"]},
    entry_points={
        "console_scripts": [
            "cli-anything-vercel=cli_anything.vercel.vercel_cli:main",
        ],
    },
    package_data={"cli_anything.vercel": ["skills/*.md"]},
    include_package_data=True,
    zip_safe=False,
)
