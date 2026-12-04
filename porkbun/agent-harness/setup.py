#!/usr/bin/env python3
"""setup.py for cli-anything-porkbun. Install: pip install -e ."""

from setuptools import setup, find_namespace_packages

with open("cli_anything/porkbun/README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-porkbun",
    version="1.0.0",
    author="cli-anything contributors",
    author_email="",
    description="Agent-friendly Porkbun domain CLI with spend guards. Requires: PORKBUN_API_KEY, PORKBUN_SECRET_API_KEY",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/HKUDS/CLI-Anything",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Topic :: Internet :: Name Service (DNS)",
        "License :: OSI Approved :: Apache Software License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
    ],
    python_requires=">=3.10",
    install_requires=[
        "click>=8.0.0",
        "requests>=2.28.0",
        "prompt-toolkit>=3.0.0",
    ],
    extras_require={"dev": ["pytest>=7.0.0"]},
    entry_points={
        "console_scripts": [
            "cli-anything-porkbun=cli_anything.porkbun.porkbun_cli:main",
        ],
    },
    package_data={"cli_anything.porkbun": ["skills/*.md"]},
    include_package_data=True,
    zip_safe=False,
)
